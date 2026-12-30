"""Conservative transport normalization; never repair JSON or approve execution."""
import json
import re


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_object(raw):
    text = raw.strip()
    mode = "plain_json"
    fence = re.fullmatch(r"```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n```", text)
    if fence:
        text, mode = fence.group(1), "single_json_fence_removed"
    output = json.loads(text, object_pairs_hook=_pairs,
                        parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid constant: {value}")))
    if not isinstance(output, dict):
        raise ValueError("Response must contain exactly one JSON object")
    return output, {"policy_version": "1.0", "mode": mode}


def check_shape(output):
    errors = []
    required = {"claims", "observed_install_or_build_commands", "candidate_bounded_smoke_test", "unresolved_items"}
    if set(output) != required:
        errors.append("Draft must contain exactly the four requested fields")
    for name in ("claims", "observed_install_or_build_commands", "unresolved_items"):
        if not isinstance(output.get(name), list):
            errors.append(f"{name} must be an array")
    candidate = output.get("candidate_bounded_smoke_test")
    if candidate is not None and not isinstance(candidate, dict):
        errors.append("candidate_bounded_smoke_test must be an object or null")
    return errors


def validate_response(pack, raw):
    from runtime_tests.analyzer.validate_pi_draft import validate_draft
    try:
        output, normalization = parse_object(raw)
        errors = check_shape(output)
        source = validate_draft(pack, output) if not errors else {"passed": False, "errors": []}
        errors += source["errors"]
        return {"agent_output": output, "normalization": normalization,
                "validation": {"passed": not errors, "errors": errors, "rule_version": source.get("rule_version")},
                "approved_for_execution": False}
    except (ValueError, TypeError) as error:
        return {"agent_output": None, "normalization": None,
                "validation": {"passed": False, "errors": [str(error)]}, "approved_for_execution": False}
