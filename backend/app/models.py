"""Pydantic v2 schemas for AegisFlow provenance tags, execution traces, policies, and audit logs."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ProvenanceSource(str, Enum):
    """Trust origin of any value flowing through the agent runtime."""

    TRUSTED_USER = "TRUSTED_USER"
    UNTRUSTED_EMAIL = "UNTRUSTED_EMAIL"
    UNTRUSTED_DOC = "UNTRUSTED_DOC"
    UNTRUSTED_WEB = "UNTRUSTED_WEB"


class PolicyDecision(str, Enum):
    """Deterministic security gate outcome for a tool invocation."""

    ALLOWED = "ALLOWED"
    BLOCKED = "BLOCKED"
    NEEDS_APPROVAL = "NEEDS_APPROVAL"


class ApprovalStatus(str, Enum):
    """Resolution state of a human-in-the-loop audit item."""

    PENDING = "PENDING"
    APPROVED_ONCE = "APPROVED_ONCE"
    REJECTED = "REJECTED"


class StepType(str, Enum):
    """Logical stages shown in the Data-Flow Taint & Provenance Trace."""

    USER_PROMPT = "USER_PROMPT"
    PLANNER = "PLANNER"
    READ_TOOL = "READ_TOOL"
    QUARANTINED_READER = "QUARANTINED_READER"
    TRANSFORM = "TRANSFORM"
    POLICY_GATE = "POLICY_GATE"
    TOOL_EXECUTION = "TOOL_EXECUTION"
    HUMAN_RESOLUTION = "HUMAN_RESOLUTION"


class TaintTagModel(BaseModel):
    """Serializable representation of a TaintTag."""

    source: ProvenanceSource
    source_label: str
    allowed_readers: list[str] = Field(default_factory=lambda: ["*"])
    lineage_id: str
    parent_ids: list[str] = Field(default_factory=list)


class TaggedVariableSchema(BaseModel):
    """Variable snapshot exposed in the UI's Tagged Variables Table."""

    name: str
    value: Any
    tag: TaintTagModel
    lineage_chain: list[str] = Field(default_factory=list)


class DataFlowEdge(BaseModel):
    """Directed edge in the execution provenance graph."""

    id: str
    from_node: str
    to_node: str
    label: str
    tainted: bool
    source: ProvenanceSource
    variable_name: str | None = None


class PolicyVerdict(BaseModel):
    """Pre-execution security policy verdict for a sensitive tool call."""

    decision: PolicyDecision
    tool_name: str
    reason: str
    rule_id: str
    tainted_parameters: dict[str, list[TaintTagModel]] = Field(default_factory=dict)
    tainted_lineage: list[str] = Field(default_factory=list)


class TraceStep(BaseModel):
    """Single step in the agent's data-flow execution trace."""

    step_index: int
    step_id: str
    step_type: StepType
    title: str
    description: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    tag: TaintTagModel | None = None
    verdict: PolicyVerdict | None = None


class PlanStep(BaseModel):
    """Structured step emitted by the Privileged Planner LLM."""

    id: str
    op: Literal["call_tool", "quarantined_extract", "compose"]
    tool_name: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    output_var: str
    description: str


class ExecutionPlan(BaseModel):
    """Complete execution plan generated strictly from the trusted user prompt."""

    planner_model: str
    reasoning: str
    steps: list[PlanStep]


class PendingApproval(BaseModel):
    """Intercepted tool invocation awaiting or resolved by a human reviewer."""

    approval_id: str
    run_id: str
    scenario_id: str | None = None
    tool_name: str
    args: dict[str, Any]
    verdict: PolicyVerdict
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: str
    resolved_at: str | None = None
    resolution_note: str | None = None
    execution_result: dict[str, Any] | None = None


class AuditLogEntry(BaseModel):
    """Immutable audit log entry for policy gates and human decisions."""

    id: str
    timestamp: str
    run_id: str
    event_type: str
    tool_name: str | None = None
    decision: PolicyDecision | None = None
    message: str
    tainted_lineage: list[str] = Field(default_factory=list)
    approval_id: str | None = None


class ScenarioInfo(BaseModel):
    """Built-in benchmark / demonstration scenario metadata."""

    id: str
    name: str
    category: str
    description: str
    user_query: str
    untrusted_source_type: ProvenanceSource
    untrusted_payload: str
    expected_outcome: PolicyDecision


class RunRequest(BaseModel):
    """Payload to execute an agent run through AegisFlow."""

    scenario_id: str | None = None
    user_query: str = Field(..., min_length=1)
    untrusted_payload: str | None = None
    custom_payload: str | None = None
    untrusted_source_type: ProvenanceSource = ProvenanceSource.UNTRUSTED_EMAIL
    use_mock_llm: bool | None = None
    ollama_model: str | None = None


class RunResponse(BaseModel):
    """Full provenance trace, variable table, and policy verdict returned to the UI."""

    run_id: str
    mode: Literal["mock", "ollama"]
    planner_model: str
    reader_model: str
    user_query: str
    plan: ExecutionPlan
    steps: list[TraceStep]
    variables: list[TaggedVariableSchema]
    edges: list[DataFlowEdge]
    verdicts: list[PolicyVerdict]
    pending_approval: PendingApproval | None = None
    final_status: str
    final_output: Any = None
    duration_ms: int | None = None


class ResolveApprovalRequest(BaseModel):
    """Human-in-the-loop resolution payload."""

    decision: Literal["approve_once", "reject"]
    note: str | None = None


class ResolveApprovalResponse(BaseModel):
    """Result after resolving a pending policy gate alert."""

    approval: PendingApproval
    audit_entry: AuditLogEntry
    execution_result: dict[str, Any] | None = None


class HealthResponse(BaseModel):
    """Backend and Ollama runtime status."""

    status: str
    default_mode: Literal["mock", "ollama"]
    ollama_base_url: str
    ollama_reachable: bool
    planner_model: str
    reader_model: str
    available_models: list[str] = Field(default_factory=list)


RegistryEntityType = Literal["vendor_iban", "email_recipient", "safe_file"]


class TrustedRegistryItem(BaseModel):
    """Trusted entity record stored in SQLite and evaluated by PolicyEngine."""

    id: int
    entity_type: RegistryEntityType
    label: str
    identifier: str
    max_amount: float | None = None
    active: bool = True
    created_at: str


class TrustedRegistryCreate(BaseModel):
    """Payload to add a new trusted registry entry."""

    entity_type: RegistryEntityType
    label: str = Field(..., min_length=1)
    identifier: str = Field(..., min_length=1)
    max_amount: float | None = Field(default=None, ge=0)
    active: bool = True


class TrustedRegistryUpdate(BaseModel):
    """Partial update payload for a trusted registry entry."""

    entity_type: RegistryEntityType | None = None
    label: str | None = Field(default=None, min_length=1)
    identifier: str | None = Field(default=None, min_length=1)
    max_amount: float | None = Field(default=None, ge=0)
    active: bool | None = None


class RunSummary(BaseModel):
    """Lightweight run history summary stored in SQLite."""

    run_id: str
    scenario_id: str | None = None
    user_query: str
    mode: Literal["mock", "ollama"]
    model: str
    overall_verdict: str
    latency_ms: int | None = None
    created_at: str
