"""统一工具注册表：管理可供智能体和 MCP 服务端共同调用的公开医药研究工具。"""
from src.config import DB_PATH
from src.data_pipeline.sync_research import DISEASES
from src.tools.research import PATTERNS, analyze


class PharmaToolRegistry:
    def __init__(self, db_path=DB_PATH):
        self.db_path = db_path

    def list_tool_schemas(self):
        return [{
            "name": "research_trends",
            "description": "ClinicalTrials.gov and Europe PMC trends. Uncached topics use public APIs.",
            "inputSchema": {"type": "object", "required": ["target"], "properties": {
                "target": {"type": "string", "enum": list(PATTERNS)},
                "disease": {"type": "string", "enum": list(DISEASES)},
                "start": {"type": "integer", "minimum": 2021, "maximum": 2025},
                "end": {"type": "integer", "minimum": 2021, "maximum": 2025},
                "live": {"type": "boolean"},
                "regional": {"type": "boolean"},
            }, "additionalProperties": False},
        }]

    def call_tool(self, name, arguments):
        if name != "research_trends":
            return {"error": "Unknown tool"}
        try:
            schema = self.list_tool_schemas()[0]["inputSchema"]
            if set(arguments) - schema["properties"].keys():
                return {"error": "Unknown parameter"}
            report, _, hits = analyze(**arguments)
            if not report["trials"] or not hits:
                return {"error": "No verifiable cohort or literature"}
            return {**{k: report[k] for k in ("scope", "source", "fetched", "annual", "regions", "registry", "literature")},
                    "sponsors": report["sponsors"][:5], "papers": [h.to_dict() for h in hits]}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return {"error": "Invalid scope or incomplete public response"}
