import unittest

from src.agents import business
from src.agents.intent import parse_scope
from src.data_pipeline.sync_business import annual


class BusinessTests(unittest.TestCase):
    def setUp(self):
        self.ctx = {"report": {}, "scope": {"target": "KRAS"}}
        business.company(self.ctx)

    def test_conflict(self):
        self.ctx["license"]["Z21"]["upfront"] = 60
        with self.assertRaises(ValueError):
            business.licensing(self.ctx)

    def test_remaining_not_additive(self):
        self.ctx["license"]["Z23"]["potential_remaining"] = 273
        with self.assertRaises(ValueError):
            business.licensing(self.ctx)

    def test_unrelated_filing(self):
        self.ctx["license"]["M22"]["accession"] = "unrelated"
        with self.assertRaises(ValueError):
            business.licensing(self.ctx)

    def test_zero_income(self):
        self.ctx["financials"][0]["values"][1][0] = 0
        with self.assertRaises(ValueError):
            business.financial(self.ctx)

    def test_annual(self):
        row = dict(form="10-K", accn="a", start="2025-01-01", end="2025-12-31", val=90)
        units = [
            row,
            dict(row, start="2025-10-01", val=30),
            dict(row, accn="b", val=20),
        ]
        facts = {"facts": {"us-gaap": {"X": {"units": {"USD": units}}}}}
        self.assertEqual(annual(facts, "X", "a", 2025), 90)
        units.append(dict(row, val=91))
        with self.assertRaises(ValueError):
            annual(facts, "X", "a", 2025)

    def test_no_match(self):
        r = self.ctx["report"]
        r.update(
            scope=self.ctx["scope"],
            trials=[dict(nct="a", interventions=["XAMG510", "adagrasibx"])],
        )
        business.financial(self.ctx)
        business.pipeline(self.ctx)
        self.assertEqual([x["ids"] for x in r["business"]["assets"]], [[], []])

    def test_deal_boundaries(self):
        for q in ["KRAS 乳腺癌授权", "KRAS 和 HER2 授权", "KRAS 市场份额", "EGFR 交易"]:
            with self.assertRaises(ValueError):
                parse_scope(q, {})

    def test_scope_reset(self):
        s = parse_scope("KRAS 授权", {})
        self.assertEqual(parse_scope("只看 II 期", s)["business"], "deal")
        self.assertNotIn("business", parse_scope("EGFR", s))
