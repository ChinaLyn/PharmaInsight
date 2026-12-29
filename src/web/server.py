"""零重型依赖的轻量 HTTP 服务端：提供 Web 控制台页面、健康检查、SSE 流式洞察、任务审核流与 MCP 工具列表接口。"""

from __future__ import annotations

import json
import secrets
from src.web.reports import Reports, ANALYST, LEAD, Conflict, require
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

from src.agents.research import ResearchMemory as Memory
from src.agents.research import ResearchWorkflow as PharmaInsightWorkflow
from src.models import AgentState
from src.data_pipeline.sync_research import DISEASES
from src.config import DB_PATH, EVAL_DIR, Settings
from src.data_pipeline.init_db import init_database
from src.tools.registry import PharmaToolRegistry

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_server(host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    if not DB_PATH.exists():
        init_database()

    settings = Settings.from_env()
    workflow = PharmaInsightWorkflow(settings=settings)
    registry = PharmaToolRegistry(db_path=workflow.db_path)

    reports = Reports(workflow.db_path)
    identities = {secrets.token_urlsafe(32): role for role in (ANALYST, LEAD)}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(
            self, payload: Dict[str, Any], status: int = HTTPStatus.OK
        ) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html_path: Path) -> None:
            content = html_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def identity(self):
            token = self.headers.get("X-Demo-Session", "")
            if token not in identities:
                raise PermissionError("请选择演示角色或刷新页面")
            return identities[token]

        def do_GET(self):
            try:
                self._get()
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, 403)
            except (KeyError, ValueError, TypeError) as exc:
                self._send_json({"error": str(exc)}, 400)

        def _get(self):
            if self.path in ("/", "/index.html"):
                self._send_html(STATIC_DIR / "index.html")
                return
            if self.path == "/api/overview":
                from dataclasses import replace

                preview = PharmaInsightWorkflow(
                    settings=replace(settings, enable_checkpointing=False)
                )
                self._send_json(
                    preview.run(
                        "HER2 非小细胞肺癌近五年研发趋势与主要申办方",
                        provider="mock",
                        run_id="overview",
                    ).to_dict()
                )
                return
            if self.path == "/api/health":
                self._send_json(
                    {
                        "status": "ok",
                        "engine": workflow.engine_name,
                        "default_provider": settings.llm_provider,
                        "providers": workflow.llm.available_providers(),
                        "db_path": str(workflow.db_path),
                    }
                )
                return
            if self.path == "/api/tasks":
                return self._send_json({"tasks": reports.queue(self.identity())})
            if self.path.startswith("/api/tasks/"):
                parts = self.path.split("/")
                version = int(parts[4]) if len(parts) == 5 else None
                return self._send_json(reports.load(self.identity(), parts[3], version))
            if self.path == "/api/tools":
                self._send_json({"tools": registry.list_tool_schemas()})
                return
            if self.path == "/api/eval":
                eval_file = EVAL_DIR / "results" / "eval_results.json"
                if eval_file.exists():
                    self._send_json(json.loads(eval_file.read_text(encoding="utf-8")))
                else:
                    from evals.run_eval import run_evaluation

                    self._send_json(run_evaluation())
                return
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def _preview(self, payload):
            query = payload["query"].strip()
            if not query or len(query) > 1000:
                raise ValueError("请用 1 到 1000 个字符描述调研问题")
            parent = payload.get("parent")
            prior = (
                reports.context(ANALYST, parent)
                if parent
                else (
                    Memory(workflow.db_path).read(ANALYST, payload["session"])[0]
                    if payload.get("session")
                    else {}
                )
            )
            st = AgentState(run_id="preview", query=query, memory={"prior": prior})
            workflow._node_guardrail_and_intent(st)
            scope = st.research.get("scope")
            if not scope:
                return dict(
                    message=st.final_answer, choices=st.research.get("choices", [])
                )
            if parent and any(scope[k] != prior[k] for k in ("target", "disease")):
                raise ValueError("补查不可更换靶点或疾病，请新建调研。")
            route = workflow._node_think_and_plan(st)
            return dict(
                scope=scope,
                plan=st.plan,
                online=route["online"],
                disease=DISEASES[scope["disease"]],
            )

        def _query(self, query, payload, callback=None):
            role = self.identity()
            require(role, ANALYST)
            parent = payload.get("parent")
            scope = reports.context(role, parent) if parent else None
            if "confirmed" in payload:
                if self._preview(payload).get("scope") != payload["confirmed"]:
                    raise ValueError("研究范围已变化，请重新确认。")
            if not query.strip():
                raise ValueError("请输入调研问题")
            state = PharmaInsightWorkflow(settings=settings).run(
                query,
                provider=payload.get("provider"),
                on_event=callback,
                owner=ANALYST,
                session=None if parent else payload.get("session"),
                base_scope=scope,
            )
            return (
                reports.create(role, state, parent)
                if state.status == "completed"
                else state.to_dict()
            )

        def do_POST(self):
            try:
                if self.path == "/api/role":
                    data = json.loads(
                        self.rfile.read(int(self.headers.get("Content-Length", "0")))
                    )
                    for token, role in identities.items():
                        if role == data.get("role"):
                            return self._send_json({"token": token, "role": role})
                    raise ValueError("角色无效")
                self.identity()
                self._post()
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, 403)
            except Conflict as exc:
                self._send_json({"error": str(exc)}, 409)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                self._send_json({"error": str(exc)}, 400)

        def _post(self):
            if self.path in ("/api/tasks/action", "/api/memory/clear"):
                data = json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                )
                if self.path == "/api/tasks/action":
                    return self._send_json(reports.act(self.identity(), data))
                require(self.identity(), ANALYST)
                Memory(workflow.db_path).clear(ANALYST, data.get("session"))
                return self._send_json({"ok": True})
            require(self.identity(), ANALYST)
            if self.path == "/api/plan":
                data = json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                )
                return self._send_json(self._preview(data))
            if self.path == "/api/eval/run":
                try:
                    from evals.run_eval import run_evaluation

                    self._send_json(run_evaluation())
                except Exception as exc:
                    self._send_json(
                        {"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR
                    )
                return
            if self.path == "/api/query/stream":
                self._handle_sse_query()
                return
            if self.path != "/api/query":
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            payload = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
            )
            self._send_json(self._query(str(payload.get("query", "")), payload))

        def _handle_sse_query(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw) if raw else {}
            query = str(payload.get("query", "")).strip()
            if not query:
                self._send_json(
                    {"error": "Missing 'query' field"}, HTTPStatus.BAD_REQUEST
                )
                return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()

            def emit(event_name: str, data: Dict[str, Any]) -> None:
                chunk = f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode(
                    "utf-8"
                )
                self.wfile.write(chunk)
                self.wfile.flush()

            try:
                state = self._query(query, payload, emit)
                emit("final", state)
            except Exception as exc:
                emit("error", {"error": str(exc)})

    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    settings = Settings.from_env()
    server = create_server(settings.web_host, settings.web_port)
    print(
        f"PharmaInsight Web Demo running at http://{settings.web_host}:{settings.web_port}"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
