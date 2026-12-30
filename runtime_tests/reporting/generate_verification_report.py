"""Generate a readable Markdown verification report from automated evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


WORKSPACE = Path(__file__).resolve().parents[2]
DEFAULT_INDEX = WORKSPACE / "runtime_tests" / "evidence" / "automated-runs" / "index.json"
DEFAULT_OUTPUT = WORKSPACE / "runtime_tests" / "reporting" / "latest_verification_report.md"


LABELS = {
    "success": "Successfully Executed",
    "success_with_modifications": "Executed with Modifications",
    "partial": "Partially Executed",
    "failed": "Failed",
    "not_verifiable": "Not Verifiable",
}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def relative(path: Path) -> str:
    return path.resolve().relative_to(WORKSPACE.resolve()).as_posix()


def generate(index_path: Path = DEFAULT_INDEX) -> str:
    index_path = index_path.resolve()
    index = load_json(index_path)
    latest_runs = index.get("latest_runs", [])
    counts = index.get("latest_counts", {})
    lines = [
        "# Paper Code Verification Report",
        "",
        "## Scope",
        "",
        "This report summarizes bounded executability tests. A successful test means that the recorded Docker workflow built and produced the declared smoke-test outputs. It does not establish that the full paper experiment was reproduced or that the paper's scientific claims are correct.",
        "",
        "## Latest Summary",
        "",
        f"- Evidence index updated: `{index.get('updated_at', 'not recorded')}`",
        f"- Candidate repositories: **{len(latest_runs)}**",
        f"- Successfully Executed: **{counts.get('success', 0)}**",
        f"- Executed with Modifications: **{counts.get('success_with_modifications', 0)}**",
        f"- Partially Executed: **{counts.get('partial', 0)}**",
        f"- Failed: **{counts.get('failed', 0)}**",
        "",
        "## Results",
        "",
        "| ID | Project | Outcome | Tested | Evidence |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in latest_runs:
        lines.append(
            f"| {item['paper_code_id']} | {item['project']} | {LABELS.get(item['outcome'], item['outcome'])} | {item.get('tested_at', 'not recorded')} | `{item['result']}` |"
        )

    for item in latest_runs:
        result_path = (WORKSPACE / item["result"]).resolve()
        result = load_json(result_path)
        limits = result["resource_limits"]
        execution = result.get("execution", {})
        lines.extend([
            "",
            f"## {item['paper_code_id']} {item['project']}",
            "",
            f"**Outcome:** {LABELS.get(result['outcome'], result['outcome'])}",
            "",
            f"**Repository:** `{result['repository']['url']}`  ",
            f"**Pinned revision:** `{result['repository']['revision']}`  ",
            f"**Docker image:** `{result['environment']['container_image']}` based on `{result['environment']['base_image']}`  ",
            f"**Bounded limits:** {limits['cpus']} CPU, {limits['memory_mb']} MB memory, {limits['pids']} processes, network `{limits['network']}`, timeout {limits.get('timeout_seconds', 'not recorded')} seconds.  ",
            f"**Execution:** build exit `{execution.get('build_exit_code')}`, run exit `{execution.get('run_exit_code')}`, timed out `{execution.get('timed_out')}`, build {execution.get('build_seconds')} seconds, run {execution.get('run_seconds')} seconds.",
            "",
            f"**Decision:** {result['decision']['summary']}",
            "",
            "**Decision basis:**",
            *[f"- {entry}" for entry in result['decision']['basis']],
            "",
            "**Modifications:**",
            *[f"- {entry['kind']}: {entry['description']}" for entry in result.get('modifications', [])],
            "",
            "**Outputs:**",
            *[f"- `{entry['name']}`: {entry.get('size_bytes', 'not recorded')} bytes; SHA-256 `{entry.get('sha256', 'not recorded')}`. {entry['observation']}" for entry in result.get('outputs', [])],
            "",
            "**Raw evidence:**",
            f"- Build log: `{result['evidence'].get('build_log', 'not recorded')}`",
            f"- Standard output: `{result['evidence'].get('stdout_log', 'not recorded')}`",
            f"- Error output: `{result['evidence'].get('stderr_log', 'not recorded')}`",
        ])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(generate(args.index), encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
