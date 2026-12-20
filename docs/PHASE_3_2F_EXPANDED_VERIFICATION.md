# Phase 3.2F — Expanded troubleshooting verification

Historical review: the registry now serves local fallback. Phase 3.3 uses
open-ended Groq text rather than selecting these action IDs.

Offline review of registry `1.1.1-review`. All demonstrations below use synthetic
prompts. Automated demonstrations use an in-memory provider mock, not Groq.
No live requests or shared activation are part of this review.

## Classification corrections

| Report | Previous behavior | Correct behavior |
| --- | --- | --- |
| PostgreSQL connection refused | Broad service match | Connection procedure unless service failure is reported |
| MongoDB connection refused | Broad service/availability match | Separate connection procedure |
| Python venv missing package | Environment rule matched first | Package procedure for the failing import |
| Java compiler works, runtime fails | Compiler keyword dominated | Runtime procedure for the failing clause |
| MySQL authentication succeeds, connection refused | Authentication keyword dominated | Connection procedure; a successful login is not an auth failure |
| CPU usage is low | Resource measurement treated as a fault | No troubleshooting without a reported concern |
| RAM usage is low | Resource measurement treated as a fault | No troubleshooting without a reported concern |

A high reading alone also does not establish a fault. Reports of slowness,
pressure warnings or explicit requests about high usage can qualify. Negated
concerns are not evidence. Conflicting failures across products or distinct
procedures request clarification. Status and historical requests stay separate.

## Demonstration cases

Each example uses Windows. The IDs and steps below are the trusted registry
resolution of the mocked selection. Actual provider selections may differ within
the approved transitions. The source should read **Groq action selection** for
a successful selection; **Local troubleshooting rules** indicates fallback.
Review commands only; do not execute them as part of this demonstration.


### 1. python_venv

Prompt: Python virtual environment activation failed on Windows.
Classification: `python_venv`; OS: Windows.
Action IDs: `CHECK_PYTHON_VENV`, `VERIFY_PYTHON_VENV`, `REVIEW_PYTHON_VENV`, `EXPANDED_ESCALATION`.

1. **Inspect the virtual environment** — Check the project instructions and identify the environment selected in the editor. Note the activation error and compare the intended environment with the terminal. Expected: The intended environment is identified. Condition: If the issue remains unclear, continue to step 3.
2. **Verify the project environment** — After selecting the approved environment, reopen the project and retry the original task. Expected: The project uses the intended interpreter and the task succeeds, or the same error remains.
3. **Review Python checks** — Use this step only when the preceding condition applies. If the approved environment is available in the editor, select it and open a fresh terminal. Retry the project. Ask the assistant if activation still fails. Expected: The original task can be checked again or referred for review. Condition: If the original task still fails, continue to step 4.
4. **Request authorized assistance** — Use this step only when the preceding condition applies. Share the non sensitive error category with the lab assistant for review. Expected: An authorized assistant can review the remaining issue.

### 2. java_jdk

Prompt: The Java compiler is not found on Windows.
Classification: `java_jdk`; OS: Windows.
Action IDs: `CHECK_JAVA_JDK_WINDOWS`, `VERIFY_JAVA_JDK`, `REVIEW_JAVA_JDK`, `EXPANDED_ESCALATION`.

1. **Check Java compiler version** — Open Windows Command Prompt normally, enter the displayed command and press Enter. Expected: Version or package information appears if available. A missing command does not prove the software is absent. Command: `javac -version` (Windows Command Prompt). Condition: If the check fails or reports an unexpected result, continue to step 3.
2. **Verify the project build** — After selecting the approved JDK, reopen the project and retry the original build. Expected: The build completes or reports the remaining compiler error.
3. **Review Java checks** — Use this step only when the preceding condition applies. Compare the compiler with the JDK selected for the project. Select the approved JDK in the editor if available, then retry the build. Ask the assistant if the compiler remains unavailable. Expected: The original task can be checked again or referred for review. Condition: If the original task still fails, continue to step 4.
4. **Request authorized assistance** — Use this step only when the preceding condition applies. Share the non sensitive error category with the lab assistant for review. Expected: An authorized assistant can review the remaining issue.

### 3. mysql_auth

Prompt: MySQL reports access denied on Windows.
Classification: `mysql_auth`; OS: Windows.
Action IDs: `CHECK_MYSQL_AUTH`, `VERIFY_MYSQL_AUTH`, `REVIEW_MYSQL_AUTH`, `EXPANDED_ESCALATION`.

1. **Inspect the access error** — Note the error category and whether the client reaches the server. Compare the selected saved connection with the approved one. Do not share account secrets. Expected: The access error is distinguished from a connection error. Condition: If the issue remains unclear, continue to step 3.
2. **Retry the approved connection** — After selecting the approved saved connection, retry the usual sign in privately. Expected: Login succeeds or the access error remains.
3. **Review MySQL checks** — Use this step only when the preceding condition applies. If the approved saved connection differs, select it and retry once. Ask the authorized database assistant to review account access if it is still denied. Expected: The original task can be checked again or referred for review. Condition: If the original task still fails, continue to step 4.
4. **Request authorized assistance** — Use this step only when the preceding condition applies. Share the non sensitive error category with the lab assistant for review. Expected: An authorized assistant can review the remaining issue.

### 4. jupyter_start

Prompt: Jupyter Notebook is not launching on Windows.
Classification: `jupyter_start`; OS: Windows.
Action IDs: `JUPYTER_ERROR`, `JUPYTER_PY_VERSION`, `JUPYTER_REVIEW`.

1. **Inspect the launch error** — Open the usual lab Jupyter launcher and note any error message without sharing private data. Expected: The launcher opens or an error is available for review. Condition: If the launcher fails, continue to step 2.
2. **Check Python availability** — Use this step only when the preceding condition applies. In the approved notebook environment's Command Prompt, enter the version command and press Enter. A version alone does not establish that Jupyter is available. Expected: A Python version appears if the command is available. Command: `python --version` (Windows Command Prompt). Condition: If the notebook still does not launch, continue to step 3.
3. **Request notebook review** — Use this step only when the preceding condition applies. Ask an authorized lab assistant to review the notebook environment and the reported error. Expected: The assistant can determine the appropriate next action. Condition: Leave configuration changes to the authorized assistant.

### 5. vscode_launch

Prompt: VS Code is not opening on Windows.
Classification: `vscode_launch`; OS: Windows.
Action IDs: `CHECK_VSCODE_LAUNCH`, `VERIFY_VSCODE_LAUNCH`, `REVIEW_VSCODE_LAUNCH`, `EXPANDED_ESCALATION`.

1. **Inspect the editor launch** — Open VS Code from the application menu and note the first error or the point where the editor stops. Expected: The editor and project launch stages are distinguished. Condition: If the issue remains unclear, continue to step 3.
2. **Verify the editor launch** — Open VS Code from the approved launcher without a project, then retry the original launch. Expected: The editor opens or the launch error is visible again.
3. **Review VS Code checks** — Use this step only when the preceding condition applies. Try opening the editor without the project. If that works, reopen the approved project and compare the result. Ask the assistant to review project settings if it fails again. Expected: The original task can be checked again or referred for review. Condition: If the original task still fails, continue to step 4.
4. **Request authorized assistance** — Use this step only when the preceding condition applies. Share the non sensitive error category with the lab assistant for review. Expected: An authorized assistant can review the remaining issue.

### 6. dns_resolution

Prompt: DNS resolution failed on Windows.
Classification: `dns_resolution`; OS: Windows.
Action IDs: `CHECK_DNS_RESOLUTION`, `VERIFY_DNS_RESOLUTION`, `REVIEW_DNS_RESOLUTION`, `EXPANDED_ESCALATION`.

1. **Inspect name resolution** — Compare the resource name with the approved lab address. Check the network indicator and whether another approved resource opens. Expected: The requested name and current network settings are identified. Condition: If the issue remains unclear, continue to step 3.
2. **Verify name resolution** — Retry the original approved site or service after checking the network configuration. Expected: The name resolves or the same resolution error remains.
3. **Review DNS checks** — Use this step only when the preceding condition applies. If the name differs, retry the approved address. If it still fails, ask the network assistant to review name resolution. A failed lookup alone does not establish a network outage. Expected: The original task can be checked again or referred for review. Condition: If the original task still fails, continue to step 4.
4. **Request authorized assistance** — Use this step only when the preceding condition applies. Share the non sensitive error category with the lab assistant for review. Expected: An authorized assistant can review the remaining issue.

### 7. usb_device

Prompt: The USB device is not detected on Windows.
Classification: `usb_device`; OS: Windows.
Action IDs: `CHECK_USB_DEVICE`, `VERIFY_USB_DEVICE`, `REVIEW_USB_DEVICE`, `EXPANDED_ESCALATION`.

1. **Inspect the USB connection** — Check the external connection and whether the device appears in system settings. Do not disconnect active storage. Expected: The device recognition state is visible. Condition: If the issue remains unclear, continue to step 3.
2. **Verify device detection** — After reconnecting the device safely, check whether it appears in the usual device list. Expected: The device appears or remains undetected.
3. **Review USB checks** — Use this step only when the preceding condition applies. If safe to disconnect, use the system's safe removal procedure before trying an approved port. Ask the assistant if the device remains unrecognized. Expected: The original task can be checked again or referred for review. Condition: If the original task still fails, continue to step 4.
4. **Request authorized assistance** — Use this step only when the preceding condition applies. Share the non sensitive error category with the lab assistant for review. Expected: An authorized assistant can review the remaining issue.

### 8. autocad_launch

Prompt: AutoCAD is not opening on Windows.
Classification: `autocad_launch`; OS: Windows.
Action IDs: `CHECK_AUTOCAD_LAUNCH`, `VERIFY_AUTOCAD_LAUNCH`, `REVIEW_AUTOCAD_LAUNCH`, `EXPANDED_ESCALATION`.

1. **Inspect the AutoCAD launch** — Open the approved AutoCAD launcher and note whether the issue occurs before opening a drawing. Avoid sharing drawing files. Expected: The launch stage and error are identified. Condition: If the issue remains unclear, continue to step 3.
2. **Verify the AutoCAD launch** — Retry the approved launcher without opening a drawing. Expected: AutoCAD opens or the same launch error appears.
3. **Review AutoCAD checks** — Use this step only when the preceding condition applies. Try the approved launcher without opening a drawing. If it opens, compare with the original launch. Ask the assistant to review the supported configuration if it still fails. Expected: The original task can be checked again or referred for review. Condition: If the original task still fails, continue to step 4.
4. **Request authorized assistance** — Use this step only when the preceding condition applies. Share the non sensitive error category with the lab assistant for review. Expected: An authorized assistant can review the remaining issue.

## Negative checks

- “What is the current status of PC-23?” — status only; no provider call.
- “What does a Python import error mean?” — informational; no provider call.
- “Quantum blender is broken.” — unsupported; no provider call.
- “Python and MySQL are not working.” — ambiguous; ask which issue to investigate.
- “CPU usage is low.” and “RAM usage is high.” — measurements alone do not
  establish a problem.
- Unauthenticated requests and instruction-override attempts must not reach
  the provider.

MySQL service, client launch, connection and authentication failures have
separate matching tests. A shared product name alone is insufficient.

## Developer demonstration

Only after personally confirming provider eligibility, terms and free-plan
access, run from the project root. This starts the isolated demo, not the shared
application. It prompts for a temporary password. The API key stays in the
private backend environment.

```sh
(
  export GROQ_DEVELOPER_DEMO_ENABLED=true
  export GROQ_DEVELOPER_ELIGIBILITY_CONFIRMED=true
  export GROQ_FREE_TIER_CONFIRMED=true
  .venv/bin/python scripts/start_developer_demo.py
)
```

Open http://127.0.0.1:5174/developer-demo.html and sign in as `developer`.
Use the prompts above in Interpret Text. Stop with Ctrl+C. No live calls were
made for this review; starting this demo with a real key can make live requests.
Leave shared activation and institutional approval flags unchanged.

## Review requirements and limits

The catalog is a technical review draft, not human sign-off. Review platform
availability, diagnostic outcomes, transition conditions and escalation for
each procedure before shared use. In particular, service management, account
access, package environments, hardware handling and AutoCAD configuration depend
on local policy. Python version output alone does not prove Jupyter works.
Unknown operating systems and ambiguous reports must not select an assumed
platform. No command is executed by the assistant. No external model may alter
the trusted registry. No institutional approval is implied.

## Offline checks

```sh
.venv/bin/python -m pytest backend/tests/test_expanded_troubleshooting_review.py
```

The review tests use isolated databases and mock HTTP responses. Structural
validation and safe commands do not prove that a procedure fixes a problem.
