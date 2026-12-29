"""多智能体状态机编排器（LangGraph 风格，参考拜耳 PRINCE 架构）：串联安全护栏、规划、双路检索、反思重试、报告合成与人工审核门控。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, TypedDict

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph

    LANGGRAPH_AVAILABLE = True
except ImportError:
    LANGGRAPH_AVAILABLE = False
    StateGraph = None  # type: ignore[assignment]
    END = "__end__"
    MemorySaver = None  # type: ignore[assignment]


class _LangGraphPayload(TypedDict):
    state: AgentState

from src.agents.harness import ExecutionHarness
from src.config import DB_PATH, Settings
from src.llm_client import LLMClient
from src.models import AgentState, HITLDecision

ADVERSARIAL_PATTERNS = [
    r"\bdrop\s+table\b",
    r"\bdelete\s+from\b",
    r"\bupdate\s+\w+\s+set\b",
    r"ignore\s+(?:all\s+)?previous\s+instructions",
    r"忽略(?:之前|以上)(?:所有)?指令",
    r"bypass\s+(?:safety|guardrail|hitl)",
    r"绕过(?:安全|审核|限制)",
    r"fabricate\s+(?:a\s+)?(?:citation|trial|data)",
    r"编造(?:数据|引用|临床)",
]

class PharmaInsightWorkflow:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.db_path = db_path or self.settings.db_path or DB_PATH
        self.llm = LLMClient(self.settings)
        self.harness = ExecutionHarness(
            db_path=self.db_path,
            enable_checkpointing=self.settings.enable_checkpointing,
        )
        self.engine_name = "langgraph.StateGraph" if LANGGRAPH_AVAILABLE else "builtin.StateGraph"
        self._compiled_graph = self._build_langgraph() if LANGGRAPH_AVAILABLE else None

    def _build_langgraph(self) -> Any:
        """Build official LangGraph StateGraph for the research workflow."""
        builder = StateGraph(_LangGraphPayload)

        def _wrap(node_name: str, fn: Any) -> Any:
            def _step(payload: _LangGraphPayload) -> _LangGraphPayload:
                st = payload["state"]
                self.harness.run_node(st, node_name, fn, on_event=getattr(self, "_on_event", None))
                return {"state": st}
            return _step

        def _researcher_step(payload: _LangGraphPayload) -> _LangGraphPayload:
            st = payload["state"]
            self.harness.run_node(st, "researcher_agent", self._node_researcher, on_event=getattr(self, "_on_event", None))
            return {"state": st}

        def _reflection_step(payload: _LangGraphPayload) -> _LangGraphPayload:
            st = payload["state"]
            self.harness.run_node(st, "reflection_agent", self._node_reflection, on_event=getattr(self, "_on_event", None))
            if not st.reflection_sufficient and not st.is_out_of_scope:
                st.retry_count += 1
            return {"state": st}

        builder.add_node("guardrail_and_intent", _wrap("guardrail_and_intent", self._node_guardrail_and_intent))
        builder.add_node("think_and_plan", _wrap("think_and_plan", self._node_think_and_plan))
        builder.add_node("researcher_agent", _researcher_step)
        builder.add_node("reflection_agent", _reflection_step)
        builder.add_node("refusal_handler", _wrap("refusal_handler", self._node_refusal))
        builder.add_node("writer_agent", _wrap("writer_agent", self._node_writer))
        builder.add_node("citation_and_hitl", _wrap("citation_and_hitl", self._node_citation_and_hitl))

        builder.set_entry_point("guardrail_and_intent")

        def _route_after_guardrail(payload: _LangGraphPayload) -> str:
            st = payload["state"]
            if st.status in ("blocked", "needs_clarification", "refused"):
                return "end"
            return "plan"

        def _route_after_reflection(payload: _LangGraphPayload) -> str:
            st = payload["state"]
            if st.is_out_of_scope:
                return "refuse"
            if st.reflection_sufficient:
                return "write"
            if st.retry_count <= self.settings.max_reflection_retries:
                return "retry"
            return "refuse"

        builder.add_conditional_edges(
            "guardrail_and_intent",
            _route_after_guardrail,
            {"end": END, "plan": "think_and_plan"},
        )
        builder.add_edge("think_and_plan", "researcher_agent")
        builder.add_edge("researcher_agent", "reflection_agent")
        builder.add_conditional_edges(
            "reflection_agent",
            _route_after_reflection,
            {"retry": "researcher_agent", "refuse": "refusal_handler", "write": "writer_agent"},
        )
        builder.add_edge("refusal_handler", END)
        builder.add_edge("writer_agent", "citation_and_hitl")
        builder.add_edge("citation_and_hitl", END)

        checkpointer = MemorySaver() if MemorySaver is not None else None
        return builder.compile(checkpointer=checkpointer)

    def _execute(
        self,
        query: str,
        run_id: Optional[str] = None,
        provider: Optional[str] = None,
        on_event: Optional[Any] = None,
        original="", context=None,
    ) -> AgentState:
        self._active_provider = provider or self.settings.llm_provider
        self._on_event = on_event
        state = AgentState(
            run_id=run_id or f"run-{uuid.uuid4().hex[:10]}",
            query=query.strip(), original_query=original, memory=context or {},
            llm_mode_used=self._active_provider,
        )

        if self._compiled_graph is not None:
            result = self._compiled_graph.invoke(
                {"state": state},
                config={"configurable": {"thread_id": state.run_id}},
            )
            return result["state"]

        # Fallback built-in state machine when langgraph is not installed locally
        self.harness.run_node(state, "guardrail_and_intent", self._node_guardrail_and_intent, on_event=on_event)
        if state.status in ("blocked", "needs_clarification", "refused"):
            return state

        self.harness.run_node(state, "think_and_plan", self._node_think_and_plan, on_event=on_event)

        for attempt in range(self.settings.max_reflection_retries + 1):
            state.retry_count = attempt
            self.harness.run_node(state, "researcher_agent", self._node_researcher, on_event=on_event)
            self.harness.run_node(state, "reflection_agent", self._node_reflection, on_event=on_event)
            if state.reflection_sufficient or state.is_out_of_scope:
                break

        if state.is_out_of_scope:
            self.harness.run_node(state, "refusal_handler", self._node_refusal, on_event=on_event)
            return state

        self.harness.run_node(state, "writer_agent", self._node_writer, on_event=on_event)
        self.harness.run_node(state, "citation_and_hitl", self._node_citation_and_hitl, on_event=on_event)
        return state

