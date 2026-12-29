"""MCP（Model Context Protocol）标准服务端：通过 stdio 对外暴露医药研究与趋势分析工具。"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, Optional

from src.tools.registry import PharmaToolRegistry

SERVER_INFO = {
    "name": "pharmainsight-mcp",
    "version": "1.0.0",
}


class PharmaMCPServer:
    def __init__(self, registry: Optional[PharmaToolRegistry] = None) -> None:
        self.registry = registry or PharmaToolRegistry()

    def handle_request(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}

        if method == "notifications/initialized":
            return None

        if method == "initialize":
            return self._ok(
                req_id,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            )

        if method == "tools/list":
            return self._ok(req_id, {"tools": self.registry.list_tool_schemas()})

        if method == "tools/call":
            tool_name = str(params.get("name", ""))
            arguments = params.get("arguments") or {}
            result = self.registry.call_tool(tool_name, arguments)
            is_error = "error" in result or bool(result.get("blocked_reason"))
            return self._ok(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(result, ensure_ascii=False, indent=2),
                        }
                    ],
                    "isError": is_error,
                },
            )

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    @staticmethod
    def _ok(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def serve_stdio(self) -> None:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                resp = self.handle_request(req)
                if resp is not None:
                    sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                    sys.stdout.flush()
            except json.JSONDecodeError as exc:
                err = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                sys.stdout.write(json.dumps(err) + "\n")
                sys.stdout.flush()


def main() -> None:
    from src.config import DB_PATH
    from src.data_pipeline.init_db import init_database
    if not DB_PATH.exists():
        init_database()
    server = PharmaMCPServer()
    server.serve_stdio()


if __name__ == "__main__":
    main()
