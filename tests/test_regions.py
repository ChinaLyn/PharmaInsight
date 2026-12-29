"""地区参与统计测试：验证国家字段标准化、缺失值处理、地区分母计算与证据输出。"""
import unittest

from src.data_pipeline.sync_research import site_fields
from src.tools.regions import classify, summarize
from src.tools.research import analyze
from src.agents.research import parse_scope, regional_question


class RegionalTests(unittest.TestCase):
    def test_duplicated_sites(self):
        sites = [{"country": "China", "city": "Beijing"}] * 3
        row = site_fields({"contactsLocationsModule": {"locations": sites}})
        g = summarize([dict(row, posted="2024", sponsor="A", phase="2")], [2023, 2024])
        self.assertEqual(g["cities"], [("Beijing", 1)])
        self.assertEqual(g["china"], 1)
        self.assertIsNone(g["annual"][0]["share_pct"])

    def test_unknown_locations(self):
        self.assertEqual(classify(site_fields({})), "unknown")
        self.assertEqual(classify(dict(countries=["France"], incomplete=True)), "unknown")
        self.assertEqual(classify(dict(countries=["China"], incomplete=True)), "partial_china")
        self.assertEqual(classify(dict(countries=["Hong Kong"])), "outside")
        self.assertEqual(classify(dict(countries=["China", "Japan"])), "joint")

    def test_registered_sites(self):
        r, sql, _ = analyze("KRAS", 2023, regional=True)
        groups = r["regions"]
        self.assertEqual(groups["china_only"], 12)
        self.assertEqual(groups["share_pct"], 33.3)
        self.assertEqual(sql[-1].rows[0]["china"], 23)
        self.assertEqual(dict(groups["cities"])["Beijing"], 16)
        self.assertEqual(sum(groups["phases"].values()), groups["china"])
        record = next(t for t in r["trials"] if t["nct"] == "NCT07252739")
        self.assertEqual(record["group"], "joint")
        self.assertIn("China", record["countries"])

    def test_china_detail_preserves_global_denominator(self):
        import tempfile
        from pathlib import Path
        from src.agents.research import ResearchWorkflow
        with tempfile.TemporaryDirectory() as tmp:
            app = ResearchWorkflow(db_path=Path(tmp) / "check.db")
            app.run("KRAS 全球与中国趋势近三年", provider="mock", owner="a", session="one")
            follow = app.run("只看中国参与", provider="mock", owner="a", session="one")
            self.assertEqual(len(set(follow.research["china_ids"])), 23)
            self.assertEqual(follow.research["total"]["trials"], 69)
            self.assertEqual(follow.citation_grounding_rate, 1)

    def test_draft_guard(self):
        self.assertFalse(regional_question("中国中心更集中于跨地区登记。 [SQL-5]"))
        self.assertFalse(regional_question("为什么中国更集中于跨地区登记，如何验证？ [SQL-5]"))
        self.assertFalse(regional_question("如何核对 china_only？ [SQL-5]"))
        self.assertTrue(regional_question("如何核对中国中心的招募状态？ [SQL-5]"))

    def test_regional_follow_up(self):
        scope = parse_scope("联网 KRAS 近三年", {})
        follow = parse_scope("再对比全球和中国参与", scope)
        self.assertTrue(follow["live"] and follow["regional"])
        self.assertTrue(parse_scope("只看 II 期", follow)["regional"])
        self.assertFalse(parse_scope("HER2", follow)["regional"])
