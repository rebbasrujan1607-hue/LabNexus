"""Read-only troubleshooting using scoped records and conservative local rules.

No record text is interpreted as instructions. Commands are fixed, read-only
examples; they are never executed by the application.
"""
import re
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.models import Computer, Diagnostic, ExaminationProfile, Fault, KnowledgeBaseEntry, Laboratory, Repair, User
from app.models.complaint import Complaint
from app.models.base import utc_now
from app.services.knowledge import eligible_demo_knowledge_query, trusted_knowledge_query
from app.services.solution_retrieval import CHECKS_BY_APPLICATION, canonical_application
from app.services.voice_problem_language import informational_question, problem_text, resource_concern
from app.services.troubleshooting_scenarios import BY_ID, ambiguous_report, classify, detect_application

NAMED_CODE = re.compile(r"\b[A-Za-z][A-Za-z0-9]{1,15}-(?:[A-Za-z0-9]+-)?\d{1,3}\b")
CODE = re.compile(r"\b(?:pc|computer|system|machine)\s*[-#]?\s*(\d{1,3})\b", re.I)
SIGNALS = {
    "authentication": r"authentication|access denied|password rejected|login fail|login rejected|sign.in fail",
    "service": r"service (?:is )?(?:stopped|not running|unavailable|not working|failed)|service failure",
    "connection": r"cannot connect|can't connect|could not connect|connection (?:refused|failed|failure|error)|connectivity|not connecting",
    "command": r"(?:not|isn't|wasn't) recogni[sz]ed|does(?: not|n't) recogni[sz]e|did(?: not|n't) recogni[sz]e|not found|command unavailable|path (?:issue|configuration)|javac unavailable",
    "package": r"module not found|import error|cannot import|missing (?:package|module|dependency)|package missing",
    "install": r"not installed|uninstalled|missing installation",
    "launch": r"(?:not|isn't|wasn't) (?:open(?:ing)?|launch(?:ing)?|start(?:ing)?)|(?:doesn't|does not|won't|cannot|can't|unable to) (?:open|start|launch)|fail(?:s|ed|ing)? to (?:open|start|launch|run)|open avvatledu",
    "crash": r"crash(?:es|ing|ed)?|closes unexpectedly|keeps closing",
    "flicker": r"flicker(?:s|ing)?|flashing",
    "disk": r"low (?:disk|space)|disk (?:space|full)|storage (?:full|warning)|insufficient space",
    "resource": r"high (?:cpu|ram|memory)|(?:cpu|ram|memory) (?:usage|warning|high)",
    "network": r"network (?:problem|down|failure|interrupted)|wi-?fi (?:down|not working)|internet (?:down|not working)",
    "not_working": r"(?:not|isn't|wasn't) (?:working|responding)|does(?: not|n't) work|won't work|(?:doesn't|does not|cannot|can't|unable to) respond|fails? to respond",
    "detection": r"not detected|(?:does not|doesn't) detect|undetected",
    "error": r"\b(?:getting|shows?|showing|receiving|reports?) (?:an? )?error\b",
}
CHECK_SIGNALS = {
    "mysql_service_running": "service", "mysql_connection": "connection",
    "mysql_query_execution": "connection", "mysql_installed": "install",
    "java_compiler_available": "command", "java_installed": "install",
    "python_installed": "install", "jupyter_installed": "install",
    "numpy_installed": "install", "pandas_installed": "install",
    "network_connected": "network", "disk_space": "disk",
    "cpu_usage": "resource", "ram_usage": "resource",
}


def application(text):
    return detect_application(text)


def signals(text):
    text = problem_text(text)
    found = {name for name, pattern in SIGNALS.items() if re.search(pattern, text, re.I)}
    if not resource_concern(text):
        found.discard("resource")
    # A failed import or authentication is more specific than a generic 'not found'.
    if len(found) > 1:
        found.discard("not_working")
        found.discard("error")
    if found & {"package", "authentication"}:
        found.discard("command")
    return found


def matches(query_app, query_signals, text, record_app=None, query_text=None):
    if not query_signals and not (query_text and classify(query_app, query_text)):
        return False
    other_app = application(text) or application(record_app or "")
    if query_app and other_app != query_app:
        return False
    if query_text:
        query_scenario = classify(query_app, query_text)
        other_scenario = classify(other_app, text)
        if query_scenario:
            return query_scenario == other_scenario
    other = signals(text)
    # Require the same specific symptom, not merely the same application.
    return bool(query_signals & other) and not (
        ("authentication" in query_signals and "authentication" not in other)
        or ("install" in query_signals and "install" not in other)
    )


def safe_excerpt(value):
    # Stored reports are untrusted and may predate input validation.
    value = re.sub(r"(?i)\b(password|passwd|pwd|token|secret|api[_ -]?key)\s*[:=]\s*\S+", r"\1=[redacted]", value or "")
    value = re.sub(r"(?i)\bBearer\s+\S+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[redacted]", value)
    return value[:3000]


def identity(c):
    return {"id": c.id, "pc_code": c.pc_code, "lab_name": c.lab.name, "is_demo": c.is_demo}


def _status(db, c, settings, app):
    now = utc_now()
    rows = db.scalars(select(Diagnostic).where(
        Diagnostic.computer_id == c.id, Diagnostic.is_demo.is_(c.is_demo)
    ).order_by(Diagnostic.checked_at.desc(), Diagnostic.id.desc())).all()
    latest = {}
    for row in rows:
        latest.setdefault(row.check_name, row)
    freshness = settings.demo_readiness_stale_seconds if c.is_demo else settings.monitoring_diagnostic_stale_seconds
    def age_state(row):
        age = (now - row.checked_at).total_seconds()
        return "fresh" if 0 <= age <= freshness else "stale"
    if c.is_demo:
        connection = "sample " + c.status
    elif not c.monitoring_enabled or not c.last_seen_at or now - c.last_seen_at > timedelta(seconds=settings.monitoring_heartbeat_timeout_seconds):
        connection = "offline"
    else:
        connection = "online"
    issues = []
    for f in db.scalars(select(Fault).where(Fault.computer_id == c.id, Fault.is_demo.is_(c.is_demo),
                        Fault.status.in_(("open", "in_progress", "escalated"))).order_by(Fault.reported_at.desc())):
        issues.append(dict(computer=identity(c), source="Fault report", record_id=f.id,
                           description=safe_excerpt(f.title), timestamp=f.reported_at.isoformat(), status=f.status))
    for complaint in db.scalars(select(Complaint).where(Complaint.computer_id == c.id,
                            Complaint.lab_id == c.lab_id, Complaint.status == "pending")):
        issues.append(dict(computer=identity(c), source="Unverified student complaint", record_id=complaint.id,
                           description=safe_excerpt(complaint.description), timestamp=complaint.reported_at.isoformat(), status="pending"))
    expected = {"cpu_usage", "ram_usage", "disk_space", "network_connected"}
    expected.update(CHECKS_BY_APPLICATION.get(canonical_application(app) or "", ()))
    return {
        "computer": identity(c), "connection": connection,
        "health": ("offline" if connection == "offline" else "stale" if rows and age_state(rows[0]) == "stale" else c.status if latest else "unchecked"),
        "last_heartbeat": c.last_seen_at.isoformat() if c.last_seen_at else None,
        "latest_observation": rows[0].checked_at.isoformat() if rows else None,
        "missing_checks": sorted(expected - set(latest)), "open_issues": issues[:30],
        "observations": [{"check_name": r.check_name, "result": r.result,
                          "checked_at": r.checked_at.isoformat(), "freshness": age_state(r),
                          "measured_value": r.measured_value} for r in latest.values()],
    }


def steps_for(app, kinds, os):
    windows = bool(os and re.search(r"windows", os, re.I))
    unix = bool(os and re.search(r"mac|darwin|linux|ubuntu|debian", os, re.I))
    shell = "PowerShell" if windows else "Terminal (macOS/Linux)" if unix else None
    def step(title, instructions, expected, otherwise, command=None, environment=None):
        return dict(title=title, instructions=instructions, expected=expected, otherwise=otherwise,
                    command=command, environment=environment, admin_required=False)
    if app == "MySQL":
        result = [step("Open the MySQL client", "Open the client you normally use and note the exact error without sharing passwords.",
                       "Identify whether it fails to open, connect or authenticate.",
                       "Ask the lab assistant to review the error if it is unclear.")]
        if "authentication" in kinds:
            result.append(step("Check account access", "Use only your authorized account. Ask the lab assistant to review access if the client reports an authentication error; do not reset passwords.",
                               "The client connects with the authorized account.",
                               "If access is still denied, stop and ask the assistant to review permissions."))
        elif windows and kinds & {"service", "connection", "launch", "not_working"}:
            result.append(step("Open PowerShell", "On Windows, open Start, type PowerShell and open it normally.",
                               "A PowerShell window opens.", "Ask the lab assistant if PowerShell is unavailable."))
            result.append(step("Inspect MySQL services", "List matching services and note the actual service name and status.",
                               "A service may be Running or Stopped; no result does not prove MySQL is absent.",
                               "If stopped, ask an authorized assistant to review and start the correct service. If running, check client connectivity separately.",
                               "Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue", shell))
        elif unix:
            result.append(step("Check the client availability", "Open Terminal and check whether the MySQL client is on PATH.",
                               "A version is shown if the client is available.",
                               "If not found, ask the assistant to check installation and PATH; the server may still exist.",
                               "mysql --version", shell))
        result.append(step("Verify the connection", "If you have an authorized MySQL account, open your usual client and connect using your saved or normally supplied credentials. Run the query in the SQL editor only after connecting.",
                           "The query returns 1.",
                           "For access denied, check the account with the assistant; for connection errors, ask them to check service and connection settings.",
                           "SELECT 1;", "MySQL SQL editor"))
        return result
    if app in {"Python", "Java", "Jupyter", "NumPy", "Pandas"} and not shell:
        commands = {"Python": ("python --version", "python3 --version"),
                    "Java": ("javac -version", "javac -version"),
                    "Jupyter": ("jupyter --version", "jupyter --version"),
                    "NumPy": ("python -m pip show numpy", "python3 -m pip show numpy"),
                    "Pandas": ("python -m pip show pandas", "python3 -m pip show pandas")}
        win, other = commands[app]
        return [step("Check on Windows", "If using Windows, open PowerShell in the lab environment.",
                     "A version or package description appears.", "If unavailable, ask the assistant to check the selected environment and PATH.", win, "Windows PowerShell"),
                step("Check on macOS or Linux", "If using macOS or Linux, open Terminal in the lab environment.",
                     "A version or package description appears.", "If unavailable, ask the assistant to check the selected environment and PATH.", other, "macOS/Linux Terminal")]
    commands = {"Python": ("python --version" if windows else "python3 --version",),
                "Java": ("javac -version",), "Jupyter": ("jupyter --version",),
                "NumPy": ("python -m pip show numpy" if windows else "python3 -m pip show numpy",),
                "Pandas": ("python -m pip show pandas" if windows else "python3 -m pip show pandas",)}
    if app in commands and shell:
        return [step("Check the environment", "Open the terminal used for your lab work and run this read-only check.",
                     "A version or package information is displayed.",
                     "If the command is unavailable, ask the lab assistant to check the selected environment and PATH; this alone does not prove it is uninstalled.",
                     commands[app][0], shell),
                step("Retry the task", "Return to the original application and repeat the action that failed.",
                     "The task completes without the original error.", "Share the exact error with the lab assistant for further diagnosis.")]
    if app == "Display":
        return [step("Inspect the display", "Check the display cable and power indicator without opening the equipment.",
                     "The connection is secure and the image is stable.", "If the screen continues flickering, stop using it and contact the lab assistant.")]
    if app == "Network":
        return [step("Check the connection", "Inspect the network connection indicator in the operating system and check whether the intended lab resource opens.",
                     "The intended resource is reachable.", "Report the affected resource and error to the lab assistant; a failed connection does not establish a router fault.")]
    if app in {"CPU", "RAM", "Storage"}:
        return [step("Review resource usage", "Open the operating system's resource monitor or storage settings and inspect current usage.",
                     "You can see the current usage and the applications or volumes involved.",
                     "Ask the lab assistant before closing applications or removing files.")]
    return [step("Reproduce and record the issue", "Open the affected application or inspect the device and note the exact error and when it occurs.",
                 "You have a specific symptom to share.", "Contact the lab assistant for further diagnosis; no specific repair is established.")]


def requested_status(text):
    """Detect an explicit enquiry independently of a mentioned computer code."""
    explicit = bool(re.search(
        r"(?:\b(?:what(?:'s| is| are)|tell me|show|check|find out|how much|how is|status of|health of)\b|(?:^|[.!?;]\s*)(?:is|are)\b)"
        r"[^.!?;]{0,100}\b(?:status|health|online|offline|ready|readiness|installed|installation|working|"
        r"usage|memory|cpu|ram|disk|storage|service|compiler|connected|connectivity|execution)\b|"
        r"\b(?:status|health|readiness)\s+(?:of|for)\b|"
        r"\b(?:pc|computer|system|machine)\s*[-#]?\s*\d+\s+(?:status|health|readiness)\b|"
        r"\b(?:pc|computer|system|machine)\s*[-#]?\s*\d+\s+(?:status|health|readiness)\b", text, re.I))
    if not explicit:
        return None, []
    app = application(text)
    checks = []
    if re.search(r"\b(cpu|processor)\b", text, re.I):
        checks.append("cpu_usage")
    if re.search(r"\b(ram|memory)\b", text, re.I):
        checks.append("ram_usage")
    if re.search(r"\b(disk|storage)\b", text, re.I):
        checks.append("disk_space")
    if app in {"Network", "Wi-Fi", "Ethernet"}:
        checks.append("network_connected")
    if app and app not in {"Network", "Wi-Fi", "Ethernet", "CPU", "RAM", "Storage"}:
        available = CHECKS_BY_APPLICATION.get(canonical_application(app) or "", ())
        if re.search(r"\b(installed|installation)\b", text, re.I) or (re.search(r"\bavailable\b", text, re.I) and not re.search(r"\b(compiler|service|connection)\b", text, re.I)):
            checks.extend(x for x in available if x.endswith("_installed"))
        if re.search(r"\bcompiler\b|\bjavac\b", text, re.I):
            checks.extend(x for x in available if "compiler" in x)
        if re.search(r"\bservice\b", text, re.I):
            checks.extend(x for x in available if "service" in x)
        if re.search(r"\b(connection|connectivity|connected)\b", text, re.I):
            checks.extend(x for x in available if "connection" in x)
        if re.search(r"\b(program execution|query execution)\b", text, re.I):
            checks.extend(x for x in available if "execution" in x)
        if re.search(r"\b(?:working|status|health)\b", text, re.I) and not checks:
            checks.extend(available)
    # A request for overall computer health takes precedence over a named component.
    full = bool(re.search(r"\b(?:computer|pc|system|machine)(?:[\s-]*\d+)?\s+(?:status|health|readiness)\b|"
                          r"\b(?:status|health|readiness)\s+(?:of|for)\s+(?:the\s+)?(?:computer|pc|system|machine)\b|"
                          r"\b(?:its|computer's|pc's)\s+(?:current\s+)?(?:status|health)\b|"
                          r"\b(?:overall\s+computer|current\s+computer)\s+(?:status|health)\b", text, re.I))
    if full:
        return "full", []
    if checks:
        return "checks", list(dict.fromkeys(checks))
    if app and re.search(r"\b(installed|installation|compiler|available|working)\b", text, re.I):
        return "checks", []
    if re.search(r"\b(status|health|online|offline|ready|readiness)\b", text, re.I):
        return "full", []
    return None, []


def relevant_findings(status, app, sig):
    if not status:
        return []
    allowed = set(CHECKS_BY_APPLICATION.get(canonical_application(app) or "", ()))
    return [row for row in status["observations"]
            if row["check_name"] in allowed and CHECK_SIGNALS.get(row["check_name"]) in sig
            and row["freshness"] == "fresh" and row["result"] in {"passed", "failed", "warning"}]


def build_guidance(db, request, settings, allow_real=False):
    text = request.text
    if re.search(r"\b(exam|examination|practical)\b", text, re.I) and not CODE.search(text):
        return None
    status_scope, requested_checks = requested_status(text)
    similar = bool(re.search(r"\b(other|another|previous|before|similar|same problem|same issue|occurred|how many|history|historical)\b", text, re.I))
    history_requested = bool(re.search(r"\b(previous|historical|history|before|solution|solutions)\b", text, re.I))
    similar_current = bool(re.search(r"\b(other|similar|same problem|same issue|currently|facing|experiencing)\b", text, re.I))
    symptom_text = problem_text(text)
    problem = bool(classify(application(text), symptom_text) or signals(symptom_text) or re.search(r"\b(problem|issue|fault|crash|fix|resolve|troubleshoot|wrong with)\b", symptom_text, re.I))
    resolution = bool(re.search(r"\b(?:fix|resolve|repair|troubleshoot|diagnose)\b", symptom_text, re.I))
    reported_first = bool((signals(symptom_text) or classify(application(text), symptom_text)) and not re.match(
        r"\s*(?:find|search|show|list|what|which|where|when|has|have|did|are|is|check)\b", symptom_text, re.I))
    troubleshoot = problem and not informational_question(text) and (
        resolution or reported_first or (not status_scope and not similar and not history_requested))
    if application(text) in {"CPU", "RAM"} and not classify(application(text), symptom_text):
        troubleshoot = False
    status_only = bool(status_scope)
    if not (status_only or similar or troubleshoot or history_requested):
        return None
    if similar and not signals(text) and request.context and request.context.previous_text:
        text = request.context.previous_text + " " + text
    query_text = text
    app = application(text)
    sig = signals(text)
    code = CODE.search(text)
    named_code = None if code else NAMED_CODE.search(text)
    q = select(Computer).options(joinedload(Computer.lab)).where(
        Computer.deleted_at.is_(None), Laboratory.is_demo == Computer.is_demo
    ).join(Computer.lab)
    lab_ids = db.info.get("staff_lab_ids")
    if lab_ids is not None:
        q = q.where(Computer.lab_id.in_(lab_ids))
    if not allow_real:
        q = q.where(Computer.is_demo.is_(True))
    elif not settings.demo_mode:
        q = q.where(Computer.is_demo.is_(False))
    if request.laboratory_id:
        q = q.where(Computer.lab_id == request.laboratory_id)
    candidates = []
    if request.computer_id:
        q = q.where(Computer.id == request.computer_id)
        if code:
            q = q.where(Computer.pc_code.ilike(f"PC-{int(code.group(1)):02d}"))
        elif named_code:
            q = q.where(Computer.pc_code.ilike(named_code.group(0)))
    elif code:
        q = q.where(Computer.pc_code.ilike(f"PC-{int(code.group(1)):02d}"))
    elif named_code:
        q = q.where(Computer.pc_code.ilike(named_code.group(0)))
    else:
        q = q.where(False)
    computers = db.scalars(q).all()
    # Match named laboratories only against authorized records.
    if computers:
        named = [c for c in computers if c.lab.name.casefold() in text.casefold()
                 or c.lab.name.casefold().replace(" laboratory", " lab") in text.casefold()]
        if named:
            computers = named
    c = computers[0] if len(computers) == 1 else None
    internal_status = _status(db, c, settings, app) if c and (status_scope or troubleshoot) else None
    public_status = None
    if internal_status and status_scope:
        public_status = dict(internal_status)
        if status_scope == "checks":
            public_status["observations"] = [r for r in internal_status["observations"] if r["check_name"] in requested_checks]
            public_status["missing_checks"] = [name for name in requested_checks if name not in {r["check_name"] for r in public_status["observations"]}]
            public_status["latest_observation"] = public_status["observations"][0]["checked_at"] if public_status["observations"] else None
            public_status.update(health=None, connection=None, last_heartbeat=None, open_issues=[])
    result = dict(request_types=(["Troubleshooting"] if troubleshoot else []) +
                  (["Computer status"] if status_only else []) +
                  (["Similar problems"] if similar_current or troubleshoot else []) +
                  (["Historical solutions"] if history_requested else []),
                  application=app, reported_problem=text if troubleshoot else None,
                  computer=identity(c) if c else None, candidates=[identity(x) for x in computers] if len(computers) > 1 else [],
                  status=public_status, status_scope=status_scope, requested_checks=requested_checks,
                  similar_search_available=bool(app and (sig or classify(app, query_text))),
                  diagnostic_findings=relevant_findings(internal_status, app, sig) if troubleshoot else [],
                  readiness=None, possible_causes=[], steps=[],
                  current=[], historical=[], solutions=[], current_computers=0, historical_computers=0,
                  limitations=[],
                  record_action_requested=bool(re.search(r"\b(?:report|log) (?:a |the )?(?:fault|issue|problem)\b|\b(?:log|document) (?:a |the )?repair\b", text, re.I)))
    if c and re.search(r"\b(ready|readiness)\b", text, re.I):
        if c.is_demo or settings.is_cloud_runtime:
            profiles = db.scalars(select(ExaminationProfile).where(
                ExaminationProfile.is_demo.is_(c.is_demo), ExaminationProfile.is_active.is_(True))).all()
            profiles = [p for p in profiles if re.search(rf"\b{re.escape(p.subject)}\b", text, re.I)]
            if len(profiles) == 1:
                from app.services.exam_readiness import assess_laboratory
                assessment = assess_laboratory(db, profiles[0], c.lab, computer_ids=[c.id])
                item = assessment["computers"][0]
                result["readiness"] = {"profile": profiles[0].name, "status": item["readiness_status"],
                    "checks_passed": item["checks_passed"], "checks_required": item["checks_required"],
                    "is_demo": c.is_demo, "main_issue": item["main_issue"]}
        else:
            result["limitations"].append("A live examination readiness assessment is not available for this device.")
    if (code or named_code or request.computer_id) and not computers:
        result["limitations"].append("The requested computer was not found in the accessible records.")
    if len(computers) > 1:
        result["limitations"].append("Select the correct laboratory to identify the computer.")
    if troubleshoot:
        result["steps"] = steps_for(app, sig, c.operating_system if c else None)
        scenario = classify(app, query_text)
        from app.services.troubleshooting_scenarios import context_platform, procedure_for_system
        os_family = context_platform(query_text, c.operating_system if c else None)
        if scenario:
            scenario = procedure_for_system(scenario, os_family)
        if ambiguous_report(query_text):
            result["steps"] = [dict(title="Clarify the reported failure",
                instructions="Describe which operation failed and which checks succeeded. Review one failure at a time.",
                command=None, environment=None, admin_required=False,
                expected="The affected operation and error category are identified.",
                otherwise="Ask the lab assistant to review any remaining ambiguity.")]
            result["possible_causes"] = ["The report contains multiple or unclear symptoms. The cause is not established."]
        elif scenario and scenario not in {"python_path", "mysql_service", "jupyter_start"}:
            from app.services.troubleshooting_registry import local_guidance
            resolved = local_guidance(scenario, os_family)
            result["steps"] = [
                dict(title=s.title, instructions=s.instruction, command=s.command,
                     environment=s.command_environment, admin_required=s.requires_admin,
                     expected=s.expected_result, otherwise=s.conditional_action or "If the issue persists, ask the lab assistant for review.")
                for s in resolved.steps
            ]
            if scenario == "mysql_client":
                # Preserve the existing read-only, authorized SQL verification
                # after the client has opened and connected successfully.
                result["steps"].append(steps_for("MySQL", sig, c.operating_system if c else None)[-1])
            result["possible_causes"] = [BY_ID[scenario].possible_cause]
        elif app == "MySQL" and "authentication" in sig:
            result["possible_causes"] = ["Account access or authentication settings may be involved; verify the exact error."]
        elif app == "MySQL":
            result["possible_causes"] = ["A service, client, connection or authentication issue is possible. The reported symptom alone does not identify the cause."]
        else:
            result["possible_causes"] = ["The cause is not confirmed. Use the checks below to narrow it down."]
    searchable = bool(sig or classify(app, query_text))
    history_only = bool(app and not searchable and re.search(r"\b(previous|historical|history|before|solution|solutions)\b", text, re.I))
    if not (similar or troubleshoot or history_requested) or (not searchable and not history_only) or not app:
        if similar and (not searchable or not app):
            result["limitations"].append("Describe the specific symptom or refer to a previous request to search for similar problems.")
        return result
    if history_only:
        result["limitations"].append("Historical matches are based on the application only; compare symptoms before using a repair.")
    def historical_match(text, record_app=None):
        return matches(app, sig, text, record_app, query_text=query_text) if searchable else (application(text) or application(record_app or "")) == app
    demo_values = [c.is_demo] if c else ([False] if allow_real else [True])
    now = utc_now()
    for demo in demo_values:
        fault_query = select(Fault).join(Fault.computer).options(joinedload(Fault.computer).joinedload(Computer.lab)).where(
            Fault.is_demo.is_(demo), Computer.is_demo.is_(demo), Laboratory.id == Computer.lab_id,
            Laboratory.is_demo.is_(demo), Computer.deleted_at.is_(None))
        if lab_ids is not None:
            fault_query = fault_query.where(Computer.lab_id.in_(lab_ids))
        faults = db.scalars(fault_query).all()
        for f in faults:
            if c and f.computer_id == c.id:
                continue
            if not historical_match(f.title + " " + f.reported_symptoms, f.application):
                continue
            entry = dict(computer=identity(f.computer), source="Fault report", record_id=f.id,
                         description=safe_excerpt(f.title), timestamp=f.reported_at.isoformat(), status=f.status)
            if f.status == "resolved":
                result["historical"].append(entry)
            elif searchable:
                result["current"].append(entry)
        complaint_query = select(Complaint, Computer).join(Computer, Computer.id == Complaint.computer_id)
        if lab_ids is not None:
            complaint_query = complaint_query.where(Computer.lab_id.in_(lab_ids))
        complaints = db.execute(complaint_query
            .join(Laboratory, Laboratory.id == Computer.lab_id).options(joinedload(Computer.lab))
            .where(Complaint.lab_id == Computer.lab_id, Computer.is_demo.is_(demo),
                   Laboratory.is_demo.is_(demo), Computer.deleted_at.is_(None), Complaint.status == "pending")).all()
        for complaint, pc in complaints:
            if searchable and (not c or pc.id != c.id) and matches(app, sig, complaint.description, query_text=query_text):
                result["current"].append(dict(computer=identity(pc), source="Unverified student complaint",
                    record_id=complaint.id, description=safe_excerpt(complaint.description),
                    timestamp=complaint.reported_at.isoformat(), status="pending"))
        resolved = db.execute(complaint_query
            .join(Laboratory, Laboratory.id == Computer.lab_id).options(joinedload(Computer.lab))
            .where(Complaint.lab_id == Computer.lab_id, Computer.is_demo.is_(demo),
                   Laboratory.is_demo.is_(demo), Computer.deleted_at.is_(None), Complaint.status == "solved")).all()
        for complaint, pc in resolved:
            if (not c or pc.id != c.id) and historical_match(complaint.description):
                result["historical"].append(dict(computer=identity(pc), source="Solved student complaint (unverified repair)",
                    record_id=complaint.id, description=safe_excerpt(complaint.description),
                    timestamp=(complaint.resolved_at or complaint.reported_at).isoformat(), status="solved"))
        checks = set(CHECKS_BY_APPLICATION.get(canonical_application(app) or "", ()))
        for check, signal in CHECK_SIGNALS.items():
            if signal in sig and (not app or app in {"Network", "Storage", "CPU", "RAM"}):
                checks.add(check)
        if app in {"CPU", "RAM"}:
            checks = {"cpu_usage" if app == "CPU" else "ram_usage"}
        relevant = {check for check in checks if CHECK_SIGNALS.get(check) in sig}
        if relevant:
            diagnostic_query = select(Diagnostic, Computer).join(Computer, Computer.id == Diagnostic.computer_id)
            if lab_ids is not None:
                diagnostic_query = diagnostic_query.where(Computer.lab_id.in_(lab_ids))
            rows = db.execute(diagnostic_query
                .join(Laboratory, Laboratory.id == Computer.lab_id).options(joinedload(Computer.lab))
                .where(Diagnostic.is_demo.is_(demo), Computer.is_demo.is_(demo), Laboratory.is_demo.is_(demo),
                       Computer.deleted_at.is_(None), Diagnostic.check_name.in_(relevant))
                .order_by(Diagnostic.checked_at.desc(), Diagnostic.id.desc())).all()
            seen = set()
            for row, pc in rows:
                key = (pc.id, row.check_name)
                if key in seen:
                    continue
                seen.add(key)
                limit = settings.demo_readiness_stale_seconds if demo else settings.monitoring_diagnostic_stale_seconds
                connected = (pc.status != "offline" if demo else
                             pc.monitoring_enabled and pc.last_seen_at is not None and
                             0 <= (now - pc.last_seen_at).total_seconds() <= settings.monitoring_heartbeat_timeout_seconds)
                if (not c or pc.id != c.id) and connected and row.result in {"failed", "warning"} and 0 <= (now-row.checked_at).total_seconds() <= limit:
                    result["current"].append(dict(computer=identity(pc), source="Sample diagnostic" if demo else "Agent diagnostic" if row.data_source == "agent" else "Recorded diagnostic",
                        record_id=row.id, description=row.check_name.replace("_", " "), timestamp=row.checked_at.isoformat(), status=row.result))
        query = eligible_demo_knowledge_query() if demo else trusted_knowledge_query().join(Repair.fault).join(Fault.computer).where(
            Repair.verification_details.is_not(None), Repair.verified_at.is_not(None),
            Repair.verified_by_id.is_not(None), Repair.verified_by.has(User.is_demo.is_(False)),
            Repair.performed_by.has(User.is_demo.is_(False)), func.length(func.trim(Repair.verification_details)) > 0, Fault.is_demo.is_(False), Computer.is_demo.is_(False),
            Computer.lab.has(Laboratory.is_demo.is_(False)))
        query = query.options(joinedload(KnowledgeBaseEntry.repair).joinedload(Repair.fault)
                              .joinedload(Fault.computer).joinedload(Computer.lab))
        if lab_ids is not None:
            query = query.where(KnowledgeBaseEntry.repair.has(
                Repair.fault.has(Fault.computer.has(Computer.lab_id.in_(lab_ids)))))
        for entry in (db.scalars(query).unique().all() if history_requested else []):
            repair = entry.repair
            fault = repair.fault
            if historical_match(entry.problem_title + " " + entry.symptoms, entry.application or fault.application):
                result["solutions"].append(dict(id=entry.id, repair_id=repair.id, fault_id=fault.id,
                    computer=identity(fault.computer), problem=safe_excerpt(entry.problem_title), solution=safe_excerpt(entry.solution),
                    verified_at=repair.verified_at.isoformat(), relevance="Matching application and symptom" if sig else "Application match only"))
    result["current_computers"] = len({r["computer"]["id"] for r in result["current"]})
    result["historical_computers"] = len({r["computer"]["id"] for r in result["historical"]})
    return result
