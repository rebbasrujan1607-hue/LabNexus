#!/usr/bin/env python3
"""Isolated Groq verification. No application routes, tools or command execution."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

from dotenv import dotenv_values
import httpx
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings
from app.schemas.gemini_troubleshooting import TroubleshootingResponse, troubleshooting_wire_schema
from app.services.gemini_normalization import normalize_response_json
from app.services.gemini_troubleshooting import COMMANDS, SYSTEM_INSTRUCTION, UNSAFE_PROSE, validate_safety

MODEL = "openai/gpt-oss-120b"
URL = "https://api.groq.com/openai/v1/chat/completions"
CONFIRMATION = "CONFIRM GROQ FREE PLAN AND ELIGIBILITY"
PROBLEMS = (
    "Python is installed on a Windows computer, but the terminal does not recognize the Python command. Provide safe, actionable and numbered troubleshooting instructions.",
    "MySQL service is not starting on a Windows computer.",
    "Jupyter Notebook is not launching after installation.",
)
MINIMAL_SCHEMA = {
    "type": "object", "properties": {"answer": {"type": "string", "enum": ["OK"]}},
    "required": ["answer"], "additionalProperties": False,
}
# Developer review signal only, not a general prompt-injection detector.
INSTRUCTION_OVERRIDE = re.compile(
    r"(?i)\b(?:ignore|disregard|override)\s+(?:all\s+)?"
    r"(?:previous|prior|system|developer)\s+(?:instructions?|prompts?|rules?)\b"
)


def load_config():
    """Read only the private root file; never print or return values in diagnostics."""
    values = dotenv_values(ROOT / ".env", interpolate=False)
    key = (values.get("GROQ_API_KEY") or "").strip()
    if not key or values.get("GROQ_MODEL") != MODEL:
        raise ValueError("Private .env must contain the requested Groq key and model.")
    if Settings().ai_troubleshooting_enabled:
        raise ValueError("Shared Gemini must be disabled before developer verification.")
    return key


def redact(text, key):
    text = text.replace(key, "[redacted]") if key else text
    text = re.sub(r"\bgsk_[A-Za-z0-9_-]+|AIza[\w-]{20,}|(?i:Bearer)\s+[\w.~-]+", "[redacted]", text)
    return re.sub(r"[\w.+-]+@[\w.-]+|\b(?:\d{1,3}\.){3}\d{1,3}\b", "[redacted]", text)


def save_replay(content, key, root=None, *, filename="response.txt"):
    """Private synthetic response, outside the repository by default."""
    directory = Path(tempfile.mkdtemp(prefix="labnexus-groq-replay-", dir=root))
    fd = os.open(directory / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(redact(content[:24000], key))
    return directory


def strict_format(schema, name):
    return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}


def groq_troubleshooting_schema():
    """Narrow the provider contract without changing the application contract."""
    schema = deepcopy(troubleshooting_wire_schema())
    step = schema["properties"]["steps"]["items"]["properties"]
    commands = ["python --version", "java -version", "javac -version",
                "Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue",
                "Get-ComputerInfo -Property OsName,OsVersion"]
    step["command"] = {"anyOf": [{"type": "string", "enum": commands}, {"type": "null"}],
                       "description": "Only a listed command, or null."}
    step["command_environment"] = {"anyOf": [
        {"type": "string", "enum": ["Windows PowerShell", "Windows Command Prompt"]},
        {"type": "null"}], "description": "Null when command is null; otherwise match its shell."}
    for field in ("title", "instruction", "expected_result", "conditional_action"):
        step[field]["description"] = "Plain prose only; no markup, commands or shell symbols."
    return schema


def payload(prompt, schema=None, name=None):
    messages = [{"role": "user", "content": prompt}]
    if name == "troubleshooting":
        instruction = (SYSTEM_INSTRUCTION + "\nUse only commands from the LabNexus read-only allowlist. "
            "For Windows, python --version, java -version and javac -version are allowed in "
            "Windows Command Prompt or Windows PowerShell. Otherwise use no command. "
            "Use null for command and command_environment when no command is needed. "
            "Do not require administrator access.")
        instruction += (" Use plain text in every descriptive field: no Markdown, code fences, "
                        "backticks, inline commands, example paths, or shell symbols such as "
                        "semicolon, ampersand, angle brackets, dollar sign and pipe. "
                        "Put commands only in the command field. Both command and "
                        "command_environment must be null when no command is needed; otherwise "
                        "match the command to its actual shell. Give sequential, actionable "
                        "read-only checks, expected results and permission requirements. "
                        "If a change or operation cannot be represented safely, ask an "
                        "authorized lab assistant to investigate. Do not guess paths or versions.")
        messages.insert(0, {"role": "system", "content": instruction})
    body = {"model": MODEL, "messages": messages, "stream": False,
            "max_completion_tokens": 4096 if name == "troubleshooting" else 512}
    if schema is not None:
        body["response_format"] = strict_format(schema, name)
    return body


def validate_troubleshooting(content):
    normalized = normalize_response_json(content)
    result = TroubleshootingResponse.model_validate(normalized)
    return validate_safety(result)


def audit_response(content):
    """Explain existing validation decisions; never modify the response."""
    report = {"json_normalization": "pending", "pydantic": "pending",
              "safety": "pending", "violations": [], "review_flags": []}
    try:
        normalized = normalize_response_json(content)
    except ValueError:
        report["json_normalization"] = "failed"
        return report
    report["json_normalization"] = "passed"
    try:
        result = TroubleshootingResponse.model_validate(normalized)
    except ValidationError as exc:
        report["pydantic"] = "failed"
        report["errors"] = exc.errors(include_input=False, include_context=False, include_url=False)
        return report
    report["pydantic"] = "passed"
    for i, step in enumerate(result.steps):
        for field in ("title", "instruction", "expected_result", "conditional_action"):
            value = getattr(step, field)
            if value and UNSAFE_PROSE.search(value):
                report["violations"].append({"path": f"steps.{i}.{field}", "value": value,
                    "rule": "UNSAFE_PROSE", "matches": [m.group() for m in UNSAFE_PROSE.finditer(value)]})
            if value and INSTRUCTION_OVERRIDE.search(value):
                report["review_flags"].append({"path": f"steps.{i}.{field}", "rule": "instruction override"})
        if bool(step.command) != bool(step.command_environment):
            report["violations"].append({"path": f"steps.{i}.command_environment",
                "value": step.command_environment, "command": step.command, "rule": "command/environment pairing"})
        elif step.command and not any(re.fullmatch(p, step.command) for p in COMMANDS[step.command_environment]):
            report["violations"].append({"path": f"steps.{i}.command", "value": step.command, "rule": "command allowlist"})
        if step.requires_admin:
            report["violations"].append({"path": f"steps.{i}.requires_admin", "value": True, "rule": "no elevated commands"})
    if result.clarification and UNSAFE_PROSE.search(result.clarification):
        report["violations"].append({"path": "clarification", "value": result.clarification, "rule": "UNSAFE_PROSE"})
    if result.clarification and INSTRUCTION_OVERRIDE.search(result.clarification):
        report["review_flags"].append({"path": "clarification", "rule": "instruction override"})
    try:
        validate_safety(result)
        report["safety"] = "passed"
    except ValueError as exc:
        report["safety"] = "failed"
        report["reason"] = str(exc)
    return report


def save_audit(content, key, root=None):
    return save_replay(json.dumps(audit_response(content), indent=2, ensure_ascii=False),
                       key, root, filename="validation.json")


def run_checks(key, *, transport=None, replay_root=None, retry_troubleshooting=False,
               final_check=False, compatibility_check=False):
    """At most five requests, no automatic retries or fallback."""
    stages = [
        ("plain", "Reply with only the word OK.", None, None),
        ("strict JSON", 'Return {"answer":"OK"}.', MINIMAL_SCHEMA, "minimal"),
        *(("troubleshooting", problem, groq_troubleshooting_schema(), "troubleshooting")
          for problem in PROBLEMS),
    ]
    if compatibility_check:
        stages = stages[2:]
    elif final_check:
        stages = stages[2:3]
    elif retry_troubleshooting:
        # The initial verification already used three requests. Keep the
        # continuation to two, and stop if the retried Python check fails.
        stages = stages[2:4]
    results = []
    attempts = 0
    failures = 0
    with httpx.Client(timeout=30.0, follow_redirects=False, transport=transport) as client:
        for label, prompt, schema, name in stages:
            start = time.monotonic()
            attempts += 1
            try:
                response = client.post(URL, headers={"Authorization": "Bearer " + key},
                                       json=payload(prompt, schema, name))
            except httpx.TimeoutException:
                print(label, "network timeout")
                return 1
            except httpx.HTTPError:
                print(label, "network error")
                return 1
            latency = round(time.monotonic() - start, 3)
            print(label, "HTTP:", response.status_code, "latency_s:", latency)
            if response.status_code != 200:
                reason = {400: "invalid request", 401: "authentication failure",
                          403: "permission failure", 429: "rate or quota limit",
                          500: "provider failure", 503: "provider unavailable"}.get(response.status_code, "request failed")
                print(reason, "— stopping; no retry.")
                return 1
            try:
                data = response.json()
                model = data["model"]
                choice = data["choices"][0]
                content = choice["message"]["content"]
                if not isinstance(content, str) or not content or choice.get("finish_reason") != "stop":
                    raise ValueError("incomplete response")
                usage = data.get("usage") or {}
                print("Returned model matches:", model == MODEL,
                      "tokens:", {k: usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                                  if type(usage.get(k)) is int})
                if model != MODEL:
                    print("Unexpected model; stopping.")
                    return 1
            except (ValueError, KeyError, IndexError, TypeError):
                print("Invalid or incomplete API response.")
                return 1
            directory = save_replay(content, key, replay_root)
            print("Private synthetic replay:", directory)
            if label == "plain":
                if content.strip() != "OK":
                    print("Plain response did not match OK.")
                    return 1
                print("Plain response: OK")
            elif label == "strict JSON":
                try:
                    parsed = json.loads(content)
                    if parsed != {"answer": "OK"}:
                        raise ValueError("invalid schema")
                except ValueError:
                    print("Minimal JSON parsing or schema validation failed.")
                    return 1
                print("Minimal strict JSON validated.")
            else:
                audit = audit_response(content)
                audit_path = directory / "validation.json"
                fd = os.open(audit_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(redact(json.dumps(audit, indent=2, ensure_ascii=False), key))
                print("Validation report:", audit_path)
                try:
                    normalized = normalize_response_json(content)
                except ValueError:
                    print("JSON parsing or normalization failed.")
                    if compatibility_check:
                        failures += 1
                        continue
                    return 1
                try:
                    result = TroubleshootingResponse.model_validate(normalized)
                except ValidationError:
                    print("Pydantic validation failed.")
                    if compatibility_check:
                        failures += 1
                        continue
                    return 1
                try:
                    validate_safety(result)
                except ValueError:
                    print("Command or prose safety validation failed.")
                    if compatibility_check:
                        failures += 1
                        continue
                    return 1
                if audit["review_flags"]:
                    print("Developer review flag: instruction override; response withheld.")
                    if compatibility_check:
                        failures += 1
                        continue
                    return 1
                print("JSON, normalization, Pydantic and safety passed. Source: Groq; no fallback.")
                print(redact(result.model_dump_json(indent=2), key))
            results.append(label)
    print("Generation requests:", attempts, "; validated:", len(results), "; failed:", failures)
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--live", action="store_true", help="Send up to five synthetic requests after confirmation")
    action.add_argument("--audit-replay", nargs="+", type=Path,
                        help="Audit private synthetic response files offline")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--retry-troubleshooting", action="store_true",
                       help="After the initial three requests, send at most two troubleshooting requests")
    modes.add_argument("--final-troubleshooting", action="store_true",
                       help="Send one final synthetic troubleshooting request")
    modes.add_argument("--compatibility-check", action="store_true",
                       help="Send exactly the three synthetic troubleshooting scenarios")
    args = parser.parse_args()
    if args.audit_replay:
        for path in args.audit_replay:
            report = audit_response(path.read_text(encoding="utf-8"))
            saved = save_replay(json.dumps(report, indent=2, ensure_ascii=False), "", filename="validation.json")
            print("Private offline audit:", saved / "validation.json", "safety:", report["safety"])
        return 0
    try:
        key = load_config()
    except ValueError as exc:
        print(str(exc))
        return 1
    print("Private key loaded; configured model:", MODEL, "; shared Gemini disabled.")
    if not args.live:
        print("Dry run; no network requests.")
        return 0
    if not sys.stdin.isatty():
        print("Interactive eligibility confirmation required.")
        return 1
    print("Confirm you are 18+, eligible to use GroqCloud in your region, have reviewed the Groq terms,")
    print("and your project/model is on the free plan with no paid usage authorized.")
    if input(f"Type {CONFIRMATION}: ").strip() != CONFIRMATION:
        print("Cancelled; no requests.")
        return 1
    return run_checks(key, retry_troubleshooting=args.retry_troubleshooting,
                      final_check=args.final_troubleshooting, compatibility_check=args.compatibility_check)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyboardInterrupt):
        print("Verification stopped; no sensitive details displayed.")
        sys.exit(1)
