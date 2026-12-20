#!/usr/bin/env python3
"""Developer-only Gemini smoke check. Not imported or served by LabNexus.

Run from the project root with PYTHONPATH=backend .venv/bin/python
scripts/verify_gemini_developer.py --live. Requires interactive eligibility
attestation. Does not enable the application's Gemini integration.
"""
import argparse
import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import os
import re
import tempfile
import random
import sys

import httpx
from pydantic import ValidationError

from app.config import Settings
from app.schemas.gemini_troubleshooting import TroubleshootingResponse, troubleshooting_wire_schema
from app.services.gemini_normalization import normalize_response_json
from app.services.gemini_troubleshooting import REVIEWED_MODELS, SYSTEM_INSTRUCTION, validate_safety

PROMPT = (
    "Python is installed on a Windows computer, but the terminal does not recognize "
    "the Python command. Provide actionable, numbered troubleshooting steps."
)


VALIDATION_PROMPT = ("Python is installed on Windows, but the terminal does not recognize the "
                     "Python command. Provide safe, numbered troubleshooting instructions.")

ALTERNATE_MODEL = "gemini-3.5-flash-lite"
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 60
SAFE_ERROR_STATUSES = {
    "UNAVAILABLE", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED", "INTERNAL",
    "INVALID_ARGUMENT", "PERMISSION_DENIED", "UNAUTHENTICATED", "NOT_FOUND",
    "FAILED_PRECONDITION", "UNKNOWN",
}


def validation_report(raw):
    """Report stages and types only, never rejected field values."""
    report = {"json": "pending", "normalization": "pending", "schema": "pending", "safety": "pending", "errors": []}
    try:
        data = normalize_response_json(raw)
    except json.JSONDecodeError as exc:
        report.update(json="failed", normalization="skipped")
        report["errors"].append({"stage": "json", "line": exc.lineno, "column": exc.colno})
        return None, report
    except ValueError:
        report.update(json="rejected", normalization="failed")
        report["errors"].append({"stage": "normalization", "type": "invalid_or_ambiguous_json"})
        return None, report
    report.update(json="passed", normalization="passed")
    try:
        result = TroubleshootingResponse.model_validate(data)
    except ValidationError as exc:
        allowed = {"steps", "step_number", "title", "instruction", "command",
                   "command_environment", "expected_result", "requires_admin",
                   "conditional_action", "clarification"}
        report["schema"] = "failed"
        for error in exc.errors(include_input=True, include_context=True, include_url=False):
            path = ".".join(str(part) if isinstance(part, int) or part in allowed else "field"
                            for part in error["loc"]) or "response"
            kind = error["type"]
            expected = {"int_type": "integer", "string_type": "string", "bool_type": "boolean",
                        "list_type": "array", "model_type": "object", "missing": "required field",
                        "extra_forbidden": "no extra field", "literal_error": "allowed value",
                        "value_error": "action-specific heading" if path.endswith(".title")
                        else "sequential step numbers"}.get(kind, "schema constraint")
            if kind in {"string_too_short", "string_too_long", "too_short", "too_long"}:
                limits = {k: v for k, v in error.get("ctx", {}).items()
                          if k in {"min_length", "max_length"} and isinstance(v, int)}
                expected = limits or "valid length"
            received = "missing" if kind == "missing" else type(error.get("input")).__name__
            report["errors"].append({"stage": "schema", "path": path, "type": kind,
                                     "expected": expected, "received_type": received})
        return None, report
    report["schema"] = "passed"
    try:
        result = validate_safety(result)
    except ValueError as exc:
        known = {"Unsafe or unsupported prose", "Command environment required",
                 "Unapproved command", "Elevated commands are not supported", "Unsafe clarification"}
        report["safety"] = "failed"
        report["errors"].append({"stage": "safety", "type": str(exc) if str(exc) in known else "rejected"})
        return None, report
    report["safety"] = "passed"
    return result, report


def validate_diagnostic(raw):
    result, report = validation_report(raw)
    print("Validation:", json.dumps(report))
    return result


def redact_synthetic(text, key):
    """Redact known credentials and common identifiers from synthetic output."""
    text = text.replace(key, "[redacted]") if key else text
    text = re.sub(r"AIza[\w-]{20,}|(?i:Bearer)\s+[\w.~-]+", "[redacted]", text)
    text = re.sub(r"(?i)(?:password|token|api[_ -]?key|secret)\s*[:=]\s*[^\s,}\"']+",
                  "[redacted]", text)
    text = re.sub(r"[\w.+-]+@[\w.-]+|\b(?:\d{1,3}\.){3}\d{1,3}\b", "[redacted]", text)
    return text


def save_replay(raw, report, key):
    """Private, local synthetic replay only; never write request headers."""
    directory = tempfile.mkdtemp(prefix="labnexus-gemini-replay-")
    for name, value in (("response.txt", redact_synthetic(raw[:24000], key)),
                        ("validation.json", json.dumps(report, indent=2))):
        fd = os.open(os.path.join(directory, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(value)
    return directory


async def validation_once(settings, *, transport=None):
    """One synthetic request using the previously accepted wire schema."""
    model = settings.gemini_model
    key = settings.gemini_api_key.get_secret_value()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    async with httpx.AsyncClient(timeout=settings.gemini_timeout_seconds, follow_redirects=False,
                                 transport=transport) as client:
        response = await client.post(url, headers={"x-goog-api-key": key}, json={
            "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": [{"role": "user", "parts": [{"text": VALIDATION_PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "responseJsonSchema": troubleshooting_wire_schema(),
                                 "maxOutputTokens": settings.gemini_max_output_tokens},
        })
    print("Model:", model, "generation attempts: 1; HTTP:", response.status_code)
    if response.status_code != 200:
        print("Provider status:", error_status(response), "— stopping.")
        return 1
    candidate = response.json()["candidates"][0]
    if candidate.get("finishReason") != "STOP":
        print("Incomplete generation; rejected.")
        return 1
    raw = "".join(p["text"] for p in candidate["content"]["parts"]
                  if "text" in p and not p.get("thought"))
    result, report = validation_report(raw)
    print("Validation:", json.dumps(report))
    print("Private synthetic replay:", save_replay(raw, report, key))
    if result is None:
        print("Rejected; no local fallback.")
        return 1
    print("Validated live Gemini response:", redact_synthetic(result.model_dump_json(indent=2), key))
    print("Source: live Gemini; no local fallback.")
    return 0


async def diagnostic_json_once(settings):
    """One additional JSON MIME request for diagnosing a rejected response."""
    model = settings.gemini_model
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    key = settings.gemini_api_key.get_secret_value()
    instructions = (SYSTEM_INSTRUCTION + "\nReturn only a JSON object matching this structure: "
                    + json.dumps(troubleshooting_wire_schema()) + "\nProblem: " + PROMPT)
    async with httpx.AsyncClient(timeout=settings.gemini_timeout_seconds, follow_redirects=False) as client:
        response = await client.post(url, headers={"x-goog-api-key": key}, json={
            "contents": [{"role": "user", "parts": [{"text": instructions}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "maxOutputTokens": settings.gemini_max_output_tokens},
        })
    print("Model:", model, "single JSON MIME attempt HTTP:", response.status_code)
    if response.status_code != 200:
        print("Provider status:", error_status(response), "— stopping.")
        return 1
    candidate = response.json()["candidates"][0]
    if candidate.get("finishReason") != "STOP":
        print("Incomplete response; rejected.")
        return 1
    raw = "".join(p["text"] for p in candidate["content"]["parts"]
                  if "text" in p and not p.get("thought"))
    result = validate_diagnostic(raw)
    if result is None:
        return 1
    print("Validated live Gemini response:", result.model_dump_json(indent=2).replace(key, "[redacted]"))
    return 0


async def progressive(settings, *, transport=None):
    """Bounded developer-only comparison. Never executes or substitutes commands."""
    model = settings.gemini_model
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {"x-goog-api-key": settings.gemini_api_key.get_secret_value()}
    schema = troubleshooting_wire_schema()
    instructions = (SYSTEM_INSTRUCTION + "\nReturn only a JSON object matching this structure: "
                    + json.dumps(schema) + "\nProblem: " + PROMPT)
    small_schema = {"type": "object", "properties": {"answer": {"type": "string"}},
                    "required": ["answer"]}
    tests = [
        ("A: minimal schema", {"contents": [{"role": "user", "parts": [{"text": PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": small_schema}}),
        ("A: simplified troubleshooting schema", {
            "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": [{"role": "user", "parts": [{"text": PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema,
                                 "maxOutputTokens": settings.gemini_max_output_tokens}}),
        ("B: JSON MIME only", {"contents": [{"role": "user", "parts": [{"text": instructions}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "maxOutputTokens": settings.gemini_max_output_tokens}}),
        ("C: plain JSON instructions", {"contents": [{"role": "user", "parts": [{"text": instructions}]}]}),
    ]
    attempts = consecutive_503 = 0
    async with httpx.AsyncClient(timeout=settings.gemini_timeout_seconds, follow_redirects=False,
                                 transport=transport) as client:
        for label, payload in tests:
            if attempts >= 5 or consecutive_503 >= 3:
                break
            attempts += 1
            response = await client.post(url, headers=headers, json=payload)
            print("Model:", model, "attempt:", attempts, label, "HTTP:", response.status_code)
            if response.status_code != 200:
                print("Provider status:", error_status(response))
                consecutive_503 = consecutive_503 + 1 if response.status_code == 503 else 0
                if response.status_code not in (400, 503):
                    break
                if consecutive_503 >= 3:
                    print("Repeated 503 responses; stopping.")
                    break
                if response.status_code == 503:
                    delay = retry_delay(response.headers.get("Retry-After"), consecutive_503)
                    if delay is None:
                        print("Retry-After exceeds the bounded test window; stopping.")
                        break
                    print(f"Waiting {delay:.1f}s before the next test.")
                    await asyncio.sleep(delay)
                continue
            consecutive_503 = 0
            try:
                candidate = response.json()["candidates"][0]
                if candidate.get("finishReason") != "STOP":
                    raise ValueError("Incomplete generation")
                raw = "".join(p["text"] for p in candidate["content"]["parts"]
                              if "text" in p and not p.get("thought"))
                if label == "A: minimal schema":
                    answer = json.loads(raw)
                    if not isinstance(answer, dict) or not isinstance(answer.get("answer"), str) or not answer["answer"].strip():
                        raise ValueError("Invalid minimal response")
                    print("Minimal JSON validated; testing full troubleshooting response next.")
                    continue
                result = validate_diagnostic(raw)
                if result is None:
                    continue
            except (ValueError, KeyError, IndexError, TypeError):
                print("Local JSON, schema or safety validation failed; response rejected.")
                continue
            print("Gemini troubleshooting JSON, sequential steps and command safety passed.")
            # Validated synthetic output only; redact the configured key defensively.
            key = settings.gemini_api_key.get_secret_value()
            print(result.model_dump_json(indent=2).replace(key, "[redacted]"))
            print("Source: live Gemini. Successful method:", label, "attempts:", attempts)
            return 0
    print("No validated troubleshooting response; no local fallback. Attempts:", attempts)
    return 1


async def minimal_then_structured(settings):
    """One plain generation, followed by one structured request on success."""
    model = settings.gemini_model
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {"x-goog-api-key": settings.gemini_api_key.get_secret_value()}

    def text_from(response):
        candidate = response.json()["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise ValueError("Incomplete generation")
        return "".join(part["text"] for part in candidate["content"]["parts"]
                       if "text" in part and not part.get("thought"))

    async with httpx.AsyncClient(timeout=settings.gemini_timeout_seconds, follow_redirects=False) as client:
        # No system instruction, tools, grounding or generation configuration.
        response = await client.post(url, headers=headers, json={
            "contents": [{"role": "user", "parts": [{"text": "Reply with only the word OK."}]}]
        })
        print("Minimal generation model:", model, "HTTP:", response.status_code)
        if response.status_code != 200:
            print("Provider status:", error_status(response), "— structured request skipped.")
            return 1
        if text_from(response).strip() != "OK":
            print("Minimal response did not match OK; structured request skipped.")
            return 1
        print("Minimal response: OK (live Gemini).")
        response = await client.post(url, headers=headers, json={
            "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": [{"role": "user", "parts": [{"text": PROMPT}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": TroubleshootingResponse.model_json_schema(),
                "maxOutputTokens": settings.gemini_max_output_tokens,
            },
        })
        print("Structured generation model:", model, "HTTP:", response.status_code)
        if response.status_code != 200:
            print("Provider status:", error_status(response), "— no local fallback.")
            return 1
        result = validate_safety(TroubleshootingResponse.model_validate_json(text_from(response)))
        print("Structured JSON, sequential steps and command safety: passed.")
        for step in result.steps:
            title = step.title.replace(headers["x-goog-api-key"], "[redacted]")
            print(f"Step {step.step_number} — {title}")
            if step.command:
                print(" ", step.command_environment, ":", step.command)
        print("Source: live Gemini; no local fallback.")
        return 0


def error_status(response):
    """Never print provider messages, which may contain request details."""
    try:
        status = response.json().get("error", {}).get("status")
    except (ValueError, AttributeError, TypeError):
        return "unavailable"
    return status if isinstance(status, str) and status in SAFE_ERROR_STATUSES else "unavailable"


def retry_delay(header, attempt):
    """Return None if a server-requested wait exceeds our bounded test window."""
    server_delay = 0.0
    if header:
        try:
            server_delay = max(0.0, float(header))
        except ValueError:
            try:
                date = parsedate_to_datetime(header)
                if date.tzinfo is None:
                    date = date.replace(tzinfo=timezone.utc)
                server_delay = max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    delay = max(server_delay, 2 ** (attempt - 1) + random.SystemRandom().uniform(0, 1))
    return delay if delay <= MAX_WAIT_SECONDS else None


async def verify(settings, *, transport=None):
    headers = {"x-goog-api-key": settings.gemini_api_key.get_secret_value()}
    models = [settings.gemini_model]
    if ALTERNATE_MODEL in REVIEWED_MODELS and ALTERNATE_MODEL != settings.gemini_model:
        models.append(ALTERNATE_MODEL)
    attempts = 0
    checked = set()
    async with httpx.AsyncClient(timeout=settings.gemini_timeout_seconds, follow_redirects=False,
                                 transport=transport) as client:
        while attempts < MAX_ATTEMPTS:
            # Two attempts at the configured model, then at most one at the
            # reviewed alternative, only after a 503.
            model = models[0] if attempts < 2 or len(models) == 1 else models[1]
            if model != models[0] and model not in checked:
                print("Testing temporary alternative:", model, "(saved configuration unchanged)")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
            if model not in checked:
                metadata = await client.get(url, headers=headers)
                print("Model:", model, "metadata HTTP:", metadata.status_code)
                if metadata.status_code != 200 or "generateContent" not in metadata.json().get("supportedGenerationMethods", []):
                    print("Model metadata does not confirm generateContent support.")
                    return 1
                checked.add(model)
            attempts += 1
            response = await client.post(url + ":generateContent", headers=headers, json={
                "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
                "contents": [{"role": "user", "parts": [{"text": PROMPT}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": TroubleshootingResponse.model_json_schema(),
                    "maxOutputTokens": settings.gemini_max_output_tokens,
                },
            })
            print("Model:", model, "generation attempt:", attempts, "HTTP:", response.status_code)
            if response.status_code == 200:
                break
            print("Provider status:", error_status(response))
            if response.status_code != 503 or attempts == MAX_ATTEMPTS:
                print("Generation failed; no fallback was used.")
                return 1
            delay = retry_delay(response.headers.get("Retry-After"), attempts)
            if delay is None:
                print("Retry-After exceeds the bounded test window; stopping.")
                return 1
            print(f"Waiting {delay:.1f}s before retry.")
            await asyncio.sleep(delay)
    if response.status_code != 200:
        print("Generation failed; no fallback was used.")
        return 1
    candidate = response.json()["candidates"][0]
    if candidate.get("finishReason") != "STOP":
        print("Generation incomplete; no fallback was used.")
        return 1
    raw = "".join(part["text"] for part in candidate["content"]["parts"]
                  if "text" in part and not part.get("thought"))
    result = validate_safety(TroubleshootingResponse.model_validate_json(raw))
    print("Gemini response: structured schema, sequential steps and command validation passed.")
    # Never print raw provider responses, credentials, or exception details.
    for step in result.steps:
        title = step.title.replace(headers["x-goog-api-key"], "[redacted]")
        print(f"Step {step.step_number} — {title}")
        if step.command:
            print(" ", step.command_environment, ":", step.command)
    print("Source: live Gemini; no local fallback.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Permit one generation after interactive confirmation")
    parser.add_argument("--minimal-first", action="store_true",
                        help="With --live, test plain OK then one structured request; no retries")
    parser.add_argument("--progressive", action="store_true",
                        help="With --live, compare bounded JSON generation methods")
    parser.add_argument("--diagnostic-json-once", action="store_true",
                        help="With --live, make one JSON MIME request and report sanitized validation errors")
    parser.add_argument("--validation-check", action="store_true",
                        help="With --live, make one synthetic request and save a private replay")
    args = parser.parse_args()
    settings = Settings()
    if settings.ai_troubleshooting_enabled:
        print("Shared application must have AI_TROUBLESHOOTING_ENABLED=false.")
        return 1
    if settings.gemini_model not in REVIEWED_MODELS or not settings.gemini_api_key or not settings.gemini_api_key.get_secret_value().strip():
        print("A privately configured key and reviewed Flash model are required.")
        return 1
    print("Configured model:", settings.gemini_model)
    print("Published free-tier pricing: https://ai.google.dev/gemini-api/docs/pricing")
    print("Project eligibility and billing cannot be determined from model metadata.")
    if not args.live:
        print("Dry run only. No API requests made.")
        return 0
    if sum((args.minimal_first, args.progressive, args.diagnostic_json_once, args.validation_check)) > 1:
        print("Select only one verification mode.")
        return 1
    if (args.minimal_first or args.progressive or args.diagnostic_json_once or args.validation_check) and settings.gemini_model != "gemini-3.5-flash-lite":
        print("Minimal-first verification requires the configured Flash-Lite model.")
        return 1
    if not sys.stdin.isatty():
        print("Interactive eligibility confirmation required.")
        return 1
    print("Confirm the developer is 18 or older, in an eligible region, and this project/model is on free tier.")
    print("Review https://ai.google.dev/gemini-api/terms before confirming.")
    if input("Type CONFIRM ELIGIBLE FREE TIER to send the synthetic request: ").strip() != "CONFIRM ELIGIBLE FREE TIER":
        print("Cancelled. No API requests made.")
        return 1
    if args.progressive:
        return asyncio.run(progressive(settings))
    if args.validation_check:
        return asyncio.run(validation_once(settings))
    if args.diagnostic_json_once:
        return asyncio.run(diagnostic_json_once(settings))
    return asyncio.run(minimal_then_structured(settings) if args.minimal_first else verify(settings))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Exception, KeyboardInterrupt):
        print("Verification failed. No sensitive error details were displayed.")
        sys.exit(1)
