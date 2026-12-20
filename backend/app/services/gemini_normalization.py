"""Conservative normalization for provider JSON; validation remains authoritative."""
import json
import re


_FENCE = re.compile(r"\A```(?:json)?[ \t]*\r?\n(.*?)\r?\n```[ \t]*\Z", re.I | re.S)
_STEP_ALIASES = {
    "heading": "title",
    "instructions": "instruction",
    "expected_outcome": "expected_result",
    "requires_administrator": "requires_admin",
}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ValueError("Non-JSON number")


def normalize_response_json(raw: str) -> dict:
    """Unwrap a whole JSON fence and rename only explicit, unambiguous aliases.

    No coercion, inferred fields, command rewriting or removal of unknown fields.
    The caller must still validate the result against the strict response schema
    and safety rules.
    """
    if not isinstance(raw, str) or len(raw) > 24000:
        raise ValueError("Invalid response size or type")
    raw = raw.strip()
    match = _FENCE.fullmatch(raw)
    if match:
        raw = match.group(1)
    data = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    if not isinstance(data, dict):
        raise ValueError("Response must be a JSON object")
    if isinstance(data.get("steps"), list):
        for step in data["steps"]:
            if not isinstance(step, dict):
                continue
            for alias, canonical in _STEP_ALIASES.items():
                if alias in step:
                    if canonical in step:
                        raise ValueError("Conflicting step fields")
                    step[canonical] = step.pop(alias)
            for key, value in step.items():
                if isinstance(value, str):
                    step[key] = value.strip()
    if isinstance(data.get("clarification"), str):
        data["clarification"] = data["clarification"].strip()
    return data
