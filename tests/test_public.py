"""公开研究集成边界测试：仅使用公开记录与隔离的临时存储验证端到端流程。"""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.agents.research import ResearchWorkflow, parse_scope
from src.data_pipeline.init_db import init_database
from src.tools.registry import PharmaToolRegistry
from src.tools.research import snapshot


class PublicResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "workspace.db"
        init_database(self.db)
        self.app = ResearchWorkflow(db_path=self.db)

    def ask(self, q, session="demo"):
        return self.app.run(q, session=session, owner="test", provider="mock")

    def test_clean_storage(self):
        self.ask("HER2 近三年")
        init_database(self.db)
        with sqlite3.connect(self.db) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(tables, {"agent_checkpoints", "research_memory"})
            self.assertEqual(db.execute("SELECT count(*) FROM agent_checkpoints").fetchone()[0], 1)

    def test_public_tools_only(self):
        reg = PharmaToolRegistry(self.db)
        self.assertEqual([x["name"] for x in reg.list_tool_schemas()], ["research_trends"])
        self.assertIn("error", reg.call_tool("query_clinical_sql", {}))

    @patch("src.tools.research.live_topic", side_effect=OSError)
    def test_no_fallback(self, fetch):
        state = self.ask("全球肺癌领域 ALK 近三年研发趋势")
        fetch.assert_called_once_with("ALK", "lung cancer", 2023, 2025)
        self.assertEqual(state.status, "refused")
        self.assertIn("接口", state.final_answer)
        self.assertNotIn("total", state.research)

    @patch("src.tools.research.live_topic")
    def test_explicit_live(self, fetch):
        fetch.return_value = snapshot()
        self.assertEqual(self.ask("HER2 趋势").research["source"], "snapshot")
        fetch.assert_not_called()
        self.assertEqual(self.ask("联网查 HER2 近三年").research["source"], "live")
        fetch.assert_called_once_with("HER2", "NSCLC", 2023, 2025)
        self.assertEqual(self.ask("只看 II 期").research["source"], "live")

    @patch("src.tools.research.live_topic")
    def test_no_network_when_offline(self, fetch):
        for query in ("离线查 ALK", "离线 HER2 乳腺癌", "非小细胞肺癌与胃癌 HER2 对比"):
            self.assertEqual(self.ask(query).status, "refused")
        fetch.assert_not_called()

    def test_scope(self):
        first = parse_scope("ROS1 非小细胞肺癌近三年", {})
        self.assertEqual(first["target"], "ROS1")
        self.assertEqual(first["disease"], "NSCLC")
        second = parse_scope("改成乳腺癌", first)
        self.assertEqual(second["disease"], "breast cancer")
        self.assertEqual(second["start"], 2023)
        self.assertEqual(parse_scope("只看 II 期", second)["disease"], "breast cancer")

    def test_session_expiry(self):
        self.ask("EGFR 近三年")
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE research_memory SET updated=0")
        self.assertEqual(self.ask("只看 II 期").status, "needs_clarification")

    def test_rejected_history(self):
        state = self.ask("EGFR 近三年")
        from src.web.reports import Reports
        db = Reports(self.db)
        draft = db.create("analyst", state)["work"]
        sub = db.act("analyst", dict(draft, action="submit", text="核对"))["work"]
        db.act("lead", dict(sub, action="return", text="核对分期"))
        with self.assertRaises(ValueError):
            db.act("lead", dict(sub, action="approve", text="确认", checked=[0, 1, 2]))
        self.assertEqual(db.load("analyst", draft["task"])["review_status"], "returned")

    @patch("src.tools.research.live_topic", side_effect=ValueError)
    def test_comparison_incomplete(self, fetch):
        self.assertEqual(self.ask("对比 ALK 与 EGFR").status, "refused")
        self.assertTrue(fetch.called)
