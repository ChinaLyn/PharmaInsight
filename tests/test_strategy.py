from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from copy import deepcopy

from src.agents.intent import parse_scope, Clarify
from src.agents.research import ResearchWorkflow
from src.agents.skills import plan
from src.tools.abstracts import retrieve, clean
from src.tools.research import analyze, snapshot


class StrategyTests(unittest.TestCase):
    def test_discrete(self):
        scope = parse_scope("KRAS 2025年和2021年", {})
        self.assertEqual(scope["years"], [2021, 2025])
        self.assertEqual(parse_scope("只看 III 期", scope)["years"], [2021, 2025])

    def test_negative(self):
        scope = parse_scope("EGFR 只看 II 期，排除 I 期", {})
        self.assertEqual(scope["exclude_phases"], ["1"])
        self.assertEqual(scope["phases"], ["2"])
        self.assertEqual(parse_scope("全部分期", scope)["exclude_phases"], [])

    def test_conflict(self):
        for q in (
            "KRAS 只看 III 期，排除 III 期",
            "KRAS 近三年 2024",
            "KRAS 中后期",
            "KRAS 不考虑美国试验",
        ):
            with self.assertRaises(ValueError):
                parse_scope(q, {})

    def test_repair(self):
        with self.assertRaises(Clarify) as cm:
            parse_scope("近三年全球与中国试验", {})
        scope = parse_scope(cm.exception.choices[0][1], {})
        self.assertEqual(scope["years"], [2023, 2024, 2025])
        self.assertTrue(scope["regional"])

    def test_plan(self):
        def keys(q):
            return [s["skill"] for s in plan(parse_scope(q, {}), q)]

        self.assertEqual(keys("KRAS 2024"), ["cohort", "evidence", "verify"])
        self.assertIn("topics", keys("KRAS 文献摘要"))
        self.assertIn("competition", keys("EGFR 竞争布局"))

    def test_abstract_offsets(self):
        text = "Background. " * 64 + " KRAS resistance in NSCLC. " * 8
        item = dict(
            title="Research", pmid="123", year=2025, journal="test", abstract=text
        )
        result = retrieve([dict(examples=[item, item])], "KRAS", "NSCLC", "耐药")
        self.assertEqual(len(result), 1)
        hit = result[0]
        self.assertIn("resistance", hit.content)
        self.assertTrue(clean(text).startswith(hit.content, hit.metadata["offset"]))

    @patch("src.tools.research.fetch_papers")
    @patch("src.tools.research.live_topic")
    def test_bounded_supplement(self, topic, fetch):
        data = deepcopy(snapshot())
        data["topics"]["KRAS"]["core"] = True
        topic.return_value = data
        original = data["topics"]["KRAS"]["literature"]["2025"]
        group = deepcopy(original)
        group["count"] = 1
        for row in group["examples"]:
            row["abstract"] = "KRAS NSCLC evidence."
        fetch.return_value = ("KRAS", 2025, group)
        r, _, hits = analyze("KRAS", 2025, 2025, live=True)
        fetch.assert_called_once()
        self.assertEqual(r["total"]["papers"], original["count"])
        self.assertEqual(hits[0].metadata["kind"], "abstract")

    def test_scope_after_clarification(self):
        with tempfile.TemporaryDirectory() as root:
            app = ResearchWorkflow(db_path=Path(root) / "tmp.db")

            def ask(q):
                return app.run(q, provider="mock", session="a", owner="b")

            ask("KRAS 近三年中国参与")
            mid = ask("只看中后期")
            self.assertEqual(mid.status, "needs_clarification")
            s = ask(mid.research["choices"][0][1])
            self.assertEqual(s.research["total"]["trials"], 40)
            self.assertEqual(s.research["regions"]["china"], 18)
            self.assertEqual(s.research["abstract_count"], 0)

    def test_business_boundary(self):
        for q in ("HER2 授权交易金额", "EGFR 市场份额", "KRAS 未披露商业权益"):
            with self.assertRaises(ValueError):
                parse_scope(q, {})
