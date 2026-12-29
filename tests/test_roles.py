import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.agents.research import ResearchWorkflow
from src.web.reports import Reports, Conflict, LEAD, ANALYST
from evals.collaboration import evaluate


class RoleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "demo.db"
        self.store = Reports(path)
        self.flow = ResearchWorkflow(db_path=path)
        state = self.flow.run("KRAS 全球与中国近三年", provider="mock")
        self.draft = self.store.create(ANALYST, state)["work"]

    def submit(self):
        return self.store.act(ANALYST, dict(self.draft, action="submit", text="范围已核对"))["work"]

    def test_racing_decisions(self):
        data = self.submit()

        def decide(action):
            try:
                return self.store.act(LEAD, dict(data, action=action, text="核查",
                                                 checked=[0, 1, 2]))["work"]["status"]
            except Conflict:
                return "conflict"

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(decide, ["return", "approve"]))
        self.assertEqual(results.count("conflict"), 1)
        work = self.store.load(ANALYST, data["task"])["work"]
        self.assertEqual(len(work["events"]), 3)

    def test_wrong_target_keeps_original(self):
        original = self.store.act(LEAD, dict(self.submit(), action="return", text="请补充"))
        w = original["work"]
        other = self.flow.run("HER2", base_scope=self.store.context(ANALYST, w), provider="mock")
        with self.assertRaises(ValueError):
            self.store.create(ANALYST, other, w)
        self.assertEqual(original, self.store.load(LEAD, w["task"]))

    def test_repeated_returns_and_reopening(self):
        w = self.submit()
        for i in (2, 3):
            ret = self.store.act(LEAD, dict(w, action="return", text="追加分析"))["work"]
            next_state = self.flow.run("只看 II 期", base_scope=self.store.context(ANALYST, ret), provider="mock")
            draft = self.store.create(ANALYST, next_state, ret)["work"]
            with self.assertRaises(PermissionError):
                self.store.load(LEAD, w["task"], i)
            w = self.store.act(ANALYST, dict(draft, action="submit", text="已补充"))["work"]
            self.assertEqual(w["version"], i)
        self.assertEqual([v["status"] for v in w["versions"]], ["returned", "returned", "submitted"])

    def test_role_forgery(self):
        w = self.submit()
        data = dict(w, role=LEAD, reviewer="周宁", action="approve", text="已复核", checked=[0,1,2])
        with self.assertRaises(PermissionError):
            self.store.act(ANALYST, data)
        with self.assertRaises(ValueError):
            self.store.act(LEAD, dict(data, checked=[0, 0, 2]))
        self.assertEqual(self.store.load(LEAD, w["task"])["work"]["status"], "submitted")

    def test_frozen_source_after_edits(self):
        w = self.submit()
        frozen = self.store.load(LEAD, w["task"])
        data = dict(w, action="return", text="范围需补充", snapshot="tampered")
        self.store.act(LEAD, data)
        self.assertEqual(frozen["research"], self.store.load(ANALYST, w["task"])["research"])

    def test_full_evaluation(self):
        result = evaluate()
        self.assertEqual(result["passed"], result["total"], json.dumps(result, ensure_ascii=False))
