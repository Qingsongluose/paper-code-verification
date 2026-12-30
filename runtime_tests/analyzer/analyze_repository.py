"""Create a reviewable runtime-configuration draft from a local code repository.

The analyzer does not execute repository code. It inspects repository metadata,
dependency files, README text, and Git metadata, then writes a draft JSON file that
must be reviewed before a Dockerfile or runner configuration is created.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import Counter
from pathlib import Path


WORKSPACE = Path(__file__).resolve().parents[2]
DEFAULT_LIMITS = {"cpus": 1, "memory_mb": 512, "pids": 128, "network": "none", "timeout_seconds": 180}
DEPENDENCY_FILES = ["requirements.txt", "pyproject.toml", "setup.py", "Pipfile", "environment.yml", "package.json", "Makefile", "CMakeLists.txt", "pom.xml", "Cargo.toml", "go.mod"]
README_NAMES = ["README.md", "README.rst", "README.txt", "README"]
LANGUAGE_SUFFIXES = {
    ".py": "Python", ".c": "C", ".h": "C/C++", ".cc": "C++", ".cpp": "C++", ".cxx": "C++",
    ".java": "Java", ".scala": "Scala", ".js": "JavaScript", ".ts": "TypeScript", ".r": "R",
    ".m": "MATLAB", ".sh": "Shell", ".go": "Go", ".rs": "Rust",
}
COMMAND_PATTERNS = [
    re.compile(r"^\s*(?:python(?:3)?|python2|pip|pip3|make|cmake|java|node|npm|cargo|go)\b.*$", re.I),
    re.compile(r"^\s*(?:deepwalk|train|predict|fasttext|glove)\b.*$", re.I),
    re.compile(r"^\s*\./[\w./-]+.*$"),
]


def read_text(path: Path, max_chars: int = 12000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    except OSError:
        return ""


def git_value(repo: Path, args: list[str]) -> str | None:
    try:
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def detect_languages(repo: Path) -> list[dict[str, int | str]]:
    counts: Counter[str] = Counter()
    for path in repo.rglob("*"):
        if not path.is_file() or ".git" in path.parts or len(path.relative_to(repo).parts) > 6:
            continue
        language = LANGUAGE_SUFFIXES.get(path.suffix.lower())
        if language:
            counts[language] += 1
    return [{"language": name, "files": count} for name, count in counts.most_common()]


def find_first(repo: Path, names: list[str]) -> Path | None:
    for name in names:
        candidate = repo / name
        if candidate.is_file():
            return candidate
    return None


def find_dependencies(repo: Path) -> list[str]:
    return [name for name in DEPENDENCY_FILES if (repo / name).is_file()]


def command_category(command: str) -> str:
    lower = command.lower()
    if any(token in lower for token in ("pip install", "npm install", "make", "cmake", "setup.py install")):
        return "install_or_build"
    return "run_or_evaluate"


def extract_commands(readme: str) -> list[dict[str, int | str]]:
    commands: list[dict[str, int | str]] = []
    in_block = False
    rst_block = False
    for line_number, raw_line in enumerate(readme.splitlines(), start=1):
        line = raw_line.strip()
        if line.startswith("```"):
            in_block = not in_block
            continue
        if raw_line.rstrip().endswith("::"):
            rst_block = True
            continue
        if rst_block and line and not raw_line.startswith((" ", "\t")):
            rst_block = False
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^[$>#]\s*", "", line)
        candidates = [line] if in_block or rst_block else []
        inline = re.findall(r"[`']((?:make|pip(?:3)?|python(?:3)?|deepwalk|train|predict|fasttext)(?:\s+[^`']+)?)['`]", raw_line, flags=re.I)
        candidates.extend(inline)
        for candidate in candidates:
            candidate = candidate.strip().rstrip(".")
            if any(pattern.match(candidate) for pattern in COMMAND_PATTERNS):
                commands.append({"command": candidate, "category": command_category(candidate), "source_line": line_number})
    unique: list[dict[str, int | str]] = []
    seen: set[str] = set()
    for item in commands:
        if item["command"] not in seen:
            seen.add(str(item["command"]))
            unique.append(item)
    return unique[:12]


def infer_environment(dependencies: list[str], languages: list[dict[str, int | str]]) -> tuple[list[str], str, list[str]]:
    language_names = {item["language"] for item in languages}
    hints: list[str] = []
    suggestions: list[str] = []
    if "requirements.txt" in dependencies or "pyproject.toml" in dependencies or "setup.py" in dependencies:
        hints.append("Python dependencies detected")
        suggestions.append("Start from a pinned python:<version>-slim image after checking supported interpreter versions.")
    if "Makefile" in dependencies or "CMakeLists.txt" in dependencies or {"C", "C++"} & language_names:
        hints.append("native build files or C/C++ sources detected")
        suggestions.append("Consider a Debian or Ubuntu base image with build-essential and the documented compiler toolchain.")
    if "package.json" in dependencies:
        hints.append("Node package manifest detected")
        suggestions.append("Check the engines field and lockfile before selecting a Node image.")
    if "pom.xml" in dependencies:
        hints.append("Maven project detected")
        suggestions.append("Check Maven and JDK version requirements before selecting a Java base image.")
    if not hints:
        hints.append("No recognized root dependency manifest was found")
        suggestions.append("Review README instructions and repository subdirectories before generating a Dockerfile.")
    confidence = "medium" if dependencies else "low"
    return hints, confidence, suggestions


def analyze(repo: Path, project_name: str | None = None, repository_url: str | None = None) -> dict:
    repo = repo.resolve()
    if not repo.is_dir():
        raise FileNotFoundError(f"Repository does not exist: {repo}")
    readme_path = find_first(repo, README_NAMES)
    readme = read_text(readme_path) if readme_path else ""
    dependencies = find_dependencies(repo)
    languages = detect_languages(repo)
    env_hints, confidence, environment_suggestions = infer_environment(dependencies, languages)
    commands = extract_commands(readme)
    revision = git_value(repo, ["rev-parse", "HEAD"])
    origin = repository_url or git_value(repo, ["config", "--get", "remote.origin.url"])
    entry_candidates = []
    for name in ["main.py", "run.py", "train.py", "setup.py", "Makefile", "CMakeLists.txt"]:
        if (repo / name).is_file():
            entry_candidates.append(name)
    return {
        "schema_version": "0.1.0",
        "kind": "repository_analysis_draft",
        "review_required": True,
        "project": project_name or repo.name,
        "repository": {
            "local_path": str(repo.relative_to(WORKSPACE)) if repo.is_relative_to(WORKSPACE) else str(repo),
            "url": origin,
            "revision": revision,
        },
        "observed": {
            "readme": readme_path.name if readme_path else None,
            "dependency_files": dependencies,
            "languages": languages,
            "entry_file_candidates": entry_candidates,
            "readme_command_candidates": commands,
        },
        "draft": {
            "resource_limits": DEFAULT_LIMITS,
            "environment_hints": env_hints,
            "environment_suggestions": environment_suggestions,
            "command_confidence": "medium" if commands else "low",
            "recommended_next_step": "Review the README command candidates, choose a bounded smoke-test command, then create a Dockerfile and runner configuration.",
        },
        "limitations": [
            "This draft is produced from static repository inspection and does not execute code.",
            "A human reviewer must confirm the selected base image, dependencies, smoke-test command, outputs, and any source modifications.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, type=Path, help="Local repository path")
    parser.add_argument("--project", help="Optional display name")
    parser.add_argument("--repository-url", help="Optional source URL when no Git remote is set")
    parser.add_argument("--output", type=Path, help="Output JSON path; defaults to stdout")
    args = parser.parse_args()
    draft = analyze(args.repository, args.project, args.repository_url)
    rendered = json.dumps(draft, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(args.output)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
