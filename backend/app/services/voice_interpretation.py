"""Resolve a validated utterance against demo records without mutating data."""

import re
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings
from app.models import Computer, Diagnostic, ExaminationProfile, Fault, Laboratory
from app.schemas.voice import VoiceExtraction, VoiceInterpretRequest, VoiceInterpretation
from app.services.voice_ai import OpenAIResponsesProvider, ProviderFailure, provider_is_configured
from app.schemas.solutions import SolutionSearchRequest
from app.services.solution_retrieval import search_solutions, symptom_concepts, tokenize
from app.services.exam_readiness import assess_laboratory

_CODE = re.compile(r"\b(?:pc|computer|system)\s*[-#]?\s*(\d{1,3})\b", re.IGNORECASE)


def local_extract(text: str) -> VoiceExtraction:
    normalized = text.lower()
    intents = []
    report_words = ("not opening", "does not open", "fails to open", "won't open", "cannot open", "can't open", "avvatledu", "problem", "issue", "fault", "error")
    solution_words = ("previous solution", "previous fix", "solution", "fix for", "emaina undha", "emaina unda", "how was", "how to resolve")
    repair_words = ("restarted", "installed", "corrected", "fixed", "resolved", "chesanu", "chesthanu", "repair performed", "repair done")
    status_words = ("status enti", "status of", "check status", "computer status", "pc status")
    exam_words = ("exam", "examination", "practical", "ready ga undha", "ready ga unda", "readiness")
    if any(word in normalized for word in report_words):
        intents.append("REPORT_FAULT")
    if any(word in normalized for word in solution_words):
        intents.append("FIND_SOLUTION")
    if any(word in normalized for word in repair_words):
        intents.append("LOG_REPAIR")
    if any(word in normalized for word in status_words):
        intents.append("CHECK_PC_STATUS")
    if any(word in normalized for word in exam_words):
        intents.append("CHECK_EXAM_READINESS")

    if not intents:
        intents = ["FIND_SOLUTION"] if any(word in normalized for word in ("mysql", "java", "python", "jupyter", "network")) else ["REPORT_FAULT"]
    match = _CODE.search(text)
    computer_code = f"PC-{int(match.group(1)):02d}" if match else None
    application = next((name for name in ("MySQL", "Java", "Jupyter", "Python", "NumPy", "Pandas", "Network", "Node.js") if name.lower() in normalized), None)
    subject = next((name for name in ("DBMS", "Java", "Python", "Machine Learning", "Web Development") if name.lower() in normalized), None)
    repair_description = None
    if "restarted" in normalized or "service restart chesanu" in normalized or "service restart chesina" in normalized:
        repair_description = "Restarted the service (reported by the user; not yet verified)."
    elif "installed" in normalized:
        repair_description = "Installed the software or package (reported by the user; not yet verified)."
    elif "corrected" in normalized:
        repair_description = "Corrected the reported configuration (not yet verified)."
    elif "fixed" in normalized:
        repair_description = None
    title = f"{application} issue reported" if application else ("Technical issue reported" if "REPORT_FAULT" in intents else None)
    symptoms = text.strip() if "REPORT_FAULT" in intents else None
    clarification = None
    if "CHECK_EXAM_READINESS" in intents and not subject:
        clarification = "Which examination profile should I check (DBMS, Java, Python, Machine Learning, or Web Development)?"
    elif any(intent in intents for intent in ("REPORT_FAULT", "LOG_REPAIR", "CHECK_PC_STATUS")) and not computer_code:
        clarification = "Which computer is this about? Please include its PC code, such as PC-23."
    return VoiceExtraction(
        intents=intents,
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


async def interpret_utterance(
    db: Session,
    request: VoiceInterpretRequest,
    settings: Settings,
    *,
    provider=None,
) -> VoiceInterpretation:
    """Interpret and retrieve context only. This function never writes to the DB."""
    source = "local_rules"
    message = "Local rule-based interpretation is in use; this is not a live AI response."
    extraction = None
    if provider is None and provider_is_configured(settings):
        provider = OpenAIResponsesProvider(settings)
    if provider is not None:
        try:
            extraction = await provider.extract(request.text, request.context.previous_text if request.context else None)
            source = "live_ai"
            message = "Interpreted by the configured AI provider. Review extracted details before continuing."
        except ProviderFailure as exc:
            if not settings.ai_fallback_enabled:
                raise HTTPException(status_code=503, detail={"code": "ai_provider_unavailable", "message": str(exc)}) from exc
            message = f"{exc} Local rule-based interpretation is shown instead; it is not a live AI response."
    elif settings.ai_provider.lower() == "openai" and settings.ai_fallback_enabled:
        message = "AI configuration is incomplete. Local rule-based interpretation is in use; this is not a live AI response."
    elif not settings.ai_fallback_enabled:
        raise HTTPException(status_code=503, detail={"code": "ai_provider_not_configured", "message": "AI is not configured and local interpretation is disabled."})
    if extraction is None:
        extraction = local_extract(request.text)

    computer_code = extraction.computer_code
    computers_query = select(Computer).options(joinedload(Computer.lab)).where(Computer.is_demo.is_(True))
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
            .where(Fault.computer_id == selected_computer.id, Fault.is_demo.is_(True), Fault.status.in_(("open", "in_progress", "escalated")))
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
    intents = set(extraction.intents)
    if selected_computer is None and not candidates and intents.intersection({"REPORT_FAULT", "LOG_REPAIR", "CHECK_PC_STATUS"}):
        missing.append("computer")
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
            .where(Fault.is_demo.is_(True), Fault.status == "resolved", Fault.computer_id != selected_computer.id)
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
    if selected_computer and "CHECK_PC_STATUS" in intents:
        latest = db.scalars(select(Diagnostic).where(Diagnostic.computer_id == selected_computer.id, Diagnostic.is_demo.is_(True)).order_by(Diagnostic.checked_at.desc(), Diagnostic.id.desc())).all()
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
        profiles = db.scalars(select(ExaminationProfile).where(ExaminationProfile.is_demo.is_(True), ExaminationProfile.is_active.is_(True))).all()
        needle = extraction.exam_subject.lower()
        matches = [profile for profile in profiles if needle in profile.subject.lower() or needle in profile.name.lower()]
        if len(matches) == 1:
            profile = matches[0]
            labs = db.scalars(select(Laboratory).where(Laboratory.is_demo.is_(True)).order_by(Laboratory.name)).all()
            selected_lab = db.scalar(select(Laboratory).where(Laboratory.id == request.laboratory_id, Laboratory.is_demo.is_(True))) if request.laboratory_id else None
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
                profile_payload["message"] = "Computed from stored demonstration diagnostic records; this is not a live computer check."
            else:
                missing.append("laboratory")
                clarification = clarification or "Which laboratory should I assess? Please name one of the registered laboratories."
                profile_payload["laboratory_candidates"] = [{"id": lab.id, "name": lab.name} for lab in labs]
        elif not matches:
            missing.append("exam_profile")
            clarification = "I could not find that examination profile. Please choose a listed profile."

    return VoiceInterpretation(
        source=source,
        input_method=request.input_method,
        intents=list(extraction.intents),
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
        confirmation_required=True,
        provider_message=message,
    )
