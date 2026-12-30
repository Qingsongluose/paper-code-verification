#!/usr/bin/env python3
"""Run one repository in Docker and write a schema-validated evidence package."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


WORKSPACE = Path(__file__).resolve().parents[2]
EVIDENCE_ROOT = WORKSPACE / "runtime_tests" / "evidence"
SCHEMA_PATH = EVIDENCE_ROOT / "schema" / "run-result.schema.json"
VALIDATOR_PATH = EVIDENCE_ROOT / "validate_result.ps1"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(WORKSPACE.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def find_docker() -> Path:
    discovered = shutil.which("docker")
    if discovered:
        return Path(discovered)

    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "DockerDesktop" / "resources" / "bin" / "docker.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Docker" / "Docker" / "resources" / "bin" / "docker.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Docker CLI was not found. Start Docker Desktop or install Docker first.")


def command_text(parts: list[str]) -> str:
    return subprocess.list2cmdline(parts)


def run_logged(parts: list[str], log_path: Path, env: dict[str, str], timeout_seconds: int | None = None) -> tuple[int, float]:
    started = time.monotonic()
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        log.write("COMMAND: " + command_text(parts) + "\n\n")
        log.flush()
        try:
            completed = subprocess.run(parts, stdout=log, stderr=subprocess.STDOUT, env=env, check=False, timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            log.write(f"\nBUILD TIMEOUT: {timeout_seconds} seconds; execution not started.\n")
            return 124, round(time.monotonic() - started, 3)
    return completed.returncode, round(time.monotonic() - started, 3)


def run_container(
    parts: list[str],
    stdout_path: Path,
    stderr_path: Path,
    timeout_seconds: int,
    env: dict[str, str],
    docker: Path,
    container_name: str,
) -> tuple[int | None, float, bool]:
    started = time.monotonic()
    timed_out = False
    with stdout_path.open("w", encoding="utf-8", errors="replace") as stdout, stderr_path.open(
        "w", encoding="utf-8", errors="replace"
    ) as stderr:
        stdout.write("COMMAND: " + command_text(parts) + "\n\n")
        stdout.flush()
        process = subprocess.Popen(parts, stdout=stdout, stderr=stderr, env=env)
        try:
            return_code = process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            subprocess.run(
                [str(docker), "rm", "-f", container_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                check=False,
            )
            try:
                return_code = process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                return_code = None
    elapsed = time.monotonic() - started
    # Windows can suspend while wait() is blocked and return a completed child
    # after resume without raising TimeoutExpired. Still enforce the elapsed
    # wall-clock budget instead of classifying that run as an in-budget success.
    if elapsed > timeout_seconds and not timed_out:
        timed_out = True
        with stderr_path.open('a', encoding='utf-8') as stderr:
            stderr.write(f'\nWALL_CLOCK_LIMIT_EXCEEDED: {elapsed:.3f}s > {timeout_seconds}s; process exit code was {return_code}.\n')
    return return_code, round(elapsed, 3), timed_out


def validate_result(result_path: Path) -> None:
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        raise RuntimeError("PowerShell is required for local JSON Schema validation.")
    completed = subprocess.run(
        [
            shell,
            "-NoProfile",
            "-File",
            str(VALIDATOR_PATH),
            "-ResultPath",
            str(result_path),
            "-SchemaPath",
            str(SCHEMA_PATH),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError((completed.stdout + "\n" + completed.stderr).strip())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="Repository run configuration JSON")
    parser.add_argument("--skip-build", action="store_true", help="Use an existing Docker image")
    parser.add_argument(
        "--output-root",
        type=Path,
        default=EVIDENCE_ROOT / "automated-runs",
        help="Directory that receives the run directory",
    )
    parser.add_argument("--no-index", action="store_true", help="Do not update the formal automated-run index")
    args = parser.parse_args()

    config_path = args.config.resolve()
    config = load_json(config_path)
    docker = find_docker().resolve()
    env = os.environ.copy()
    env["PATH"] = str(docker.parent) + os.pathsep + env.get("PATH", "")

    repo = (WORKSPACE / config["repository_path"]).resolve()
    dockerfile = (WORKSPACE / config["dockerfile"]).resolve()
    if not repo.is_dir() or not dockerfile.is_file():
        raise FileNotFoundError("The configured repository or Dockerfile does not exist.")

    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    if revision != config["revision"]:
        raise RuntimeError(f"Revision mismatch: expected {config['revision']}, found {revision}")

    utc_now = datetime.now(timezone.utc)
    local_now = datetime.now().astimezone()
    run_id = f"{config['paper_code_id']}-{utc_now.strftime('%Y-%m-%dT%H%M%SZ')}"
    output_root = args.output_root.resolve()
    run_dir = output_root / run_id
    artifacts_dir = run_dir / "artifacts"
    run_dir.mkdir(parents=True, exist_ok=False)
    artifacts_dir.mkdir()

    build_log = run_dir / "build.log"
    stdout_log = run_dir / "stdout.log"
    stderr_log = run_dir / "stderr.log"

    build_parts = [
        str(docker),
        "build",
        "--progress=plain",
        "-t",
        config["image"],
        "-f",
        str(dockerfile),
        str(repo),
    ]
    if args.skip_build:
        build_log.write_text("Build skipped by --skip-build.\n", encoding="utf-8")
        build_code, build_seconds = 0, 0.0
    else:
        build_code, build_seconds = run_logged(build_parts, build_log, env, config.get("build_timeout_seconds"))

    container_name = run_id.lower().replace(":", "-")
    limits = config["resource_limits"]
    mount_arg = f"type=bind,source={artifacts_dir.resolve()},target=/evidence"
    run_parts = [
        str(docker),
        "run",
        "--name",
        container_name,
        "--network",
        limits["network"],
        "--cpus",
        str(limits["cpus"]),
        "--memory",
        f"{limits['memory_mb']}m",
        "--pids-limit",
        str(limits["pids"]),
        "--mount",
        mount_arg,
        config["image"],
        "sh",
        "-lc",
        config["container_command"],
    ]

    run_code: int | None = None
    run_seconds = 0.0
    timed_out = False
    if build_code == 0:
        run_code, run_seconds, timed_out = run_container(
            run_parts,
            stdout_log,
            stderr_log,
            int(limits["timeout_seconds"]),
            env,
            docker,
            container_name,
        )
        subprocess.run(
            [str(docker), "rm", "-f", container_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            check=False,
        )
    else:
        stdout_log.write_text("Run not started because the image build failed.\n", encoding="utf-8")
        stderr_log.write_text("", encoding="utf-8")

    outputs = []
    missing = []
    for artifact in config["required_artifacts"]:
        artifact_path = artifacts_dir / artifact["name"]
        if artifact_path.is_file() and artifact_path.stat().st_size > 0:
            outputs.append(
                {
                    "name": artifact["name"],
                    "observation": artifact["observation"],
                    "sha256": sha256(artifact_path),
                    "size_bytes": artifact_path.stat().st_size,
                }
            )
        else:
            missing.append(artifact["name"])

    stdout_text = stdout_log.read_text(encoding="utf-8", errors="replace")
    stdout_checks = config.get("stdout_checks", [])
    missing_stdout_checks = [text for text in stdout_checks if text not in stdout_text]

    if build_code != 0:
        outcome = "failed"
        summary = "Docker image build failed; repository execution did not start."
    elif timed_out:
        outcome = "partial" if outputs else "failed"
        summary = "The container exceeded the configured time limit."
    elif run_code == 0 and not missing and not missing_stdout_checks:
        changed = any(item["kind"] in {"compatibility", "environment"} for item in config["modifications"])
        outcome = "success_with_modifications" if changed else "success"
        summary = "The bounded repository workflow completed and produced all required artifacts."
    elif outputs:
        outcome = "partial"
        summary = "The workflow produced some artifacts but did not complete all checks."
    else:
        outcome = "failed"
        summary = "The repository workflow did not complete successfully."

    basis = [
        f"Docker build exit code: {build_code}",
        f"Container exit code: {run_code}",
        f"Timed out: {str(timed_out).lower()}",
        f"Required artifacts found: {len(outputs)}/{len(config['required_artifacts'])}",
    ]
    if missing:
        basis.append("Missing artifacts: " + ", ".join(missing))
    basis.append(f"Required stdout checks found: {len(stdout_checks) - len(missing_stdout_checks)}/{len(stdout_checks)}")
    if missing_stdout_checks:
        basis.append("Missing stdout checks: " + "; ".join(missing_stdout_checks))

    result = {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "paper_code_id": config["paper_code_id"],
        "project": config["project"],
        "repository": {
            "url": config["repository_url"],
            "revision": revision,
            "local_path": rel(repo),
            "dockerfile": rel(dockerfile),
        },
        "verification_level": "executability",
        "outcome": outcome,
        "tested_at": local_now.strftime("%Y-%m-%d"),
        "environment": {
            "container_image": config["image"],
            "base_image": config["base_image"],
            "dependencies": config["dependencies"],
        },
        "resource_limits": limits,
        "commands": {"build": command_text(build_parts), "run": command_text(run_parts)},
        "execution": {
            "build_exit_code": build_code,
            "run_exit_code": run_code,
            "timed_out": timed_out,
            "build_seconds": build_seconds,
            "run_seconds": run_seconds,
        },
        "modifications": config["modifications"],
        "outputs": outputs,
        "evidence": {
            "record_source": "automated_run",
            "raw_logs_preserved": True,
            "source_notes": "Generated by runtime_tests/runner/run_verification.py",
            "build_log": rel(build_log),
            "stdout_log": rel(stdout_log),
            "stderr_log": rel(stderr_log),
        },
        "decision": {"summary": summary, "basis": basis},
    }

    timing = {
        "run_id": run_id,
        "started_at_utc": utc_now.isoformat(),
        "build_seconds": build_seconds,
        "run_seconds": run_seconds,
        "timed_out": timed_out,
    }
    result_path = run_dir / "result.json"
    write_json(run_dir / "timing.json", timing)
    write_json(result_path, result)
    validate_result(result_path)

    if not args.no_index:
        indexed_runs = []
        for existing_path in sorted(output_root.glob("PCV-*/result.json")):
            existing = load_json(existing_path)
            indexed_runs.append(
                {
                    "run_id": existing["run_id"],
                    "paper_code_id": existing["paper_code_id"],
                    "project": existing["project"],
                    "tested_at": existing.get("tested_at"),
                    "outcome": existing["outcome"],
                    "result": rel(existing_path),
                }
            )
        latest_by_project = {}
        for item in indexed_runs:
            latest_by_project[item["paper_code_id"]] = item
        latest_runs = [latest_by_project[key] for key in sorted(latest_by_project)]
        counts = {}
        for item in latest_runs:
            counts[item["outcome"]] = counts.get(item["outcome"], 0) + 1
        write_json(
            output_root / "index.json",
            {
                "schema_version": "1.0.0",
                "updated_at": local_now.isoformat(),
                "latest_counts": counts,
                "latest_runs": latest_runs,
                "runs": indexed_runs,
            },
        )

    print(json.dumps({"run_id": run_id, "outcome": outcome, "result": str(result_path)}, indent=2))
    return 0 if outcome in {"success", "success_with_modifications"} else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
