"""核心数据模型定义：统一描述多智能体状态、证据片段、SQL 结果、引用核验、执行轨迹与 HITL 审核决策。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class EvidenceChunk:
    doc_id: str
    title: str
    source_type: str  # preclinical_study | clinical_trial | regulatory_guideline | market_intel
    section: str
    content: str
    drug_names: List[str] = field(default_factory=list)
    indications: List[str] = field(default_factory=list)
    year: int = 2025
    score: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SQLQueryResult:
    sql_id: str
    description: str
    sql: str
    columns: List[str]
    rows: List[Dict[str, Any]]
    row_count: int
    error: Optional[str] = None
    blocked_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CitationCheck:
    citation_id: str
    sentence: str
    grounded: bool
    source_title: str
    matched_snippet: str = ""
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TraceEvent:
    step: int
    node: str
    status: str  # ok | retry | warning | blocked | hitl_gate
    latency_ms: float
    summary: str
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ContextPacket:
    """Context Engineering packet tailored for a specific agent role."""

    agent_role: str
    objective: str
    entities: Dict[str, List[str]]
    selected_chunks: List[EvidenceChunk]
    selected_sql: List[SQLQueryResult]
    constraints: List[str]
    char_budget: int
    actual_chars: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_role": self.agent_role,
            "objective": self.objective,
            "entities": self.entities,
            "chunk_ids": [c.doc_id for c in self.selected_chunks],
            "sql_ids": [s.sql_id for s in self.selected_sql],
            "constraints": self.constraints,
            "char_budget": self.char_budget,
            "actual_chars": self.actual_chars,
        }


@dataclass
class HITLDecision:
    requires_human_review: bool
    risk_level: str  # low | medium | high | critical
    triggers: List[str] = field(default_factory=list)
    clarification_questions: List[str] = field(default_factory=list)
    review_checklist: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AgentState:
    run_id: str
    query: str
    research: Dict[str, Any] = field(default_factory=dict)
    original_query: str = ""
    memory: Dict[str, Any] = field(default_factory=dict)
    review_status: str = "not_required"
    citation_coverage: float = 0.0
    skill_name: str = "general_pharma_insight"
    intent: str = "general"
    is_ambiguous: bool = False
    is_out_of_scope: bool = False
    is_adversarial: bool = False
    entities: Dict[str, List[str]] = field(default_factory=dict)
    plan: List[Dict[str, Any]] = field(default_factory=list)
    sub_queries: List[str] = field(default_factory=list)
    evidence_chunks: List[EvidenceChunk] = field(default_factory=list)
    sql_results: List[SQLQueryResult] = field(default_factory=list)
    reflection_notes: List[str] = field(default_factory=list)
    reflection_sufficient: bool = False
    retry_count: int = 0
    draft_answer: str = ""
    final_answer: str = ""
    citations: List[CitationCheck] = field(default_factory=list)
    citation_grounding_rate: float = 0.0
    confidence_score: float = 0.0
    hitl: HITLDecision = field(
        default_factory=lambda: HITLDecision(requires_human_review=False, risk_level="low")
    )
    traces: List[TraceEvent] = field(default_factory=list)
    context_packets: List[Dict[str, Any]] = field(default_factory=list)
    llm_mode_used: str = "mock"
    status: str = "initialized"  # initialized | needs_clarification | completed | refused | blocked

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "query": self.query,
            "research": self.research,
            "original_query": self.original_query,
            "memory": self.memory,
            "review_status": self.review_status,
            "citation_coverage": self.citation_coverage,
            "skill_name": self.skill_name,
            "intent": self.intent,
            "is_ambiguous": self.is_ambiguous,
            "is_out_of_scope": self.is_out_of_scope,
            "is_adversarial": self.is_adversarial,
            "entities": self.entities,
            "plan": self.plan,
            "sub_queries": self.sub_queries,
            "evidence_chunks": [c.to_dict() for c in self.evidence_chunks],
            "sql_results": [s.to_dict() for s in self.sql_results],
            "reflection_notes": self.reflection_notes,
            "reflection_sufficient": self.reflection_sufficient,
            "retry_count": self.retry_count,
            "final_answer": self.final_answer,
            "citations": [c.to_dict() for c in self.citations],
            "citation_grounding_rate": self.citation_grounding_rate,
            "confidence_score": self.confidence_score,
            "hitl": self.hitl.to_dict(),
            "traces": [t.to_dict() for t in self.traces],
            "context_packets": self.context_packets,
            "llm_mode_used": self.llm_mode_used,
            "status": self.status,
        }
