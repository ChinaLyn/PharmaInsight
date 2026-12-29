import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.agents.research import ResearchWorkflow, ResearchMemory
from src.data_pipeline.init_db import init_database
from src.data_pipeline.sync_research import trials
from src.tools.research import analyze, snapshot
from src.tools.registry import PharmaToolRegistry


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "workspace.db"
        init_database(self.db)
        self.app = ResearchWorkflow(db_path=self.db)

    def ask(self, q, session="main"):
        return self.app.run(q, session=session, owner="test", provider="mock")

    def test_snapshot_integrity(self):
        for topic in snapshot()["topics"].values():
            ids = {r["nct"] for r in topic["trials"]}
            self.assertEqual(len(ids), topic["count"])
            self.assertEqual(len(topic["literature"]), 5)
            self.assertTrue(all(n.startswith("NCT") for n in ids))
            self.assertTrue(
                all(
                    len(v["examples"]) <= v["count"]
                    for v in topic["literature"].values()
                )
            )

    def test_study_count_missing_on_next_page(self):
        def item(key):
            return {
                "protocolSection": {
                    "identificationModule": {"nctId": key, "briefTitle": "Title"},
                    "statusModule": {
                        "overallStatus": "COMPLETED",
                        "studyFirstPostDateStruct": {"date": "2024-01-01"},
                    },
                    "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Example"}},
                }
            }

        pages = [
            dict(totalCount=2, studies=[item("NCT00000001")], nextPageToken="x"),
            dict(studies=[item("NCT00000002")]),
        ]
        with patch("src.data_pipeline.sync_research.fetch", side_effect=pages):
            self.assertEqual(trials("EGFR")["count"], 2)

    def test_cohort_and_phase(self):
        first = self.ask("HER2 近三年趋势")
        follow = self.ask("只看 II 和 III 期")
        self.assertTrue(follow.memory["recalled"])
        self.assertEqual(first.research["total"]["trials"], 41)
        self.assertEqual(follow.research["total"]["trials"], 26)
        self.assertEqual(
            follow.research["total"]["papers"], first.research["total"]["papers"]
        )
        self.assertEqual(
            {r["phase"] for r in follow.research["trials"]}, {"1/2", "2", "3"}
        )
        self.assertEqual(self.ask("只看 II 期", "other").status, "needs_clarification")

    def test_scope_and_reset(self):
        self.ask("HER2 突变近三年，以后简洁")
        follow = self.ask("只看 III 期")
        self.assertTrue(follow.research["scope"]["mutation"])
        changed = self.ask("EGFR 近五年")
        self.assertFalse(changed.research["scope"]["mutation"])
        self.assertEqual(changed.research["scope"]["phases"], [])
        self.assertEqual(changed.memory["style"], "简洁")
        ResearchMemory(self.db).clear("test")
        self.assertEqual(self.ask("只看 III 期").status, "needs_clarification")

    def test_competitor_drilldown(self):
        r, results, hits = analyze("HER2", 2023, 2025)
        self.assertIn("NCT06452277", r["assets"][0]["ids"])
        self.assertEqual(r["annual"][-1]["delta"], -10)
        self.assertEqual(len(results), 4)
        self.assertTrue(
            all(d.metadata["url"].startswith("https://europepmc.org/") for d in hits)
        )

    def test_no_legacy_data_in_report(self):
        state = self.ask("对比 KRAS 和 EGFR")
        self.assertEqual([x["n"] for x in state.research["comparison"]], [108, 334])
        self.assertTrue(all(d.source_type == "paper" for d in state.evidence_chunks))
        self.assertNotIn("NOAEL", state.final_answer)

    def test_mcp(self):
        output = PharmaToolRegistry(self.db).call_tool(
            "research_trends", dict(target="HER2", start=2024)
        )
        self.assertEqual(len(output["annual"]), 2)

    def test_confirmation_and_reopen(self):
        state = self.ask("HER2 竞争情报")
        from src.web.reports import Reports
        db = Reports(self.db)
        draft = db.create("analyst", state)["work"]
        sub = db.act("analyst", dict(draft, action="submit", text="核对"))["work"]
        with self.assertRaises(ValueError):
            db.act("lead", dict(sub, action="approve", text="同意", checked=[]))
        db.act("lead", dict(sub, action="approve", text="同意", checked=[0, 1, 2]))
        saved = Reports(self.db).load("lead", draft["task"])
        self.assertEqual(saved["review_status"], "archived")
        self.assertEqual(saved["research"]["total"], state.research["total"])

    def test_model_output_gate(self):
        for txt, accepted in [
            ("核对 HER2 的变化 [SQL-1]", True),
            ("新增 999 项 [SQL-1]", False),
            ("核查 [SQL-99]", False),
        ]:
            with patch.object(
                self.app.llm, "chat", return_value=(txt, "deepseek:fixture")
            ):
                state = self.app.run("HER2 研发趋势", provider="deepseek")
            self.assertEqual(txt == state.research["hypothesis"], accepted)
            self.assertEqual(state.review_status, "draft")

    def test_boundary_and_no_model_call(self):
        with patch.object(self.app.llm, "chat") as chat:
            for query in (
                "HER2 2026",
                "KRAS 营收",
                "HER2 白血病",
                "EGFR 市场份额",
                "HER2 临床 IV 期",
            ):
                self.assertEqual(
                    self.app.run(query, provider="deepseek").status, "refused"
                )
            chat.assert_not_called()
