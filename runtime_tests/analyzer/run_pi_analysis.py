"""Run local Pi on a numbered evidence pack, then validate the draft it returns."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

try:
    from runtime_tests.analyzer.validate_pi_draft import evidence_pack, public_evidence_pack, validate_draft
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from runtime_tests.analyzer.validate_pi_draft import evidence_pack, public_evidence_pack, validate_draft


PROMPT_PATH = Path(__file__).resolve().parent / "pi_prompts" / "read_only_repository_analysis.txt"
from runtime_tests.analyzer.response_contract import validate_response


def run_analysis(repository: Path, allowed_files: list[str], model: str = "qwen2:7b-instruct") -> dict:
    pack = evidence_pack(repository, allowed_files)
    template = PROMPT_PATH.read_text(encoding="utf-8")
    prompt = template.replace("{{REPOSITORY}}", repository.resolve().name).replace(
        "{{EVIDENCE_PACK}}", json.dumps(public_evidence_pack(pack), ensure_ascii=False)
    )
    pi = shutil.which("pi")
    if not pi:
        raise FileNotFoundError("Pi CLI was not found on PATH")
    # Windows has a short command-line limit. Pi's @file syntax loads the
    # evidence pack without placing its full content in the process arguments.
    with tempfile.TemporaryDirectory(prefix="pcv-pi-") as temporary:
        prompt_file = Path(temporary) / "evidence-prompt.md"
        prompt_file.write_text(prompt, encoding="utf-8")
        completed = subprocess.run(
            [
                pi, "--provider", "ollama", "--model", model,
                "--no-tools", "--no-session", "--no-extensions", "--no-skills",
                "--no-context-files", "--print", f"@{prompt_file}",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
    if completed.returncode != 0:
        raise RuntimeError(f"Pi exited with code {completed.returncode}: {completed.stderr[-1000:]}")
    checked = validate_response(pack, completed.stdout)
    output = checked["agent_output"]
    validation = checked["validation"]
    return {
        "schema_version": "0.2.0",
        "kind": "pi_agent_analysis_pilot",
        "review_required": True,
        "approved_for_execution": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "repository": {"project": repository.resolve().name, "local_path": str(repository.resolve())},
        "agent_runtime": {"agent": "Pi Coding Agent", "provider": "ollama", "model": model, "allowed_tools": [], "session_persisted": False},
        "allowed_evidence_files": allowed_files,
        "agent_output": output,
        "validation": validation,
        "raw_response": completed.stdout,
        "normalization": checked["normalization"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--allow", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="qwen2:7b-instruct")
    args = parser.parse_args()
    try:
        record = run_analysis(args.repository, args.allow, args.model)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"Pi analysis failed: {error}", file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), **record["validation"]}, indent=2, ensure_ascii=False))
    return 0 if record["validation"]["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
