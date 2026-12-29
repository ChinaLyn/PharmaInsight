"""上下文工程模块（参考拜耳 PRINCE 架构）：按智能体角色筛选、去重并控制上下文预算，避免信息过载。"""

from __future__ import annotations

import json
from typing import Dict, List

from src.models import ContextPacket, EvidenceChunk, SQLQueryResult


def build_context_packet(
    agent_role: str,
    objective: str,
    entities: Dict[str, List[str]],
    chunks: List[EvidenceChunk],
    sql_results: List[SQLQueryResult],
    constraints: List[str],
    char_budget: int = 6000,
) -> ContextPacket:
    """Select and budget evidence chunks and SQL results for a target agent."""
    # Deduplicate chunks by doc_id keeping highest score
    best_chunks: Dict[str, EvidenceChunk] = {}
    for ch in chunks:
        if ch.doc_id not in best_chunks or ch.score > best_chunks[ch.doc_id].score:
            best_chunks[ch.doc_id] = ch

    ordered_chunks = sorted(best_chunks.values(), key=lambda c: c.score, reverse=True)

    selected_chunks: List[EvidenceChunk] = []
    selected_sql: List[SQLQueryResult] = []
    used_chars = 0

    # Reserve up to 35% of budget for structured SQL results first (high signal density)
    sql_budget = int(char_budget * 0.35)
    for sql_res in sql_results:
        if sql_res.error or sql_res.blocked_reason or sql_res.row_count == 0:
            continue
        blob = json.dumps(sql_res.rows, ensure_ascii=False)
        if used_chars + len(blob) <= sql_budget or not selected_sql:
            selected_sql.append(sql_res)
            used_chars += len(blob)

    # Fill remaining budget with highest-ranked unstructured chunks
    for ch in ordered_chunks:
        chunk_len = len(ch.title) + len(ch.content)
        if used_chars + chunk_len <= char_budget or not selected_chunks:
            selected_chunks.append(ch)
            used_chars += chunk_len

    return ContextPacket(
        agent_role=agent_role,
        objective=objective,
        entities=entities,
        selected_chunks=selected_chunks,
        selected_sql=selected_sql,
        constraints=constraints,
        char_budget=char_budget,
        actual_chars=used_chars,
    )


def render_context_for_llm(packet: ContextPacket) -> str:
    """Serialize a ContextPacket into a clean prompt block with explicit citation IDs."""
    lines: List[str] = [
        f"### Context Packet for {packet.agent_role}",
        f"Objective: {packet.objective}",
        f"Extracted Entities: {json.dumps(packet.entities, ensure_ascii=False)}",
        "",
        "#### Retrieved Unstructured Documents (cite as [DOC-...]):",
    ]
    if not packet.selected_chunks:
        lines.append("- (No relevant documents retrieved)")
    for ch in packet.selected_chunks:
        lines.append(
            f"- [{ch.doc_id}] ({ch.source_type}, {ch.year}, score={ch.score}) {ch.title}\n"
            f"  Content: {ch.content}"
        )

    lines.append("")
    lines.append("#### Structured SQL Evidence (cite as [SQL-...]):")
    if not packet.selected_sql:
        lines.append("- (No structured SQL rows returned)")
    for s in packet.selected_sql:
        lines.append(
            f"- [{s.sql_id}] {s.description}\n"
            f"  SQL: {s.sql}\n"
            f"  Rows ({s.row_count}): {json.dumps(s.rows, ensure_ascii=False)}"
        )

    lines.append("")
    lines.append("#### Constraints:")
    for c in packet.constraints:
        lines.append(f"- {c}")

    return "\n".join(lines)
