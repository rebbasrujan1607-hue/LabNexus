"""Resolve a validated utterance against demo records without mutating data."""

import re
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings
from app.services.lab_scope import demo_scope
from app.models import Computer, Diagnostic, ExaminationProfile, Fault, Laboratory
from app.schemas.voice import VoiceExtraction, VoiceInterpretRequest, VoiceInterpretation
from app.services.voice_ai import OpenAIResponsesProvider, ProviderFailure, provider_is_configured
from app.schemas.solutions import SolutionSearchRequest
from app.services.solution_retrieval import search_solutions, symptom_concepts, tokenize
from app.services.voice_problem_language import informational_question, problem_text
from app.services.exam_readiness import assess_laboratory

_CODE = re.compile(r"\b(?:pc|computer|system|machine)\s*[-#]?\s*(\d{1,3})\b", re.IGNORECASE)
_GREETING_PREFIX = re.compile(r"^(?:(?:hello|hi|hey)(?:\s+labnexus)?|good\s+(?:morning|afternoon|evening))(?:[\s,!.:;-]+|$)", re.IGNORECASE)
_HELP_ONLY = re.compile(r"^(?:what\s+can\s+you\s+do|help|help\s+me|show\s+capabilities|what\s+can\s+labnexus\s+do)[?.!\s]*$", re.IGNORECASE)
_UNSAFE_COMMAND = re.compile(
    r"^(?:(?:please|can\s+you|could\s+you|would\s+you|i\s+want\s+you\s+to|automatically|now)\s+)*(?:restart|reboot|shutdown|shut\s+down|power\s+off|delete|remove|wipe|erase|format|reset)\b",
    re.IGNORECASE,
)


def _strip_greeting(text: str) -> str:
    cleaned = text.strip()
    while True:
        without_greeting = _GREETING_PREFIX.sub("", cleaned, count=1).strip()
        if without_greeting == cleaned:
            return cleaned
        cleaned = without_greeting


def _application_from_text(text: str) -> str | None:
    from app.services.troubleshooting_scenarios import detect_application
    return detect_application(text)


def _has_fault_symptom(text: str) -> bool:
    symptom_patterns = (
        r"\bnot\s+opening\b", r"\bnot\s+open(?:ing)?\b", r"\b(?:does not|doesn't|won't|cannot|can't|will not)\s+(?:open|start|launch|work|connect|respond|recogni[sz]e|detect)\b",
        r"\bfail(?:s|ed|ing)?\s+to\s+(?:open|start|launch|run|connect|respond)\b", r"\bnot\s+(?:working|responding|starting|launching|detected)\b",
        r"\b(?:crash(?:es|ed|ing)?|closes? unexpectedly|keeps? closing|service stopped|connection refused|authentication failure|module not found|package missing|not installed|missing|command not (?:found|recognized|recognised))\b",
        r"\b(?:restarts?|shuts? down|powers? off|deletes? files?)\s+automatically\b", r"\b(?:avvatledu|avvatle|dorakatledu|panicheyatledu)\b",
        r"\b(?:issue|problem|fault|error)\s+(?:with|on|in)\b", r"\b(?:report|log)\s+(?:a\s+)?(?:fault|issue|problem)\b",
    )
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in symptom_patterns)


def _friendly_capabilities() -> str:
    return "Hello! I can help report a lab fault, find verified repair solutions, check a computer's recorded status, document a repair, or assess examination readiness. What would you like to do?"


def _supported_actions_message() -> str:
    return "I can help with lab fault reports, verified solution search, recorded computer status, repair documentation, and examination readiness. Describe one of those tasks to continue."


def local_extract(text: str) -> VoiceExtraction:
    cleaned = _strip_greeting(text)
    normalized = cleaned.casefold()
    intents: list[str] = []
    match = _CODE.search(text)
    computer_code = f"PC-{int(match.group(1)):02d}" if match else None
    application = _application_from_text(cleaned)
    subject = next((name for name in ("DBMS", "Java", "Python", "Machine Learning", "Web Development") if re.search(rf"\b{re.escape(name)}\b", cleaned, re.IGNORECASE)), None)

    # First-person past-tense repair statements describe history; they do not ask
    # LabNexus to execute those actions.
    repair_action = re.search(
        r"\b(?:i|we)\s+(?:have\s+)?(?:restarted|installed|corrected|fixed|configured|updated|removed|deleted|formatted|shut\s+down|tested|verified)\b|"
        r"\b(?:service\s+)?(?:restart|install|correct|fix|configure|update|test|verify)\s+(?:chesanu|chesthanu)\b",
        normalized,
    )
    verification_request = re.search(r"\b(?:verify|verify\s+that|confirm|validate)\s+(?:the\s+)?repair\b|\brepair\s+(?:verification|verify)\b", normalized)

    if _UNSAFE_COMMAND.search(cleaned) and not repair_action:
        return VoiceExtraction(
            intents=[], response_kind="unsafe_action",
            response_message="LabNexus does not execute computer-control or destructive commands. No computer or record was changed. You can report a fault, check recorded status, find verified solutions, document a repair, or assess exam readiness.",
            computer_code=computer_code, application=application,
        )
    if not cleaned and text.strip():
        return VoiceExtraction(intents=[], response_kind="greeting", response_message=_friendly_capabilities())
    if _HELP_ONLY.fullmatch(cleaned):
        return VoiceExtraction(intents=[], response_kind="help", response_message=_supported_actions_message())
    if verification_request and not repair_action:
        return VoiceExtraction(
            intents=["VERIFY_REPAIR"], response_kind="clarification",
            response_message="Repair verification is a separate, evidence-backed step. Open Repair History, select the saved attempt, enter the test evidence, and explicitly confirm the outcome. This interpretation does not verify or change a repair.",
            computer_code=computer_code, application=application,
            clarification_question="Which saved repair attempt do you want to review in Repair History?",
        )

    report_words = ("not opening", "not open", "does not open", "doesn't open", "fails to open", "won't open", "cannot open", "can't open", "avvatledu", "avvatle", "dorakatledu", "not working", "not responding")
    solution_words = ("previous solution", "previous fix", "solution", "solutions", "fix for", "emaina undha", "emaina unda", "how was", "how to resolve", "find solution", "find previous")
    status_request = bool(re.search(r"\b(?:status|health|online|offline)\b", normalized) and (computer_code or re.search(r"\b(?:check|what is|what's|tell me|status of)\b", normalized)))
    exam_request = bool(re.search(r"\b(?:exam|examination|practical|readiness)\b", normalized) and re.search(r"\b(?:ready|readiness|check|assess|prepared|ga undha|ga unda)\b", normalized))

    if repair_action:
        intents.append("LOG_REPAIR")
    symptom_text = problem_text(cleaned).casefold()
    explicit_fault_report = re.search(r"\b(?:report|log|having|have|has|experiencing|seeing|get(?:ting)?)\s+(?:an?\s+)?(?:fault|issue|problem|error)\b", symptom_text)
    technical_error = bool(re.search(r"\b(?:error|fault|issue|problem)\b", symptom_text) and (application or computer_code or re.search(r"\b(?:computer|pc|system|lab|laboratory)\b", symptom_text)))
    if not informational_question(cleaned) and (_has_fault_symptom(symptom_text) or any(word in symptom_text for word in report_words) or explicit_fault_report or technical_error):
        intents.append("REPORT_FAULT")
    if any(word in normalized for word in solution_words):
        intents.append("FIND_SOLUTION")
    if status_request:
        intents.append("CHECK_PC_STATUS")
    if exam_request:
        intents.append("CHECK_EXAM_READINESS")

    if not intents:
        if _CODE.search(cleaned) or application or re.search(r"\b(?:computer|pc|laboratory|lab|software)\b", normalized):
            return VoiceExtraction(
                intents=[], response_kind="clarification",
                response_message="I couldn't determine which LabNexus task you want. You can report a fault, find a verified solution, check a PC's recorded status, document a repair, or check examination readiness.",
                computer_code=computer_code, application=application,
                clarification_question="What would you like LabNexus to do? Please describe the fault, solution search, status check, repair, or exam readiness request.",
            )
        return VoiceExtraction(intents=[], response_kind="unsupported", response_message=_supported_actions_message())

    title = f"{application} issue reported" if application and "REPORT_FAULT" in intents else ("Computer issue reported" if computer_code and "REPORT_FAULT" in intents else None)
    symptoms = cleaned if "REPORT_FAULT" in intents and _has_fault_symptom(symptom_text) else None
    repair_description = cleaned if "LOG_REPAIR" in intents else None
    clarification = None
    if "CHECK_EXAM_READINESS" in intents and not subject:
        clarification = "Which examination profile should I check (DBMS, Java, Python, Machine Learning, or Web Development)?"
    response_kind = "action"
    return VoiceExtraction(
        intents=intents,
        response_kind=response_kind,
        response_message=None,
        computer_code=computer_code,
        application=application,
        problem_title=title,
        reported_symptoms=symptoms,
        repair_description=repair_description,
        exam_subject=subject,
        clarification_question=clarification,
    )


def _computer_summary(computer: Computer) -> dict:
    return {"id": computer.id, "pc_code": computer.pc_code, "lab_id": computer.lab_id, "lab_name": computer.lab.name, "status": computer.status, "is_demo": computer.is_demo}


def _fault_summary(fault: Fault) -> dict:
    return {"id": fault.id, "computer_id": fault.computer_id, "pc_code": fault.computer.pc_code, "lab_name": fault.computer.lab.name, "title": fault.title, "application": fault.application, "status": fault.status, "reported_symptoms": fault.reported_symptoms}


def apply_open_groq_guidance(guidance, answer):
    """Keep display-only provider text separate from application evidence."""
    guidance.update(answer_source="groq", assistant_answer=answer, troubleshooting_notice=None,
                    steps=[], possible_causes=[], diagnostic_findings=[], record_action_requested=False)


async def interpret_utterance(
    db: Session,
    request: VoiceInterpretRequest,
    settings: Settings,
    *,
    provider=None,
    allow_real=False,
    gemini_authorized=False,
    troubleshooting_provider=None,
    groq_authorized=False,
    groq_provider=None,
    developer_groq_provider=None,
) -> VoiceInterpretation:
    """Interpret and retrieve authorized context without mutating records."""
    from app.services.voice_guidance import build_guidance
    from app.services.groq_open_troubleshooting import GroqUnavailable, OpenGroqTroubleshooter
    from app.schemas.voice_guidance import VoiceGuidance

    # Consent and provider authorization govern sending. Local intent, topic,
    # record lookup, and scenario recognition never determine AI eligibility.
    answer = None
    groq_failed = False
    open_provider = developer_groq_provider
    if request.external_ai_consent and open_provider is None and groq_authorized:
        from app.services.groq_troubleshooting import configured
        from app.services.local_development_groq import local_development_configured, LocalDevelopmentGroq
        if configured(settings) or local_development_configured(settings):
            open_provider = groq_provider or (LocalDevelopmentGroq(settings) if local_development_configured(settings)
                                              else OpenGroqTroubleshooter(settings))
    if request.external_ai_consent and open_provider is not None:
        try:
            answer = await open_provider.generate(request.text)
        except (GroqUnavailable, ValueError):
            groq_failed = True

    source = "local_rules"
    deterministic = local_extract(request.text)
    guidance = (None if deterministic.response_kind in {"unsafe_action", "greeting", "help"} else
                build_guidance(db, request, settings, allow_real=allow_real))
    if answer is not None:
        if guidance is None:
            guidance = VoiceGuidance(request_types=[]).model_dump()
        # Local retrieval is shown only for explicit record requests. These
        # checks do not affect whether the question reaches Groq.
        similar = bool(re.search(r"\b(?:similar|same|related)\s+(?:[\w-]+\s+){0,4}(?:faults?|issues?|problems?|complaints?|reports?)\b|"
                                 r"\bother (?:computers?|pcs?|machines?)\b.*\b(?:faults?|issues?|problems?|facing)\b",
                                 request.text, re.I))
        history = bool(re.search(r"\b(?:previous|historical|past|prior|verified)\s+"
                                 r"(?:[\w-]+\s+){0,4}(?:faults?|repairs?|solutions?|issues?|complaints?|reports?|fixes?)\b|"
                                 r"\b(?:fault|repair|complaint) history\b|\b(?:occurred|happened) (?:before|previously)\b",
                                 request.text, re.I))
        from app.services.voice_guidance import NAMED_CODE
        status = bool(guidance.get("status_scope") and (
            request.computer_id or request.laboratory_id or
            NAMED_CODE.search(request.text) or
            re.search(r"\b(?:pc|computer|system|machine)\s*[-#]?\s*\d+\b|\b(?:this|that|my) (?:pc|computer|machine)\b",
                      request.text, re.I)))
        guidance["request_types"] = (
            (["Computer status"] if status else []) +
            (["Similar problems"] if similar else []) +
            (["Historical solutions"] if history else []))
        if not similar:
            guidance.update(current=[], current_computers=0, similar_search_available=False)
        if not history:
            guidance.update(historical=[], historical_computers=0, solutions=[])
        if not status:
            guidance.update(status=None, status_scope=None, requested_checks=[])
        if not (status or similar or history or guidance.get("readiness")):
            guidance.update(computer=None, candidates=[], limitations=[])
        apply_open_groq_guidance(guidance, answer)
    elif groq_failed and guidance:
        guidance["troubleshooting_notice"] = "Groq was unavailable or the question could not be sent safely. Local rules are shown."
    if (not settings.groq_troubleshooting_enabled and guidance and guidance["steps"]
            and not guidance["record_action_requested"] and guidance.get("answer_source") != "groq"):
        from app.services.gemini_troubleshooting import (
            GeminiTroubleshooter, GeminiUnavailable, configured, technical_summary,
        )
        if configured(settings) and gemini_authorized:
            # Only a fixed technical vocabulary and normalized OS family leave
            # the server. Never send records, identifiers or raw utterances.
            computer = guidance.get("computer")
            os_name = None
            if computer:
                os_name = db.scalar(select(Computer.operating_system).where(Computer.id == computer["id"]))
            summary = technical_summary(request.text, os_name)
            try:
                if not summary:
                    raise GeminiUnavailable("More technical detail is needed.")
                adapter = troubleshooting_provider or GeminiTroubleshooter(settings)
                response = await adapter.generate(summary)
                from app.services.gemini_troubleshooting import validate_safety
                response = validate_safety(response)
                guidance["steps"] = [
                    dict(title=s.title, instructions=s.instruction, command=s.command,
                         environment=s.command_environment, admin_required=s.requires_admin,
                         expected=s.expected_result, otherwise=s.conditional_action or "")
                    for s in response.steps
                ]
                guidance["troubleshooting_source"] = "gemini"
                guidance["troubleshooting_notice"] = response.clarification
            except (GeminiUnavailable, ValueError):
                guidance["troubleshooting_notice"] = "Gemini was unavailable or its instructions could not be validated. Local rules are shown."
    extraction = deterministic
    message = ("Groq was unavailable or the question could not be sent safely. Local rules are shown."
               if groq_failed else "Local rule-based interpretation is in use; this is not a live AI response.")

    # Read-only enquiries can be answered even without a mutation intent or a PC.
    # Never expose real records through the legacy demo mutation workflow.
    from app.services.local_development_groq import local_development_configured
    local_staff_query = groq_authorized and local_development_configured(settings)
    if not settings.demo_mode and not settings.is_cloud_runtime and ((not guidance and not local_staff_query) or
                                   (guidance and guidance["record_action_requested"])):
        raise HTTPException(403, "Only read-only authorized monitoring enquiries are available.")
    if guidance and not guidance["record_action_requested"] and (
        not settings.demo_mode or
        settings.groq_troubleshooting_enabled or
        (guidance["computer"] and not guidance["computer"]["is_demo"]) or
        guidance.get("answer_source") == "groq" or
        (deterministic.response_kind == "unsupported" and bool(guidance["steps"])) or
        (deterministic.response_kind != "action" and
         "CHECK_EXAM_READINESS" not in deterministic.intents and
         (guidance["computer"] or ("Similar problems" in guidance["request_types"] and not guidance["steps"])))
    ):
        computer = guidance["computer"]
        status = guidance["status"]
        return VoiceInterpretation(
            source="live_ai" if (guidance.get("answer_source") == "groq" or guidance.get("troubleshooting_source") == "gemini") else "local_rules", input_method=request.input_method,
            intents=deterministic.intents if deterministic.response_kind == "action" else [],
            response_kind="action", requested_computer_code=deterministic.computer_code,
            computer=({"id": computer["id"], "pc_code": computer["pc_code"],
                       "lab_name": computer["lab_name"], "is_demo": computer["is_demo"]} if computer else None),
            computer_candidates=guidance["candidates"], application=guidance["application"],
            guidance=guidance, confirmation_required=False,
            provider_message=("Groq generated this response. Authorized LabNexus records remain separate."
                              if guidance.get("answer_source") == "groq"
                              else "Local rules and authorized stored records; no commands were executed."),
        )

    # The legacy extraction provider may refine only locally supported record
    # actions. General Groq answers never create a mutation form.
    no_action_kinds = {"greeting", "help", "unsupported", "unsafe_action"}
    if deterministic.response_kind not in no_action_kinds | {"clarification"}:
        if provider is None and provider_is_configured(settings):
            provider = OpenAIResponsesProvider(settings)
        if provider is not None:
            try:
                proposed = await provider.extract(request.text, request.context.previous_text if request.context else None)
                allowed = set(deterministic.intents)
                proposed_intents = set(proposed.intents)
                # Provider output may refine a rule-supported request, but may
                # not introduce a new action unsupported by the utterance.
                if proposed_intents and proposed_intents.issubset(allowed):
                    proposed.intents = deterministic.intents
                    proposed.response_kind = deterministic.response_kind
                    proposed.computer_code = deterministic.computer_code
                    proposed.application = deterministic.application
                    proposed.problem_title = deterministic.problem_title
                    proposed.reported_symptoms = deterministic.reported_symptoms
                    proposed.repair_description = deterministic.repair_description
                    proposed.exam_subject = deterministic.exam_subject
                    proposed.response_message = deterministic.response_message
                    proposed.clarification_question = deterministic.clarification_question
                    extraction = proposed
                    source = "live_ai"
                    message = "The configured AI provider returned schema-validated fields checked against LabNexus intent rules. Review them before continuing."
                else:
                    message = "The provider result did not match the locally detected request, so LabNexus kept the safe local interpretation."
            except ProviderFailure as exc:
                if not settings.ai_fallback_enabled:
                    raise HTTPException(status_code=503, detail={"code": "ai_provider_unavailable", "message": str(exc)}) from exc
                message = f"{exc} Local rule-based interpretation is shown instead; it is not a live AI response."
        elif settings.ai_provider.lower() == "openai" and settings.ai_fallback_enabled:
            message = "AI configuration is incomplete. Local rule-based interpretation is in use; this is not a live AI response."
        elif not settings.ai_fallback_enabled:
            raise HTTPException(status_code=503, detail={"code": "ai_provider_not_configured", "message": "AI is not configured and local interpretation is disabled."})

    if extraction.response_kind in no_action_kinds or extraction.response_kind == "clarification" and extraction.intents == ["VERIFY_REPAIR"]:
        return VoiceInterpretation(
            source=source,
            input_method=request.input_method,
            intents=extraction.intents,
            response_kind=extraction.response_kind,
            response_message=extraction.response_message,
            requested_computer_code=extraction.computer_code,
            clarification_question=extraction.clarification_question,
            confirmation_required=False,
            provider_message=message,
        )

    computer_code = extraction.computer_code
    computers_query = select(Computer).options(joinedload(Computer.lab)).where(Computer.is_demo.is_(demo_scope(db)))
    if request.computer_id:
        computers_query = computers_query.where(Computer.id == request.computer_id)
    if request.laboratory_id:
        computers_query = computers_query.where(Computer.lab_id == request.laboratory_id)
    if computer_code:
        normalized_code = computer_code.upper().replace(" ", "")
        if normalized_code.isdigit():
            normalized_code = f"PC-{int(normalized_code):02d}"
        computers_query = computers_query.where(Computer.pc_code.ilike(normalized_code))
    computers = []
    if request.computer_id is not None or computer_code:
        computers = db.scalars(computers_query.order_by(Computer.lab_id, Computer.pc_code, Computer.id)).all()
    selected_computer = computers[0] if len(computers) == 1 else None
    candidates = [_computer_summary(item) for item in computers] if len(computers) > 1 else []
    if request.computer_id and not computers:
        raise HTTPException(status_code=404, detail={"code": "computer_not_found", "message": "The selected demonstration computer was not found."})

    unresolved_faults: list[Fault] = []
    if selected_computer:
        unresolved_faults = db.scalars(
            select(Fault)
            .options(joinedload(Fault.computer).joinedload(Computer.lab))
            .where(Fault.computer_id == selected_computer.id, Fault.is_demo.is_(demo_scope(db)), Fault.status.in_(("open", "in_progress", "escalated")))
            .order_by(Fault.reported_at.desc(), Fault.id.desc())
        ).all()
    selected_fault = next((fault for fault in unresolved_faults if fault.id == request.fault_id), None)
    if request.fault_id and not selected_fault:
        raise HTTPException(status_code=404, detail={"code": "fault_not_found", "message": "The selected open demonstration fault was not found for this computer."})
    if not selected_fault and len(unresolved_faults) == 1:
        selected_fault = unresolved_faults[0]
    fault_candidates = [_fault_summary(item) for item in unresolved_faults] if len(unresolved_faults) > 1 and not request.fault_id else []

    knowledge_matches = []
    search = " ".join(x for x in (extraction.problem_title, extraction.reported_symptoms, request.text) if x)
    if "FIND_SOLUTION" in extraction.intents or "REPORT_FAULT" in extraction.intents:
        search_payload = SolutionSearchRequest(
            query=search,
            application=extraction.application,
            reported_symptoms=extraction.reported_symptoms,
            computer_id=selected_computer.id if selected_computer else None,
            limit=5,
        )
        knowledge_matches = search_solutions(db, search_payload)["items"]

    missing = []
    clarification = extraction.clarification_question
    response_kind = extraction.response_kind
    response_message = extraction.response_message
    intents = set(extraction.intents)
    if selected_computer is None and not candidates and intents.intersection({"REPORT_FAULT", "LOG_REPAIR", "CHECK_PC_STATUS"}):
        missing.append("computer")
        if computer_code:
            clarification = f"I couldn't find a registered computer matching {computer_code}. Check the PC code or correct the transcription; LabNexus did not select another computer."
        else:
            clarification = clarification or "Which computer is this about? Please include its PC code, such as PC-23."
    if candidates:
        missing.append("laboratory")
        clarification = "That PC code exists in more than one laboratory. Choose the correct laboratory."
    elif computer_code and selected_computer is None:
        clarification = clarification or f"I couldn't find a registered computer matching {computer_code}. Check the PC code or choose a registered computer."
    if "REPORT_FAULT" in intents:
        if not extraction.problem_title:
            missing.append("problem_title")
        if not extraction.reported_symptoms:
            missing.append("reported_symptoms")
        if not extraction.application and not computer_code:
            missing.append("application")
        if missing and not clarification:
            clarification = "Please add the missing fault details before submitting the report."
    if "LOG_REPAIR" in intents:
        if not extraction.repair_description:
            missing.append("repair_description")
            clarification = clarification or "What repair action was performed? Please describe it before logging the attempt."
        if not selected_fault and not fault_candidates:
            missing.append("open_fault")
            clarification = clarification or "I could not find an open fault for that computer. Select or report the relevant fault first."
        if fault_candidates:
            missing.append("fault")
            clarification = "Several faults are open for this computer. Select the fault this repair addressed."
    if "CHECK_EXAM_READINESS" in intents and not extraction.exam_subject:
        missing.append("exam_profile")
        clarification = clarification or "Which examination profile should I check?"

    duplicate_candidates = []
    recurring_candidates = []
    if selected_computer and "REPORT_FAULT" in intents and extraction.problem_title:
        active = unresolved_faults
        current_issue = " ".join((extraction.application or "", extraction.problem_title or "", extraction.reported_symptoms or ""))
        current_tokens = tokenize(current_issue)
        current_concepts = symptom_concepts(current_issue)
        for fault in active:
            prior_issue = " ".join((fault.application or "", fault.title, fault.reported_symptoms))
            ratio = SequenceMatcher(None, extraction.problem_title.casefold(), fault.title.casefold()).ratio()
            shared_concepts = bool(current_concepts & symptom_concepts(prior_issue))
            shared_terms = len(current_tokens & tokenize(prior_issue)) / max(1, len(current_tokens))
            application_match = bool(extraction.application and fault.application and extraction.application.casefold() == fault.application.casefold())
            if ratio >= 0.55 or (application_match and (shared_concepts or shared_terms >= 0.25)):
                duplicate_candidates.append(_fault_summary(fault))
        duplicate_candidates = duplicate_candidates[:5]
        history = db.scalars(
            select(Fault)
            .options(joinedload(Fault.computer).joinedload(Computer.lab))
            .where(Fault.is_demo.is_(demo_scope(db)), Fault.status == "resolved", Fault.computer_id != selected_computer.id)
            .order_by(Fault.reported_at.desc(), Fault.id.desc())
            .limit(100)
        ).all()
        for fault in history:
            prior_issue = " ".join((fault.application or "", fault.title, fault.reported_symptoms))
            app_match = bool(extraction.application and fault.application and extraction.application.casefold() == fault.application.casefold())
            concept_match = bool(current_concepts & symptom_concepts(prior_issue))
            term_match = len(current_tokens & tokenize(prior_issue)) / max(1, len(current_tokens))
            if app_match and (concept_match or term_match >= 0.25):
                recurring_candidates.append(_fault_summary(fault))
        recurring_candidates = recurring_candidates[:5]

    status_payload = None
    if selected_computer and "CHECK_PC_STATUS" in intents and (not guidance or guidance["status_scope"] == "full"):
        latest = db.scalars(select(Diagnostic).where(Diagnostic.computer_id == selected_computer.id, Diagnostic.is_demo.is_(demo_scope(db))).order_by(Diagnostic.checked_at.desc(), Diagnostic.id.desc())).all()
        seen = set()
        checks = []
        for item in latest:
            if item.check_name not in seen:
                seen.add(item.check_name)
                checks.append({"check_name": item.check_name, "result": item.result, "data_source": item.data_source, "checked_at": item.checked_at.isoformat()})
        status_payload = {**_computer_summary(selected_computer), "active_faults": [_fault_summary(fault) for fault in unresolved_faults], "latest_diagnostics": checks[:12]}

    profile_payload = None
    readiness_assessment = None
    if "CHECK_EXAM_READINESS" in intents and extraction.exam_subject:
        profiles = db.scalars(select(ExaminationProfile).where(ExaminationProfile.is_demo.is_(demo_scope(db)), ExaminationProfile.is_active.is_(True))).all()
        needle = extraction.exam_subject.lower()
        matches = [profile for profile in profiles if needle in profile.subject.lower() or needle in profile.name.lower()]
        if len(matches) == 1:
            profile = matches[0]
            labs = db.scalars(select(Laboratory).where(Laboratory.is_demo.is_(demo_scope(db))).order_by(Laboratory.name)).all()
            selected_lab = db.scalar(select(Laboratory).where(Laboratory.id == request.laboratory_id, Laboratory.is_demo.is_(demo_scope(db)))) if request.laboratory_id else None
            if request.laboratory_id and selected_lab is None:
                raise HTTPException(status_code=404, detail={"code": "laboratory_not_found", "message": "The selected demonstration laboratory was not found."})
            if selected_lab is None and extraction.laboratory_name:
                selected_lab = next((lab for lab in labs if lab.name.casefold() == extraction.laboratory_name.casefold()), None)
            if selected_lab is None:
                utterance = request.text.casefold()
                name_matches = [lab for lab in labs if lab.name.casefold() in utterance or lab.name.casefold().replace(" laboratory", " lab") in utterance]
                if not name_matches:
                    name_matches = [lab for lab in labs if profile.subject.casefold() in lab.name.casefold() and profile.subject.casefold() in utterance]
                if len(name_matches) == 1:
                    selected_lab = name_matches[0]
            profile_payload = {"id": profile.id, "name": profile.name, "subject": profile.subject, "required_checks": profile.required_checks, "readiness_available": False}
            if selected_lab:
                readiness_assessment = assess_laboratory(db, profile, selected_lab)
                profile_payload["laboratory"] = {"id": selected_lab.id, "name": selected_lab.name}
                profile_payload["message"] = "Computed from stored diagnostic records; this is not a live computer check."
            else:
                missing.append("laboratory")
                clarification = clarification or "Which laboratory should I assess? Please name one of the registered laboratories."
                profile_payload["laboratory_candidates"] = [{"id": lab.id, "name": lab.name} for lab in labs]
        elif not matches:
            missing.append("exam_profile")
            clarification = "I could not find that examination profile. Please choose a listed profile."

    if missing or candidates:
        response_kind = "clarification"
        response_message = clarification or "Please review the missing laboratory context before continuing."
    elif response_kind == "action" and not response_message:
        response_message = "I understood your LabNexus request. Review the information below before continuing."

    return VoiceInterpretation(
        source=source,
        input_method=request.input_method,
        intents=list(extraction.intents),
        response_kind=response_kind,
        response_message=response_message,
        requested_computer_code=computer_code,
        computer=_computer_summary(selected_computer) if selected_computer else None,
        computer_candidates=candidates,
        fault=_fault_summary(selected_fault) if selected_fault else None,
        fault_candidates=fault_candidates,
        application=extraction.application,
        problem_title=extraction.problem_title,
        reported_symptoms=extraction.reported_symptoms,
        repair_description=extraction.repair_description,
        clarification_question=clarification,
        missing_information=sorted(set(missing)),
        possible_duplicates=duplicate_candidates,
        possible_recurring=recurring_candidates,
        knowledge_matches=knowledge_matches,
        computer_status=status_payload,
        examination_profile=profile_payload,
        readiness_assessment=readiness_assessment,
        readiness_available=readiness_assessment is not None,
        confirmation_required=response_kind == "action" and bool(intents.intersection({"REPORT_FAULT", "LOG_REPAIR"})),
        guidance=guidance,
        provider_message=message,
    )
