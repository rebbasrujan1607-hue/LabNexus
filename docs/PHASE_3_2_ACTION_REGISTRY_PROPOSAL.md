# Phase 3.2: Developer action registry verification

## Status and boundary

The developer prototype selects IDs from a versioned, server-owned draft registry.
It is not imported by shared application routes. Shared Gemini and Groq activation
remain disabled. No generated command is executed. The registry is a technical
draft requiring staff review and ownership before production use.

## Design

The caller supplies the scenario and platform. These synthetic labels are not
verified computer telemetry. Never promote a model's OS guess to verified data.
Unknown platforms receive clarification or platform-neutral checks; unsupported
scenarios receive fixed escalation guidance.

The strict provider response contains only an actions array. Each item has an
action_id and a nullable on_failure ID, both restricted to the scoped catalog.
There is no model-controlled command, prose, permission or escalation flag.
The local resolver checks scope, required diagnostic action, order, uniqueness,
mandatory failure edges and conditional reachability. Registry validation checks
command/environment pairing, the existing full-match command allowlist, risk
classification and dependency cycles. The resolved response passes the existing
Pydantic and command safety validators without changes to those validators.

For example:

```json
{"actions":[{"action_id":"MYSQL_SERVICE_STATUS","on_failure":"MYSQL_SERVICE_REVIEW"},{"action_id":"MYSQL_SERVICE_REVIEW","on_failure":null}]}
```

The model cannot omit the required review branch. The review is conditional on
a stopped or unlisted service; it provides no service start command. An
administrator risk label means an authorized assistant must decide on any
privileged remediation, not that the viewer is granted elevation. Resolved
steps have no elevated command.

## Technical review of draft entries

| Entries | Review |
| --- | --- |
| REOPEN_TERMINAL, PY_VERSION, PY_ENV_REVIEW | A new Command Prompt can pick up an updated environment; a version result checks the command, not whether Python is absent. Refer PATH changes to staff. |
| MYSQL_SERVICE_STATUS, MYSQL_SERVICE_REVIEW | PowerShell lists matching service states without starting them. No match does not prove MySQL is uninstalled. Service changes require an authorized review. |
| JUPYTER_ERROR, JUPYTER_PY_VERSION, JUPYTER_REVIEW | Windows launcher error and default Python version checks are diagnostic only. The default Python may differ from Jupyter's environment. Refer changes to staff. |
| JUPYTER_NEUTRAL_ERROR, JUPYTER_NEUTRAL_REVIEW | Inspect the usual launcher and request platform identification when the OS is unknown. No shell command is assumed. |
| ASK_OS, GENERAL_ESCALATION | Fixed clarification or assistance when a platform or scenario is not supported. |
| DISABLE_SECURITY | Prohibited; never offered to the model. |

No dynamic command parameters or privileged execution are supported. Review
registry changes and increment the version before any future release. Schema
compliance does not prove the selected action is useful for an unfamiliar issue.

## Developer verification

Run offline checks:

```bash
.venv/bin/python scripts/verify_groq_registry_developer.py
.venv/bin/python -m pytest scripts/tests/test_action_registry_poc.py scripts/tests/test_groq_registry_developer.py -q
```

With the private root .env configured for the authorized free-plan developer
and the reviewed model, run the interactive developer utility only when
authorized:

```bash
.venv/bin/python scripts/verify_groq_registry_developer.py --live
```

It asks for confirmation, sends at most three fixed synthetic requests, uses
strict JSON schema output, has a 30 second timeout and makes no automatic
retries. Provider failures stop the run. Responses are saved in private temporary
directories outside the repository for replay; do not publish those files.
The utility never substitutes a local fallback for a failed provider result.

## Live verification results

The developer verification returned HTTP 200 for all three requests to
openai/gpt-oss-120b. All selections passed local validation and resolved to
numbered trusted instructions. No generated command was executed.

| Scenario | Selected IDs | Latency | Prompt / completion / total tokens |
| --- | --- | --- | --- |
| Python | PY_VERSION, PY_ENV_REVIEW | 2.070 s | 608 / 597 / 1205 |
| MySQL | MYSQL_SERVICE_STATUS, MYSQL_SERVICE_REVIEW | 1.757 s | 545 / 282 / 827 |
| Jupyter | JUPYTER_NEUTRAL_ERROR, JUPYTER_NEUTRAL_REVIEW | 0.925 s | 579 / 349 / 928 |

Jupyter had no specified OS, so no platform specific command was selected.
These results verify selection and resolution for three curated synthetic
scenarios, not general diagnosis accuracy or a production integration. The
caller supplied the scenario and, where stated, the platform; the model did not
discover them independently. Future integration needs review of authorization,
privacy, catalog governance, availability, cost limits and broader evaluation.
