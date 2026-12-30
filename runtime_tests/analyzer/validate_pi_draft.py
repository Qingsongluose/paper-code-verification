"""Check whether a Pi draft's quoted evidence comes from allowed repository files.

This is a read-only, deterministic gate. Passing means citations are traceable;
it does not mean a proposed command is safe or scientifically appropriate.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


MAX_FILE_BYTES = 128_000
CLAIM_TYPES = {"command", "dependency", "version", "language", "material", "output"}
VALIDATION_RULE_VERSION = "0.3.1-command-completeness"


def documented_command(line: str) -> str | None:
    """Conservative single-line extraction; no shell execution or rewriting.

    Strip only presentation wrappers. Never strip flags, assignments, paths,
    redirections, comments or chain operators. Unsupported prose fails closed.
    """
    text = line.strip()
    if not text or text.endswith("\\"):
        return None
    # Explicit inline instructions, including LIBLINEAR's `make' notation.
    inline = re.findall(r"\b(?:type|run|execute)\s+`([^`'\n]+)[`']", text, flags=re.I)
    if inline:
        return inline[0] if len(inline) == 1 else None
    text = re.sub(r"^(?:Run|Command|Example):\s*", "", text, flags=re.I)
    text = re.sub(r"^(?:[0-9]+\.\s+|[-*]\s+)", "", text)
    wrapper = re.fullmatch(r"(`{1,3})(.+?)\1", text)
    if wrapper:
        text = wrapper.group(2).strip()
        # RST examples conventionally use ``$tool --flags`` without a space.
        # Limit this presentation rule to a paired double-backtick literal,
        # a lowercase executable name and option arguments. Never strip an
        # uppercase shell variable or a $ occurring inside the command.
        if wrapper.group(1) == "``" and re.match(r"^\$[a-z][a-z0-9_-]*\s+--", text):
            text = text[1:]
    text = re.sub(r"^[$#]\s+", "", text)
    if not text or text.startswith("```") or text.endswith("\\"):
        return None
    if text.endswith("`"):
        return None
    return text


def check_complete_command(pack: dict, field: str, command: str, item: dict, errors: list[str]) -> None:
    # Compare against the actual complete source line, not a model-cropped quote.
    match = re.fullmatch(r"(.+):L([1-9][0-9]*)", str(item.get("evidence_id", "")))
    if not match or match.group(1) not in pack["files"]:
        errors.append(f"{field}: full-command validation requires a single source line")
        return
    lines = pack["files"][match.group(1)]["lines"]
    index = int(match.group(2)) - 1
    if index >= len(lines):
        return  # check_reference already reports the invalid reference.
    source = lines[index]["text"]
    following_options = index + 1 < len(lines) and lines[index + 1]["text"].lstrip().startswith("--")
    if (index > 0 and lines[index - 1]["text"].rstrip().endswith("\\")) or source.rstrip().endswith("\\") or following_options or source.lstrip().startswith("--"):
        errors.append(f"{field}: multiline command requires manual review; single-line extraction is unsupported")
        return
    expected = documented_command(source)
    if expected is None or command.strip() != expected:
        errors.append(f"{field}: command is incomplete or altered; preserve the full documented command including environment assignments, arguments and paths")


def evidence_pack(repository: Path, allowed_files: list[str]) -> dict:
    root = repository.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Repository must be a directory")
    if not allowed_files:
        raise ValueError("At least one allowed file is required")
    files: dict[str, dict] = {}
    for name in allowed_files:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Allowed file names must be nonempty strings")
        path = (root / name).resolve(strict=True)
        if root not in path.parents or not path.is_file():
            raise ValueError(f"Evidence file is outside the repository or not a file: {name}")
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError(f"Evidence file is too large: {name}")
        relative = path.relative_to(root).as_posix()
        if relative in files:
            raise ValueError(f"Duplicate evidence file: {relative}")
        content = path.read_text(encoding="utf-8", errors="replace")
        files[relative] = {
            "path": relative,
            "lines": [
                {"id": f"{relative}:L{number}", "text": line}
                for number, line in enumerate(content.splitlines(), start=1)
            ],
            "content": content,
        }
    return {"repository": str(root), "files": files}


def public_evidence_pack(pack: dict) -> dict:
    return {
        "repository": pack["repository"],
        "files": [
            {"path": item["path"], "lines": item["lines"]}
            for item in pack["files"].values()
        ],
    }


def check_reference(pack: dict, field: str, reference: object, errors: list[str]) -> str | None:
    if not isinstance(reference, dict):
        errors.append(f"{field}: a source reference is required")
        return None
    quote = reference.get("evidence_quote")
    evidence_id = reference.get("evidence_id")
    source = reference.get("evidence_file")
    if not isinstance(quote, str) or not quote.strip():
        errors.append(f"{field}: evidence_quote is required")
        return None
    if evidence_id is not None:
        if not isinstance(evidence_id, str) or not re.fullmatch(r"(.+):L([1-9][0-9]*)", evidence_id):
            errors.append(f"{field}: evidence_id must include a line number, e.g. README.md:L8")
            if isinstance(evidence_id, str) and evidence_id in pack["files"]:
                if quote not in pack["files"][evidence_id]["content"]:
                    errors.append(f"{field}: evidence_quote does not occur in {evidence_id}")
            return None
        match = re.fullmatch(r"(.+):L([1-9][0-9]*)", evidence_id)
        assert match is not None
        source = match.group(1)
        if pack.get("allowed_evidence_ids") is not None and evidence_id not in pack["allowed_evidence_ids"]:
            errors.append(f"{field}: evidence_id is outside the lines supplied to the model")
            return None
        if source not in pack["files"]:
            errors.append(f"{field}: evidence_id refers to a file outside the allowlist: {source}")
            return None
        lines = pack["files"][source]["lines"]
        line_number = int(match.group(2))
        if line_number > len(lines) or quote not in lines[line_number - 1]["text"]:
            errors.append(f"{field}: evidence_quote does not match {evidence_id}")
            return None
    elif not isinstance(source, str) or source not in pack["files"]:
        errors.append(f"{field}: evidence_file is outside the allowlist or missing: {source}")
        return None
    elif quote not in pack["files"][source]["content"]:
        errors.append(f"{field}: evidence_quote does not occur in {source}")
        return None
    return quote


def check_command(pack: dict, field: str, item: object, errors: list[str], require_line: bool = False) -> None:
    if not isinstance(item, dict):
        errors.append(f"{field}: expected an object")
        return
    if require_line and "evidence_id" not in item:
        errors.append(f"{field}: evidence_id with a line number is required")
    quote = check_reference(pack, field, item, errors)
    command = item.get("source_command", item.get("command"))
    if not isinstance(command, str) or not command.strip():
        errors.append(f"{field}: an explicit source command is required")
    elif quote is not None and command not in quote:
        errors.append(f"{field}: proposed command is not present in the quoted source")
    elif quote is not None:
        check_complete_command(pack, field, command, item, errors)


def validate_draft(pack: dict, draft: dict) -> dict:
    errors: list[str] = []
    output = draft.get("agent_output", draft)
    if not isinstance(output, dict):
        return {"passed": False, "errors": ["agent_output must be an object"]}
    claims = output.get("claims")
    if claims is not None:
        if not isinstance(claims, list):
            errors.append("claims must be an array")
        else:
            for position, claim in enumerate(claims):
                field = f"claims[{position}]"
                if not isinstance(claim, dict):
                    errors.append(f"{field}: expected an object")
                    continue
                kind, value = claim.get("type"), claim.get("value")
                if kind not in CLAIM_TYPES:
                    errors.append(f"{field}: unknown claim type: {kind}")
                if "evidence_id" not in claim:
                    errors.append(f"{field}: evidence_id with a line number is required")
                quote = check_reference(pack, field, claim, errors)
                if not isinstance(value, str) or not value.strip():
                    errors.append(f"{field}: value is required")
                elif quote is not None and value not in quote:
                    errors.append(f"{field}: claimed value is not present in the quoted source")
                elif quote is not None and kind == "command":
                    check_complete_command(pack, field, value, claim, errors)
        candidate = output.get("candidate_bounded_smoke_test")
        if candidate is not None:
            check_command(pack, "candidate_bounded_smoke_test", candidate, errors, require_line=True)
        commands = output.get("observed_install_or_build_commands", [])
        if not isinstance(commands, list):
            errors.append("observed_install_or_build_commands must be an array")
        else:
            for position, item in enumerate(commands):
                check_command(pack, f"observed_install_or_build_commands[{position}]", item, errors, require_line=True)
    else:
        # Legacy pilots use three different shapes. We can reject unsupported
        # claims without pretending they conform to the new evidence contract.
        errors.append("Legacy draft has no line-referenced claims; regenerate before approval")
        for field in ("candidate_build_command", "candidate_smoke_test_command"):
            if output.get(field):
                command = output[field]
                found = any(command in item["content"] for item in pack["files"].values())
                if found:
                    errors.append(f"{field}: command occurs in an allowed file but has no line citation")
                else:
                    errors.append(f"{field}: proposed command is absent from every allowed file")
        for field in ("observed_install_or_build_commands", "dependency_or_build_files"):
            items = output.get(field, [])
            if isinstance(items, list):
                for position, item in enumerate(items):
                    if isinstance(item, dict):
                        if field == "observed_install_or_build_commands":
                            check_command(pack, f"{field}[{position}]", item, errors)
                        else:
                            check_reference(pack, f"{field}[{position}]", item, errors)
        candidate = output.get("candidate_bounded_smoke_test")
        if candidate is not None:
            check_command(pack, "candidate_bounded_smoke_test", candidate, errors)
    return {"passed": not errors, "errors": errors, "rule_version": VALIDATION_RULE_VERSION}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--allow", action="append", required=True, help="Repository-relative source file; repeat for each file")
    parser.add_argument("--draft", type=Path, help="Pi draft JSON; omit to print a line-numbered evidence pack")
    args = parser.parse_args()
    try:
        pack = evidence_pack(args.repository, args.allow)
        result = validate_draft(pack, json.loads(args.draft.read_text(encoding="utf-8"))) if args.draft else public_evidence_pack(pack)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"passed": False, "errors": [str(error)]}, indent=2), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if not args.draft or result["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
