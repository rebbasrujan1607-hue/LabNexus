"""Read-only, evidence-grounded troubleshooting response contracts."""
from pydantic import BaseModel, Field


class GuidanceStep(BaseModel):
    title: str
    instructions: str
    environment: str | None = None
    command: str | None = None
    admin_required: bool = False
    expected: str
    otherwise: str


class GuidanceComputer(BaseModel):
    id: int
    pc_code: str
    lab_name: str
    is_demo: bool


class GuidanceObservation(BaseModel):
    check_name: str
    result: str
    checked_at: str
    freshness: str
    measured_value: float | None = None


class GuidanceStatus(BaseModel):
    computer: GuidanceComputer
    connection: str | None
    health: str | None
    last_heartbeat: str | None
    latest_observation: str | None
    observations: list[GuidanceObservation]
    missing_checks: list[str] = Field(default_factory=list)
    open_issues: list["GuidanceMatch"] = Field(default_factory=list)


class GuidanceMatch(BaseModel):
    computer: GuidanceComputer
    source: str
    record_id: int
    description: str
    timestamp: str | None
    status: str


class GuidanceSolution(BaseModel):
    id: int
    repair_id: int
    fault_id: int
    computer: GuidanceComputer
    problem: str
    solution: str
    verified_at: str
    relevance: str


class VoiceGuidance(BaseModel):
    request_types: list[str]
    application: str | None = None
    reported_problem: str | None = None
    computer: GuidanceComputer | None = None
    candidates: list[GuidanceComputer] = Field(default_factory=list)
    status: GuidanceStatus | None = None
    status_scope: str | None = None
    requested_checks: list[str] = Field(default_factory=list)
    similar_search_available: bool = False
    diagnostic_findings: list[GuidanceObservation] = Field(default_factory=list)
    readiness: dict | None = None
    possible_causes: list[str] = Field(default_factory=list)
    steps: list[GuidanceStep] = Field(default_factory=list)
    troubleshooting_source: str = "local_rules"
    troubleshooting_notice: str | None = None
    assistant_answer: str | None = None
    answer_source: str | None = None
    current: list[GuidanceMatch] = Field(default_factory=list)
    historical: list[GuidanceMatch] = Field(default_factory=list)
    solutions: list[GuidanceSolution] = Field(default_factory=list)
    current_computers: int = 0
    historical_computers: int = 0
    limitations: list[str] = Field(default_factory=list)
    record_action_requested: bool = False
