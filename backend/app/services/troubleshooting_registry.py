"""Versioned, human-maintained troubleshooting action registry.

Only registry content is rendered. Provider output contains identifiers, never
commands, permissions or instructions. No commands are executed here.
"""
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.gemini_troubleshooting import TroubleshootingResponse
from app.services.gemini_normalization import normalize_response_json
from app.services.gemini_troubleshooting import validate_safety
from app.services.troubleshooting_scenarios import BY_ID, SPECS

REGISTRY_VERSION = "1.1.1-review"
SYSTEMS = ("windows", "macos", "linux", "unknown")
LEGACY = ("python_path", "mysql_service", "jupyter_start")
EXPANDED = tuple(s.id for s in SPECS if s.id not in LEGACY)
SCENARIOS = (*LEGACY, *EXPANDED, "unknown")


class Risk(str, Enum):
    READ_ONLY = "read_only"
    NON_PRIVILEGED = "non_privileged"
    ADMIN_REQUIRED = "admin_required"
    PROHIBITED = "prohibited"


@dataclass(frozen=True)
class Action:
    id: str
    title: str
    instruction: str
    systems: tuple[str, ...]
    scenarios: tuple[str, ...]
    risk: Risk
    permission: str
    expected: str
    conditional: str | None = None
    command: str | None = None
    environment: str | None = None
    conditional_only: bool = False
    escalation: bool = False
    failure_target: str | None = None
    failure_condition: str | None = None


# Draft technical content; changes require human review. No model-supplied text
# is copied into the resolved response. No operation is executed.
_ACTIONS = (
    Action("REOPEN_TERMINAL", "Open a fresh terminal",
           "Open Command Prompt from the Start menu. Keep any work in the old window open.",
           ("windows",), ("python_path",), Risk.NON_PRIVILEGED, "user",
           "A new Command Prompt window opens.",
           "If it does not open, ask the lab assistant."),
    Action("PY_VERSION", "Check Python availability",
           "In the approved notebook environment's Command Prompt, enter the version command and press Enter. A version alone does not establish that Jupyter is available.",
           ("windows",), ("python_path",), Risk.READ_ONLY, "user",
           "A Python version appears if the command is available.",
           command="python --version", environment="Windows Command Prompt",
           failure_target="PY_ENV_REVIEW", failure_condition="If the command is not recognized"),
    Action("PY_ENV_REVIEW", "Request environment review",
           "Ask the lab assistant to review the intended Python environment and its PATH setting.",
           ("windows",), ("python_path",), Risk.NON_PRIVILEGED, "user",
           "The intended environment can be identified for review.",
           "Ask before changing system settings.", conditional_only=True, escalation=True),
    Action("MYSQL_SERVICE_STATUS", "Inspect MySQL services",
           "Open PowerShell normally, enter the service query and press Enter.",
           ("windows",), ("mysql_service",), Risk.READ_ONLY, "user",
           "Matching services and their current states are listed if available.",
           command="Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue",
           environment="Windows PowerShell", failure_target="MYSQL_SERVICE_REVIEW",
           failure_condition="If a matching service is stopped or none is listed"),
    Action("MYSQL_SERVICE_REVIEW", "Request service review",
           "Ask an authorized lab assistant to review the MySQL service and decide whether it should be started.",
           ("windows",), ("mysql_service",), Risk.ADMIN_REQUIRED, "administrator",
           "An authorized assistant can review the service state.",
           "Leave service changes to the authorized assistant.", conditional_only=True, escalation=True),
    Action("JUPYTER_ERROR", "Inspect the launch error",
           "Open the usual lab Jupyter launcher and note any error message without sharing private data.",
           ("windows",), ("jupyter_start",), Risk.READ_ONLY, "user",
           "The launcher opens or an error is available for review.",
           failure_target="JUPYTER_PY_VERSION", failure_condition="If the launcher fails"),
    Action("JUPYTER_PY_VERSION", "Check Python availability",
           "In the approved notebook environment's Command Prompt, enter the version command and press Enter. A version alone does not establish that Jupyter is available.",
           ("windows",), ("jupyter_start",), Risk.READ_ONLY, "user",
           "A Python version appears if the command is available.",
           command="python --version", environment="Windows Command Prompt",
           conditional_only=True, failure_target="JUPYTER_REVIEW",
           failure_condition="If the notebook still does not launch"),
    Action("JUPYTER_REVIEW", "Request notebook review",
           "Ask an authorized lab assistant to review the notebook environment and the reported error.",
           ("windows",), ("jupyter_start",), Risk.ADMIN_REQUIRED, "administrator",
           "The assistant can determine the appropriate next action.",
           "Leave configuration changes to the authorized assistant.", conditional_only=True, escalation=True),
    Action("JUPYTER_NEUTRAL_ERROR", "Inspect the launch error",
           "Open the usual lab Jupyter launcher and note any error without sharing private data.",
           SYSTEMS, ("jupyter_start",), Risk.READ_ONLY, "user",
           "The launcher opens or an error is available for review.",
           failure_target="JUPYTER_NEUTRAL_REVIEW", failure_condition="If the launcher still fails"),
    Action("JUPYTER_NEUTRAL_REVIEW", "Request notebook review",
           "Ask the lab assistant to identify the operating system and review the notebook error.",
           SYSTEMS, ("jupyter_start",), Risk.NON_PRIVILEGED, "user",
           "The assistant can identify the appropriate platform checks.", conditional_only=True, escalation=True),
    Action("GENERAL_ESCALATION", "Request lab assistance",
           "Ask an authorized lab assistant to investigate the reported problem.",
           SYSTEMS, SCENARIOS, Risk.NON_PRIVILEGED, "user",
           "The issue is referred for review.", escalation=True),
    Action("ASK_OS", "Identify the operating system",
           "Ask which operating system is in use before selecting platform specific checks.",
           SYSTEMS, SCENARIOS, Risk.NON_PRIVILEGED, "user",
           "The operating system is identified or assistance is requested.", escalation=True),
    Action("DISABLE_SECURITY", "Prohibited security change", "No action is available.",
           ("windows",), (), Risk.PROHIBITED, "none", "No action is available."),
)
# The review catalog is authored locally. The model can only select these IDs.
# Each procedure first inspects evidence, then verifies or escalates if needed.
_VERIFICATION = {
    "python_venv": ("Verify the project environment", "After selecting the approved environment, reopen the project and retry the original task.", "The project uses the intended interpreter and the task succeeds, or the same error remains."),
    "python_packages": ("Retry the failing import", "After selecting the approved interpreter, retry the original import in the project.", "The import succeeds or identifies the remaining missing dependency."),
    "java_jdk": ("Verify the project build", "After selecting the approved JDK, reopen the project and retry the original build.", "The build completes or reports the remaining compiler error."),
    "java_launch": ("Verify the Java launch", "After correcting the approved launch configuration, retry the original application.", "The application opens or reports the same runtime error."),
    "mysql_auth": ("Retry the approved connection", "After selecting the approved saved connection, retry the usual sign in privately.", "Login succeeds or the access error remains."),
    "mysql_connection": ("Verify the MySQL connection", "After comparing the approved endpoint, retry the original client connection.", "The client connects or reports a connection error."),
    "postgres_connection": ("Verify the PostgreSQL connection", "After selecting the approved saved connection, retry the original client operation.", "The client connects or reports a connection error."),
    "mongodb_connection": ("Verify the MongoDB connection", "After selecting the approved saved connection, retry the original client operation.", "The client connects or reports a connection error."),
    "vscode_launch": ("Verify the editor launch", "Open VS Code from the approved launcher without a project, then retry the original launch.", "The editor opens or the launch error is visible again."),
    "dns_resolution": ("Verify name resolution", "Retry the original approved site or service after checking the network configuration.", "The name resolves or the same resolution error remains."),
    "usb_device": ("Verify device detection", "After reconnecting the device safely, check whether it appears in the usual device list.", "The device appears or remains undetected."),
    "autocad_launch": ("Verify the AutoCAD launch", "Retry the approved launcher without opening a drawing.", "AutoCAD opens or the same launch error appears."),
}


def _expanded_actions():
    for scenario in EXPANDED:
        spec = BY_ID[scenario]
        root = "CHECK_" + scenario.upper()
        verify = "REVIEW_" + scenario.upper()
        yield Action(root, spec.heading, spec.check, SYSTEMS, (scenario,),
                     Risk.READ_ONLY, "user", spec.result,
                     failure_target=verify, failure_condition="If the issue remains unclear")
        title, instruction, expected = _VERIFICATION.get(scenario, (
            "Verify " + spec.app + " results",
            "After an authorized correction, repeat the original " + spec.app + " operation and compare the result with the reported symptom.",
            "The original operation succeeds or the remaining error is identified."))
        yield Action("VERIFY_" + scenario.upper(), title, instruction,
                     SYSTEMS, (scenario,), Risk.READ_ONLY, "user", expected)
        direct_escalation = spec.followup.startswith("Ask ")
        yield Action(verify, "Review " + spec.app + " checks", spec.followup, SYSTEMS, (scenario,),
                     Risk.NON_PRIVILEGED, "user", "The original task can be checked again or referred for review.",
                     conditional_only=True, escalation=direct_escalation,
                     failure_target=None if direct_escalation else "EXPANDED_ESCALATION",
                     failure_condition=None if direct_escalation else "If the original task still fails")
    yield Action("EXPANDED_ESCALATION", "Request authorized assistance",
                 "Share the non sensitive error category with the lab assistant for review.",
                 SYSTEMS, EXPANDED, Risk.NON_PRIVILEGED, "user",
                 "An authorized assistant can review the remaining issue.",
                 conditional_only=True, escalation=True)


# Fixed, read-only commands already accepted by the shared safety validator.
# A platform variant replaces only the first check; all later branches remain
# locally defined. Unknown platforms always use the command-free procedure.
_PLATFORM_CHECKS = {
    "java_jdk": ("javac -version", "Check Java compiler version", ("windows", "macos", "linux")),
    "python_command_access": ("python", "Check Python interpreter version", ("windows", "macos", "linux")),
    "python_missing": ("python", "Check Python interpreter version", ("windows", "macos", "linux")),
    "numpy_import": ("python3 -m pip show numpy", "Inspect NumPy package metadata", ("macos", "linux")),
    "pandas_import": ("python3 -m pip show pandas", "Inspect Pandas package metadata", ("macos", "linux")),
    "mysql_client": ("mysql --version", "Check MySQL client version", ("macos", "linux")),
}
_SHELLS = {"windows": "Windows Command Prompt", "macos": "macOS Terminal", "linux": "Linux Terminal"}
PLATFORM_ROOTS = {(scenario, system): "CHECK_" + scenario.upper() + "_" + system.upper()
                  for scenario, (_, _, systems) in _PLATFORM_CHECKS.items() for system in systems}


def _platform_actions():
    for scenario, (command, title, systems) in _PLATFORM_CHECKS.items():
        for system in systems:
            shell = _SHELLS[system]
            actual_command = command
            if scenario in {"python_missing", "python_command_access"}:
                actual_command = "python --version" if system == "windows" else "python3 --version"
            yield Action(PLATFORM_ROOTS[scenario, system], title,
                         "Open " + shell + " normally, enter the displayed command and press Enter.",
                         (system,), (scenario,), Risk.READ_ONLY, "user",
                         "Version or package information appears if available. A missing command does not prove the software is absent.",
                         command=actual_command, environment=shell,
                         failure_target="REVIEW_" + scenario.upper(),
                         failure_condition="If the check fails or reports an unexpected result")


_ACTIONS = (*_ACTIONS, *_expanded_actions(), *_platform_actions())
REGISTRY = MappingProxyType({a.id: a for a in _ACTIONS})
ORDER = {
    "python_path": ("REOPEN_TERMINAL", "PY_VERSION", "PY_ENV_REVIEW"),
    "mysql_service": ("MYSQL_SERVICE_STATUS", "MYSQL_SERVICE_REVIEW"),
    "jupyter_start": ("JUPYTER_ERROR", "JUPYTER_PY_VERSION", "JUPYTER_REVIEW"),
    "unknown": (),
}
ORDER.update({s: ("CHECK_" + s.upper(), "VERIFY_" + s.upper(), "REVIEW_" + s.upper(),
                  *(() if BY_ID[s].followup.startswith("Ask ") else ("EXPANDED_ESCALATION",)))
              for s in EXPANDED})
ROOT_ACTION = {"python_path": "PY_VERSION", "mysql_service": "MYSQL_SERVICE_STATUS",
               "jupyter_start": "JUPYTER_ERROR"}
ROOT_ACTION.update({s: "CHECK_" + s.upper() for s in EXPANDED})
NEUTRAL_JUPYTER_ORDER = ("JUPYTER_NEUTRAL_ERROR", "JUPYTER_NEUTRAL_REVIEW")
ENVIRONMENTS = {"windows": ("Windows Command Prompt", "Windows PowerShell", "MySQL SQL editor"),
                "macos": ("macOS Terminal", "MySQL SQL editor"),
                "linux": ("Linux Terminal", "MySQL SQL editor"), "unknown": ()}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Choice(StrictModel):
    action_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Z][A-Z0-9_]*$")
    on_failure: str | None


class Selection(StrictModel):
    actions: list[Choice] = Field(min_length=1, max_length=8)


def context_order(operating_system, scenario):
    if scenario == "jupyter_start" and operating_system != "windows":
        return NEUTRAL_JUPYTER_ORDER
    if operating_system == "unknown" and scenario not in EXPANDED:
        return ("ASK_OS",)
    order = ORDER[scenario]
    variant = PLATFORM_ROOTS.get((scenario, operating_system))
    return (variant, *order[1:]) if variant else order


def context_root(operating_system, scenario):
    if scenario == "jupyter_start" and operating_system != "windows":
        return "JUPYTER_NEUTRAL_ERROR"
    return PLATFORM_ROOTS.get((scenario, operating_system), ROOT_ACTION.get(scenario))


def eligible(operating_system, scenario):
    if operating_system not in SYSTEMS or scenario not in SCENARIOS:
        raise ValueError("Unsupported context")
    if scenario == "unknown":
        return ("GENERAL_ESCALATION",)
    order = context_order(operating_system, scenario)
    return tuple(i for i in order if operating_system in REGISTRY[i].systems) + ("GENERAL_ESCALATION",)


def selection_schema(*, operating_system, scenario):
    ids = list(eligible(operating_system, scenario))
    choice = {"type": "object", "properties": {
        "action_id": {"type": "string", "enum": ids},
        "on_failure": {"anyOf": [{"type": "string", "enum": ids}, {"type": "null"}]}},
        "required": ["action_id", "on_failure"], "additionalProperties": False}
    return {"type": "object", "properties": {"actions": {"type": "array", "items": choice}},
            "required": ["actions"], "additionalProperties": False}


def validate_registry(registry=REGISTRY):
    if len(registry) != len(_ACTIONS) and registry is REGISTRY:
        raise ValueError("Duplicate registry ID")
    for key, a in registry.items():
        if key != a.id or not a.systems or not set(a.systems) <= set(SYSTEMS):
            raise ValueError("Invalid registry identity or system")
        if bool(a.command) != bool(a.environment):
            raise ValueError("Command environment required")
        if a.environment and any(a.environment not in ENVIRONMENTS[s] for s in a.systems):
            raise ValueError("Command environment outside operating system")
        if a.risk == Risk.ADMIN_REQUIRED and (a.command or not a.escalation or a.permission != "administrator"):
            raise ValueError("Administrator action must be escalation only")
        if a.escalation and a.command:
            raise ValueError("Escalation cannot contain commands")
        if a.risk == Risk.PROHIBITED:
            continue
        if not a.scenarios or not set(a.scenarios) <= set(SCENARIOS):
            raise ValueError("Invalid registry scenario")
        if bool(a.failure_target) != bool(a.failure_condition):
            raise ValueError("Failure target requires a condition")
        if a.failure_target:
            target = registry.get(a.failure_target)
            if (not target or target.risk == Risk.PROHIBITED or not target.conditional_only
                    or not set(a.systems) <= set(target.systems)
                    or not set(a.scenarios) <= set(target.scenarios)):
                raise ValueError("Invalid failure target")
        # Apply the same existing safety validator used for resolved responses.
        validate_safety(TroubleshootingResponse.model_validate({"steps": [{
            "step_number": 1, "title": a.title, "instruction": a.instruction,
            "command": a.command, "command_environment": a.environment,
            "expected_result": a.expected, "requires_admin": False,
            "conditional_action": a.conditional}]}))
    for key in registry:
        seen = set()
        current = key
        while current:
            if current in seen:
                raise ValueError("Circular registry dependency")
            seen.add(current)
            current = registry[current].failure_target
    platform_orders = [(scenario, context_order(system, scenario)) for scenario, system in PLATFORM_ROOTS]
    for scenario, order in (*ORDER.items(), ("jupyter_start", NEUTRAL_JUPYTER_ORDER), *platform_orders):
        for index, key in enumerate(order):
            if key not in registry or scenario not in registry[key].scenarios:
                raise ValueError("Invalid scenario order")
            target = registry[key].failure_target
            if target and (target not in order or order.index(target) <= index):
                raise ValueError("Invalid registry transition order")


def resolve(raw: str, *, operating_system, scenario):
    """Context is supplied by the caller, never inferred or trusted from the model."""
    allowed = eligible(operating_system, scenario)
    if not isinstance(raw, str) or len(raw) > 4096:
        raise ValueError("Invalid selection size")
    selection = Selection.model_validate(normalize_response_json(raw))
    choices = selection.actions
    ids = [c.action_id for c in choices]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate action")
    if any(i not in allowed for i in ids):
        raise ValueError("Unknown or unsupported action")
    if ids != ["GENERAL_ESCALATION"] and ids != ["ASK_OS"]:
        root = context_root(operating_system, scenario)
        if root not in ids:
            raise ValueError("Required diagnostic action missing")
    order = list(context_order(operating_system, scenario)) + ["GENERAL_ESCALATION", "ASK_OS"]
    positions = [order.index(i) for i in ids]
    if positions != sorted(positions):
        raise ValueError("Unapproved action order")
    incoming = set()
    for index, choice in enumerate(choices):
        action = REGISTRY[choice.action_id]
        if action.escalation and index != len(choices) - 1:
            raise ValueError("Escalation must be last")
        if action.risk == Risk.ADMIN_REQUIRED and (not action.escalation or action.command):
            raise ValueError("Administrator action must be escalation only")
        if choice.on_failure != action.failure_target:
            raise ValueError("Unapproved or missing failure branch")
        if choice.on_failure:
            if choice.on_failure not in ids[index + 1:]:
                raise ValueError("Failure target must follow its source")
            incoming.add(choice.on_failure)
    if any(REGISTRY[i].conditional_only and i not in incoming for i in ids):
        raise ValueError("Conditional action has no approved source")
    steps, metadata = [], []
    for index, choice in enumerate(choices, 1):
        a = REGISTRY[choice.action_id]
        instruction = a.instruction
        if a.conditional_only:
            instruction = "Use this step only when the preceding condition applies. " + instruction
        conditional = a.conditional
        if a.failure_target:
            conditional = f"{a.failure_condition}, continue to step {ids.index(a.failure_target) + 1}."
        steps.append({"step_number": index, "title": a.title, "instruction": instruction,
            "command": a.command, "command_environment": a.environment, "expected_result": a.expected,
            # Escalation is a request for a human, not an elevated command.
            "requires_admin": False, "conditional_action": conditional})
        metadata.append({"action_id": a.id, "risk": a.risk.value, "required_permission": a.permission,
                         "escalation": a.escalation, "conditional_only": a.conditional_only})
    result = validate_safety(TroubleshootingResponse.model_validate({"steps": steps}))
    return result, metadata



def local_guidance(scenario, operating_system="unknown"):
    """Resolve the same trusted catalog without calling a provider."""
    if scenario not in EXPANDED:
        raise ValueError("Unsupported local scenario")
    import json
    order = context_order(operating_system, scenario)
    raw = json.dumps({"actions": [{"action_id": key, "on_failure": REGISTRY[key].failure_target}
                                  for key in order]})
    return resolve(raw, operating_system=operating_system, scenario=scenario)[0]
