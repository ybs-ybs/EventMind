"""Shared Python types for the one-week planning pipeline owned by BE-1."""

from typing import Literal, Mapping, NotRequired, Protocol, TypedDict, TypeVar

Severity = Literal["UNKNOWN", "LOW", "MEDIUM", "HIGH"]
Stage = Literal["EVENT_ANALYSIS", "IMPACT_ANALYSIS", "RESOURCE_SCHEDULING", "DYNAMIC_PLANNING"]
RunStatus = Literal["OK", "TIMEOUT", "INVALID_OUTPUT", "RULES_MISMATCH", "PROVIDER_ERROR"]
ExclusionReason = Literal["UNAVAILABLE", "OCCUPIED", "CAPACITY_TOO_SMALL"]


class IncidentInput(TypedDict):
    incident_id: str
    venue_id: str
    description: str
    occurred_at: str


class Plan(TypedDict):
    activity_id: str
    plan_version_id: str
    venue_id: str
    start_at: str
    end_at: str
    expected_attendees: int


class Venue(TypedDict):
    venue_id: str
    name: str
    capacity: int
    available: bool


class Reservation(TypedDict):
    activity_id: str
    venue_id: str
    start_at: str
    end_at: str


class EquipmentNeed(TypedDict):
    kind: str
    count: int


class Requirements(TypedDict):
    version: int
    effective_at: str | None
    staff_count: int
    equipment: list[EquipmentNeed]


class StaffChoice(TypedDict):
    staff_id: str
    version: int


class StaffOption(StaffChoice):
    preferred: bool
    assigned: bool
    reason: str | None


class EquipmentChoice(TypedDict):
    equipment_id: str
    version: int
    kind: str
    name: str


class EquipmentOption(EquipmentChoice):
    venue_id: str | None
    effective_at: str
    available: bool
    assigned: bool
    busy: bool


class StaffExclusion(TypedDict):
    staff_id: str
    reason: str


class EquipmentExclusion(TypedDict):
    equipment_id: str
    reason: str


class ResourcePool(TypedDict):
    requirements: Requirements
    staff: list[StaffOption]
    equipment: list[EquipmentOption]


class Allocation(TypedDict):
    requirements_version: int
    staff: list[StaffChoice]
    equipment: list[EquipmentChoice]
    excluded_staff: list[StaffExclusion]
    excluded_equipment: list[EquipmentExclusion]
    shortages: list[str]


class PlanningSnapshot(TypedDict):
    resources: NotRequired[ResourcePool]
    plan: Plan
    resource_snapshot_id: str
    rule_version_id: str
    venues: list[Venue]
    reservations: list[Reservation]


class EventInput(TypedDict):
    incident: IncidentInput
    plan: Plan


class EventFacts(TypedDict):
    venue_name: str
    affected_sessions: list[str]
    crowd_estimate: int


class EventOutput(TypedDict):
    severity: Severity
    risk_tags: list[str]
    facts: EventFacts
    confidence: float


class ImpactInput(TypedDict):
    incident: IncidentInput
    snapshot: PlanningSnapshot


class AffectedActivity(TypedDict):
    activity_id: str
    relation: str
    reason: str


class NotificationTarget(TypedDict):
    role: Literal["VENUE_MANAGER", "COMMANDER", "STAFF", "PARTICIPANT"]
    count: int


class ImpactOutput(TypedDict):
    affected_activities: list[AffectedActivity]
    notification_targets: list[NotificationTarget]


class ScheduleInput(TypedDict):
    snapshot: PlanningSnapshot
    exclude_venue_id: str


class VenueEvidence(TypedDict):
    allocation: NotRequired[Allocation]
    venue_id: str
    rank: int
    feasible: bool
    exclusion_reason: NotRequired[ExclusionReason]


class ScheduleOutput(TypedDict):
    candidates: list[VenueEvidence]
    no_solution: bool
    searched_venue_ids: list[str]


class Exclusion(TypedDict):
    venue_id: str
    reason: ExclusionReason
    message: str


class Proposal(TypedDict):
    to_venue_id: str
    start_at: str
    end_at: str


class PlanInput(TypedDict):
    snapshot: PlanningSnapshot
    selected_venue_id: str
    exclusions: list[Exclusion]


class PlanOutput(TypedDict):
    proposal: Proposal
    rationale: str
    assumptions: list[str]


class AgentContext(TypedDict):
    job_id: str
    model_output: Mapping[str, object] | None


Output = EventOutput | ImpactOutput | ScheduleOutput | PlanOutput


class StageResult(TypedDict):
    stage: Stage
    status: Literal["OK", "DEGRADED", "FAILED"]
    output: Output | None
    run_id: str
    error_code: str | None


class AgentRun(TypedDict):
    run_id: str
    job_id: str
    stage: Stage
    provider: str
    model: str
    prompt_version: str
    status: RunStatus
    latency_ms: int
    tokens_in: int | None
    tokens_out: int | None
    error_code: str | None
    started_at: str
    finished_at: str


InputT = TypeVar("InputT", contravariant=True)
OutputT = TypeVar("OutputT", covariant=True)


class Agent(Protocol[InputT, OutputT]):
    def __call__(self, payload: InputT, ctx: AgentContext, /) -> OutputT: ...


EventAgent = Agent[EventInput, EventOutput]
ImpactAgent = Agent[ImpactInput, ImpactOutput]
ScheduleAgent = Agent[ScheduleInput, ScheduleOutput]
PlanAgent = Agent[PlanInput, PlanOutput]
