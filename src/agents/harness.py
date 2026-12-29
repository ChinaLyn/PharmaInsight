"""执行护栏与可观测性模块（参考拜耳 PRINCE 架构）：负责节点耗时追踪、状态持久化（SQLite）与异常兜底恢复。"""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypeVar

from src.config import DB_PATH
from src.models import AgentState, TraceEvent

T = TypeVar("T")


class ExecutionHarness:
    def __init__(self, db_path: Path = DB_PATH, enable_checkpointing: bool = True) -> None:
        self.db_path = db_path
        self.enable_checkpointing = enable_checkpointing
        self._ensure_checkpoint_table()

    def _ensure_checkpoint_table(self) -> None:
        if not self.enable_checkpointing:
            return
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_checkpoints (
                run_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                query TEXT NOT NULL,
                status TEXT NOT NULL,
                state_json TEXT NOT NULL
            )
            """
        )
        conn.commit()
        conn.close()

    def run_node(
        self,
        state: AgentState,
        node_name: str,
        fn: Callable[[AgentState], Dict[str, Any]],
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> None:
        """Execute a workflow node with timing, trace capture, SSE callback, and checkpointing."""
        t0 = time.perf_counter()
        step_num = len(state.traces) + 1
        if on_event:
            on_event("node_start", {"step": step_num, "node": node_name})
        try:
            meta = fn(state) or {}
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            event = TraceEvent(
                step=step_num,
                node=node_name,
                status=str(meta.get("status", "ok")),
                latency_ms=latency_ms,
                summary=str(meta.get("summary", f"{node_name} completed")),
                details={k: v for k, v in meta.items() if k not in ("status", "summary")},
            )
            state.traces.append(event)
            if on_event:
                on_event("node_done", event.to_dict())
        except Exception as exc:  # pragma: no cover - defensive harness fallback
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            event = TraceEvent(
                step=step_num,
                node=node_name,
                status="warning",
                latency_ms=latency_ms,
                summary=f"Recovered from error in {node_name}: {exc}",
                details={"error": str(exc)},
            )
            state.traces.append(event)
            if on_event:
                on_event("node_done", event.to_dict())
        self.save_checkpoint(state)

    def save_checkpoint(self, state: AgentState) -> None:
        if not self.enable_checkpointing:
            return
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            """
            INSERT INTO agent_checkpoints (run_id, created_at, query, status, state_json)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status=excluded.status,
                state_json=excluded.state_json
            """,
            (
                state.run_id,
                datetime.now(timezone.utc).isoformat(),
                state.query,
                state.status,
                json.dumps(state.to_dict(), ensure_ascii=False),
            ),
        )
        conn.commit()
        conn.close()

    def list_recent_runs(self, limit: int = 10) -> List[Dict[str, Any]]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT run_id, created_at, query, status, json_extract(state_json,'$.review_status') AS review_status FROM agent_checkpoints WHERE run_id LIKE 'run-%' AND json_extract(state_json,'$.research.scope.target') IS NOT NULL AND status='completed' ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def load_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT state_json FROM agent_checkpoints WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        conn.close()
        if not row:
            return None
        return json.loads(row["state_json"])
