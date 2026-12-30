"""Persistent, review-gated task workflow for paper-code verification.

This first workflow layer intentionally stops before Docker execution. It turns a
local repository into a task, invokes static analysis, and requires an explicit
human approval before a future execution worker can use the generated draft.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from runtime_tests.analyzer.analyze_repository import analyze
from runtime_tests.analyzer.validate_pi_draft import evidence_pack, validate_draft
from runtime_tests.analyzer.liblinear_preflight import check as liblinear_preflight

STORE_PATH = WORKSPACE / "runtime_tests" / "workflow" / "tasks.json"
RUNNER_PATH = WORKSPACE / "runtime_tests" / "runner" / "run_verification.py"
CONFIG_ROOT = WORKSPACE / "runtime_tests" / "runner" / "configs"
STATES = {
    "submitted",
    "analyzing",
    "awaiting_human_confirmation",
    "ready_to_execute",
    "executing",
    "evidence_collected",
    "completed",
    "failed",
}
ALLOWED_TRANSITIONS = {
    "submitted": {"analyzing", "failed"},
    "analyzing": {"awaiting_human_confirmation", "failed"},
    "awaiting_human_confirmation": {"ready_to_execute", "failed"},
    "ready_to_execute": {"executing", "failed"},
    "executing": {"evidence_collected", "failed"},
    "evidence_collected": {"completed", "failed"},
    "completed": set(),
    "failed": set(),
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_store(path: Path = STORE_PATH) -> dict:
    if not path.exists():
        return {"schema_version": "0.1.0", "tasks": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_store(store: dict, path: Path = STORE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def get_task(store: dict, task_id: str) -> dict:
    for task in store["tasks"]:
        if task["task_id"] == task_id:
            return task
    raise KeyError(f"Task not found: {task_id}")


def transition(task: dict, target: str, reason: str) -> None:
    if target not in STATES:
        raise ValueError(f"Unknown state: {target}")
    if target not in ALLOWED_TRANSITIONS[task["state"]]:
        raise ValueError(f"Invalid transition: {task['state']} -> {target}")
    task["history"].append({"at": now(), "from": task["state"], "to": target, "reason": reason})
    task["state"] = target
    task["updated_at"] = now()


def create_task(repository: Path, project: str | None = None, store_path: Path = STORE_PATH) -> dict:
    store = load_store(store_path)
    repository = repository.resolve()
    task = {
        "task_id": f"PCV-TASK-{uuid.uuid4().hex[:8].upper()}",
        "project": project or repository.name,
        "repository_path": str(repository),
        "state": "submitted",
        "created_at": now(),
        "updated_at": now(),
        "analysis_draft": None,
        "pi_draft_review": None,
        "approval": None,
        "history": [{"at": now(), "from": None, "to": "submitted", "reason": "Local repository submitted for static analysis."}],
    }
    store["tasks"].append(task)
    save_store(store, store_path)
    return task


def analyze_task(task_id: str, store_path: Path = STORE_PATH) -> dict:
    store = load_store(store_path)
    task = get_task(store, task_id)
    transition(task, "analyzing", "Static repository analysis started.")
    try:
        task["analysis_draft"] = analyze(Path(task["repository_path"]), task["project"])
        transition(task, "awaiting_human_confirmation", "Static analysis draft generated; human approval is required before execution.")
    except Exception as error:
        transition(task, "failed", f"Static analysis failed: {error}")
        raise
    finally:
        save_store(store, store_path)
    return task


def approve_task(task_id: str, reviewer: str, note: str, store_path: Path = STORE_PATH) -> dict:
    if not reviewer.strip() or not note.strip():
        raise ValueError("Reviewer and approval note are required.")
    store = load_store(store_path)
    task = get_task(store, task_id)
    if task.get("pi_draft_review"):
        review = task["pi_draft_review"]
        validation = validate_draft(
            evidence_pack(Path(task["repository_path"]), review["allowed_files"]),
            json.loads(Path(review["draft_path"]).read_text(encoding="utf-8")),
        )
        review["validation"] = validation
        save_store(store, store_path)
        if not validation["passed"]:
            raise ValueError("Pi draft failed evidence validation; approval is blocked: " + "; ".join(validation["errors"]))
    transition(task, "ready_to_execute", "Human reviewer approved the analysis draft for a future bounded execution.")
    task["approval"] = {"reviewer": reviewer.strip(), "note": note.strip(), "approved_at": now()}
    save_store(store, store_path)
    return task


def attach_pi_draft(task_id: str, draft_path: Path, allowed_files: list[str], store_path: Path = STORE_PATH) -> dict:
    """Attach and validate a read-only Pi suggestion while awaiting review."""
    store = load_store(store_path)
    task = get_task(store, task_id)
    if task["state"] != "awaiting_human_confirmation":
        raise ValueError("Pi drafts can only be attached before human approval.")
    draft_path = draft_path.resolve(strict=True)
    validation = validate_draft(
        evidence_pack(Path(task["repository_path"]), allowed_files),
        json.loads(draft_path.read_text(encoding="utf-8")),
    )
    task["pi_draft_review"] = {
        "draft_path": str(draft_path),
        "allowed_files": allowed_files,
        "validation": validation,
        "checked_at": now(),
    }
    task["updated_at"] = now()
    save_store(store, store_path)
    return task


def checked_config(task: dict, config_path: Path) -> tuple[Path, dict]:
    config_path = config_path.resolve()
    if CONFIG_ROOT.resolve() not in config_path.parents or config_path.suffix.lower() != ".json":
        raise ValueError("Execution configurations must be JSON files in runtime_tests/runner/configs.")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    configured_repo = (WORKSPACE / config["repository_path"]).resolve()
    task_repo = Path(task["repository_path"]).resolve()
    if configured_repo != task_repo:
        raise ValueError("The selected runner configuration does not match the task repository.")
    return config_path, config


def execute_task(task_id: str, config_path: Path, dry_run: bool = False, store_path: Path = STORE_PATH) -> dict:
    store = load_store(store_path)
    task = get_task(store, task_id)
    if task["state"] != "ready_to_execute":
        raise ValueError("Only an approved ready_to_execute task can be sent to the Docker runner.")
    config_path, config = checked_config(task, config_path)
    plan = {
        "config": str(config_path.relative_to(WORKSPACE)),
        "repository": config["repository_path"],
        "image": config["image"],
        "limits": config["resource_limits"],
    }
    if dry_run:
        task["execution_plan"] = plan
        task["updated_at"] = now()
        save_store(store, store_path)
        return task

    if config.get("project") == "LIBLINEAR":
        task["preflight"] = liblinear_preflight(Path(task["repository_path"]), config_path, WORKSPACE / config["dockerfile"])
        save_store(store, store_path)
        if not task["preflight"]["passed"]:
            raise ValueError("Execution prerequisites not met; Docker was not started. Inspect task preflight checks.")

    transition(task, "executing", "Approved configuration passed repository-match check; Docker runner started.")
    save_store(store, store_path)
    completed = subprocess.run(
        [sys.executable, str(RUNNER_PATH), "--config", str(config_path)],
        cwd=WORKSPACE,
        text=True,
        capture_output=True,
        env=os.environ.copy(),
        check=False,
    )
    task["runner_summary"] = {
        "return_code": completed.returncode,
        "stdout": completed.stdout[-4000:],
        "stderr": completed.stderr[-4000:],
        "finished_at": now(),
    }
    try:
        runner_result = json.loads(completed.stdout)
        result_path = Path(runner_result["result"])
        if not result_path.is_file():
            raise ValueError("Runner did not create the declared result.json.")
        task["runner_result"] = runner_result
        transition(task, "evidence_collected", "Runner created its schema-validated evidence package.")
        transition(task, "completed", f"Verification worker finished with outcome: {runner_result['outcome']}.")
    except (json.JSONDecodeError, KeyError, ValueError) as error:
        transition(task, "failed", f"Runner did not produce a usable evidence result: {error}")
    save_store(store, store_path)
    return task


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=STORE_PATH, help="Task-store JSON path")
    sub = parser.add_subparsers(dest="action", required=True)
    submit = sub.add_parser("submit", help="Create a task from a local repository")
    submit.add_argument("--repository", required=True, type=Path)
    submit.add_argument("--project")
    analyze_parser = sub.add_parser("analyze", help="Perform static analysis and pause for approval")
    analyze_parser.add_argument("--task", required=True)
    approve = sub.add_parser("approve", help="Approve an analysis draft for a later executor")
    approve.add_argument("--task", required=True)
    approve.add_argument("--reviewer", required=True)
    approve.add_argument("--note", required=True)
    pi = sub.add_parser("attach-pi", help="Check a Pi draft against allowed repository files before approval")
    pi.add_argument("--task", required=True)
    pi.add_argument("--draft", required=True, type=Path)
    pi.add_argument("--allow", action="append", required=True, help="Repository-relative evidence file; repeat per file")
    execute = sub.add_parser("execute", help="Send an approved task to the existing Docker runner")
    execute.add_argument("--task", required=True)
    execute.add_argument("--config", required=True, type=Path)
    execute.add_argument("--dry-run", action="store_true", help="Validate task/config matching without starting Docker")
    sub.add_parser("list", help="List saved workflow tasks")
    args = parser.parse_args()
    if args.action == "submit":
        result = create_task(args.repository, args.project, args.store)
    elif args.action == "analyze":
        result = analyze_task(args.task, args.store)
    elif args.action == "approve":
        result = approve_task(args.task, args.reviewer, args.note, args.store)
    elif args.action == "attach-pi":
        result = attach_pi_draft(args.task, args.draft, args.allow, args.store)
    elif args.action == "execute":
        result = execute_task(args.task, args.config, args.dry_run, args.store)
    else:
        result = load_store(args.store)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
