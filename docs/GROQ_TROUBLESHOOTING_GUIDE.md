# Groq troubleshooting guide

## Phase 3.3: general-purpose assistant

The optional Groq adapter sends the reviewed, privacy-filtered question
to the OpenAI-compatible chat completions endpoint using
`openai/gpt-oss-120b`. It requests ordinary text, with no tools, response
schema, scenario identifier or action registry. The system instruction lives in
`backend/app/services/groq_open_troubleshooting.py`. Responses are display-only
Markdown rendered as React text, lists, tables and code blocks. Code can be
copied for human review; nothing is executed.

Any ordinary question can reach Groq after authorization, consent and privacy
checks. No topic, symptom, software, scenario or local intent match is required.
The model chooses the answer format. Explicit requests for computer status,
similar faults or history are retrieved separately from authorized local records;
these records are never sent to Groq. Local rules remain available on failure.

## Security and configuration

### Standard local development

The normal application can use Groq alongside the existing monitoring pilot.
This is a separate local authorization, not institutional approval. Use it only
for your own authorized development with non-sensitive questions, after confirming
provider eligibility, terms and free-plan access. Hosted environments, trusted
proxies and production settings cannot use this gate. It does not change the
monitoring database, agent credentials or LAN configuration.

Privately edit the project-root `.env` (keep it owner-readable only, for example
with `chmod 600 .env`). Add or update these values without replacing other settings:

```dotenv
GROQ_API_KEY=your_private_key
GROQ_MODEL=openai/gpt-oss-120b
GROQ_LOCAL_DEVELOPMENT_ENABLED=true
GROQ_LOCAL_DEVELOPMENT_AUTHORIZED=true
GROQ_DEVELOPER_ELIGIBILITY_CONFIRMED=true
GROQ_FREE_TIER_CONFIRMED=true
GROQ_TROUBLESHOOTING_ENABLED=false
GROQ_INSTITUTIONAL_APPROVAL_CONFIRMED=false
AI_TROUBLESHOOTING_ENABLED=false
AI_PROVIDER=disabled
```

Set the confirmation flags only if true. Local authorization means you have
permission for this local development use and the devices involved; it is not
approval to send institutional data. Do not put keys in frontend variables or
share the `.env` file. Shell environment variables override `.env` values.
To turn Groq off, set `GROQ_LOCAL_DEVELOPMENT_ENABLED=false` and restart the
backend through the normal launcher.

Run `./start-labnexus.sh` from the project root. Sign in with your existing
staff account at http://127.0.0.1:5173, open Voice Assistant, review your question
and grant consent for the login session. Only the filtered question is sent;
database results are retrieved separately. Keep names, credentials and private
records out of the question: filtering cannot guarantee anonymity. Existing
monitoring sessions, agent credentials and secure LAN setup remain separate.
See [the monitoring guide](MONITORING_AGENT_GUIDE.md) for connecting laptops.

The Voice Assistant checks the backend's voice API version before accepting
requests. If it reports an older backend, stop and start LabNexus with the
standard scripts, then refresh the browser. The launcher reuses an existing
backend, so running `start-labnexus.sh` alone does not reload its configuration.
If Groq is not ready after restarting, check the local settings above; the
assistant displays local rules until the authorization gate is satisfied.

Shared use remains disabled by default. A future shared activation requires
staff authorization, lab scope, provider eligibility, free-tier confirmation,
institutional approval and a backend key. Hosted deployments cannot enable this
path. Set no approval flags unless the corresponding requirements are met.
The user must explicitly consent to sending questions for the current login
session. Consent can be withdrawn at any time and expires with the session.
Do not include
personal, institutional or credential data. The backend rejects obvious secrets
and instruction overrides and redacts common identifiers. Free-text filtering
cannot guarantee anonymity: review the text before consenting. No database
records or conversation history are added to the provider request.

Configuration: `GROQ_API_KEY` (private backend only),
`GROQ_MODEL=openai/gpt-oss-120b`, `GROQ_TROUBLESHOOTING_ENABLED`,
`GROQ_FREE_TIER_CONFIRMED`, `GROQ_STAFF_ELIGIBILITY_CONFIRMED`,
`GROQ_INSTITUTIONAL_APPROVAL_CONFIRMED`. Keep shared activation false.
`GROQ_MAX_OUTPUT_TOKENS` defaults to 8192 (256–32768);
`GROQ_TIMEOUT_SECONDS` defaults to 20; `GROQ_REQUESTS_PER_MINUTE` defaults to 6.
Limits are per process. Provider errors, timeouts, incomplete responses and
obvious destructive instructions fall back to local rules. No automatic Gemini
retry occurs. Provider billing and quota are controlled by the provider account.

## Isolated developer demonstration

### Full LabNexus application

From the project root, after privately configuring `GROQ_API_KEY`,
`GROQ_FREE_TIER_CONFIRMED=true` and
`GROQ_DEVELOPER_ELIGIBILITY_CONFIRMED=true` only when those confirmations
are accurate, run:

```sh
.venv/bin/python scripts/start_developer_demo.py --full-app
```

This explicit option enables the developer gate only in the child process.
Shared Groq and Gemini activation must remain disabled. The launcher asks for
a temporary password, then opens the standard app at
http://127.0.0.1:5174/. Sign in as `admin`, `faculty`, or
`lab-assistant` with that password. Sign out to use anonymous student
complaints. The roles retain their normal permissions.

The backend listens on loopback port 18000 and uses a fresh private temporary
SQLite database seeded with fictional records. Changes last only for that run.
The monitoring page displays stored sample health and diagnostics; physical
agent, operator and LAN endpoints are unavailable. No existing database or
credentials are copied. Review each question for sensitive information, grant
Groq consent once per login, and withdraw it using the checkbox. Ctrl+C stops
the processes started by this launcher and removes its temporary data.

The existing developer-only page remains available by running the launcher
without `--full-app`. Neither command enables institutional Groq activation.

After confirming age and region eligibility, accepting provider terms and
confirming free-plan access, run from the project root:

```sh
(
  export GROQ_DEVELOPER_DEMO_ENABLED=true
  export GROQ_DEVELOPER_ELIGIBILITY_CONFIRMED=true
  export GROQ_FREE_TIER_CONFIRMED=true
  .venv/bin/python scripts/start_developer_demo.py
)
```

Open http://127.0.0.1:5174/developer-demo.html and sign in as `developer`
using the temporary password requested by the launcher. The isolated app uses a
private temporary fictional database and loopback-only access. Enter a synthetic
question, review it, check the consent box once per login and choose Interpret Text. Look for
Groq generated guidance; local rules indicate fallback. Ctrl+C stops the demo.
The command can make a live request after consent; do not launch it without
provider authorization. No shared activation or institutional approval is needed
for this isolated demonstration.

## Request example

The request includes `model`, `stream: false`, `max_completion_tokens`, and
two messages: the fixed general assistant instruction and the filtered
synthetic question, such as “Android Studio emulator crashes when starting a
virtual device.” No registry IDs, database records, tools or JSON schema are sent.
The answer is unverified advice; model output may be incorrect. The renderer
supports a safe Markdown subset and treats HTML and links as plain text.

## Phase 3.2E coverage

Registry version: **1.1.1-review**. The catalog contains 221 action entries,
including platform variants, shared escalation actions and one prohibited
sentinel. It covers 64 directly classified symptom scenarios and three platform
alternatives. These are technical review drafts, not permission to alter systems.
The original Windows Python PATH, MySQL service and Jupyter launch procedures
remain available. Local fallback resolves the expanded catalog with AI off.

| Area | Symptom procedures |
| --- | --- |
| Python | Multiple versions, virtual environment, imports, interpreter selection, missing interpreter, command/PATH, startup |
| Java / C / C++ | Build errors, compiler availability, Java launch; GCC toolchain |
| JavaScript | Browser or project script errors, Node runtime and npm package errors |
| Databases | MySQL service, client, connection, access; PostgreSQL service and connection; MongoDB service and connection; SQLite access/locking; generic database connection |
| Tools | VS Code launch, Git operation, package manager, environment configuration |
| Data science | Jupyter launch, Conda environment, pip, NumPy, Pandas and scikit-learn imports |
| Operating systems | Startup, system service availability, file access, storage, CPU and memory |
| Networking | Wi-Fi, Ethernet, IP configuration, DNS and general resource connectivity |
| Hardware | Keyboard, mouse, display, USB, audio and storage visibility checks |
| Academic software | AutoCAD launch only |

These local procedures are symptom-level checks, not comprehensive repairs.
Unknown or conflicting products and missing evidence can require clarification
in local fallback. The optional Groq path does not require a catalog match.
An unavailable executable does not prove software is uninstalled.
Platform variants use only fixed read-only commands already accepted by the
existing safety validator; unknown or conflicting OS information selects no
platform command. The reported OS is not a verified diagnostic. The open-ended
AI path sends the reviewed, filtered question with consent and does not send
catalog actions or retrieved records.

### Procedure and command matrix

Commands are fixed checks, not proof of installation or service health. A dash means no command.

| Scenario ID | Windows | macOS | Linux |
| --- | --- | --- | --- |
| python_multiple | — | — | — |
| python_packages | — | — | — |
| python_venv | — | — | — |
| python_interpreter | — | — | — |
| python_install | — | — | — |
| python_missing | `python --version` | `python3 --version` | `python3 --version` |
| python_path | `python --version` | `python --version` | `python --version` |
| python_start | — | — | — |
| mysql_install | — | — | — |
| mysql_auth | — | — | — |
| mysql_service | `Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue` | `Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue` | `Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue` |
| mysql_connection | — | — | — |
| mysql_client | — | `mysql --version` | `mysql --version` |
| java_install | — | — | — |
| java_build | — | — | — |
| java_jdk | `javac -version` | `javac -version` | `javac -version` |
| java_launch | — | — | — |
| cpp_build | — | — | — |
| cpp_compiler | — | — | — |
| c_build | — | — | — |
| c_compiler | — | — | — |
| javascript_error | — | — | — |
| node_install | — | — | — |
| node_runtime | — | — | — |
| npm_packages | — | — | — |
| postgres_service | — | — | — |
| postgres_connection | — | — | — |
| mongodb_service | — | — | — |
| mongodb_connection | — | — | — |
| database_connection | — | — | — |
| sqlite_query | — | — | — |
| jupyter_install | — | — | — |
| jupyter_start | `python --version` | — | — |
| numpy_import | — | `python3 -m pip show numpy` | `python3 -m pip show numpy` |
| pandas_import | — | `python3 -m pip show pandas` | `python3 -m pip show pandas` |
| conda_env | — | — | — |
| pip_packages | — | — | — |
| vscode_install | — | — | — |
| vscode_launch | — | — | — |
| git_operation | — | — | — |
| package_manager | — | — | — |
| gcc_compiler | — | — | — |
| dns_resolution | — | — | — |
| wifi_connection | — | — | — |
| ethernet_connection | — | — | — |
| ip_configuration | — | — | — |
| network_connection | — | — | — |
| keyboard_input | — | — | — |
| mouse_input | — | — | — |
| display_output | — | — | — |
| usb_device | — | — | — |
| audio_device | — | — | — |
| storage_device | — | — | — |
| storage_space | — | — | — |
| permission_access | — | — | — |
| environment_config | — | — | — |
| application_install | — | — | — |
| application_launch | — | — | — |
| os_startup | — | — | — |
| cpu_usage | — | — | — |
| ram_usage | — | — | — |
| service_availability | — | — | — |
| scikit_import | — | — | — |
| autocad_launch | — | — | — |
| python_command_access | `python --version` | `python3 --version` | `python3 --version` |
| mysql_service_check | — | — | — |
| jupyter_environment | — | — | — |

### Review and expansion

The catalog is maintained in code. Every new entry needs lab staff and security
review before shared activation, including platform behavior, expected results,
permissions, conditional transitions and escalation. Review the locally authored
text in the scenario file and generated action metadata in the registry. The
review suffix records that human sign-off is still pending. No model-generated
entry is approved automatically. The current implementation does not perform
system changes or execute commands. Future work includes platform-specific
service managers, approved build tools and additional academic applications,
only after separate technical and security review.

Reference material used for the procedure design:

- [Python Windows](https://docs.python.org/3/using/windows.html), [venv](https://docs.python.org/3/library/venv.html), [pip](https://pip.pypa.io/en/stable/user_guide/)
- [Java compiler](https://docs.oracle.com/en/java/javase/21/docs/specs/man/javac.html), [Java launcher](https://docs.oracle.com/en/java/javase/21/docs/specs/man/java.html), [GCC](https://gcc.gnu.org/onlinedocs/gcc/Invoking-GCC.html), [Node CLI](https://nodejs.org/api/cli.html)
- [MySQL Windows service](https://dev.mysql.com/doc/refman/8.4/en/windows-start-service.html), [PostgreSQL psql](https://www.postgresql.org/docs/current/app-psql.html), [MongoDB server](https://www.mongodb.com/docs/manual/reference/program/mongod/), [SQLite locking](https://www.sqlite.org/lockingv3.html)
- [VS Code environments](https://code.visualstudio.com/docs/python/environments), [Git](https://git-scm.com/docs/git), [Conda environments](https://docs.conda.io/projects/conda/en/latest/user-guide/tasks/manage-environments.html), [Jupyter](https://docs.jupyter.org/en/latest/running.html)
- [NumPy imports](https://numpy.org/doc/stable/user/troubleshooting-importerror.html), [Pandas](https://pandas.pydata.org/docs/getting_started/install.html), [scikit-learn](https://scikit-learn.org/stable/install.html)
- [Windows network settings](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/ipconfig), [Windows input devices](https://support.microsoft.com/en-us/windows/hardware/input-devices/mouse-and-keyboard-problems-in-windows), [Activity Monitor](https://support.apple.com/guide/activity-monitor/welcome/mac), [systemctl](https://www.freedesktop.org/software/systemd/man/latest/systemctl.html), [AutoCAD help](https://help.autodesk.com/view/ACD/2026/ENU/)

The references describe platform behavior; they do not constitute a complete
hardware or security review. No claim of universal troubleshooting is made.

## Local registry verification

From the project root:

```sh
.venv/bin/python -m pytest backend/tests/test_troubleshooting_expansion.py backend/tests/test_groq_troubleshooting.py backend/tests/test_developer_demo.py
```
 The tests use
in-memory HTTP transports and isolated databases. They cover classification,
platform selection, scoped payloads, safe resolution, authorization and fallback.
Use the normal full regression commands in the README for the other suites.
No live provider requests are needed. Browser automation requires an available
local browser and permission to control it; a build alone is not browser testing.
