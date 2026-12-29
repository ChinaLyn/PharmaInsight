"""构建小型可复现的企业披露数据快照：仅在数据完整拉取成功时更新，防止半截数据覆盖旧库。"""

import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

FILE = Path(__file__).resolve().parents[2] / "data/research/business.json"
COMPANIES = {"再鼎医药": 1704292, "BMS": 14272, "Amgen": 318154, "Mirati": 1576263}
FILINGS = {
    "再鼎医药": [
        ("Z25", "0001704292-26-000015"),
        ("Z23", "0001628280-24-007235"),
        ("Z21", "0001193125-21-177816"),
    ],
    "BMS": [("B25", "0000014272-26-000004")],
    "Amgen": [("A25", "0000318154-26-000010")],
    "Mirati": [("M21", "0001193125-21-177916"), ("M22", "0001628280-23-005576")],
}


def fetch(url):
    time.sleep(0.6)
    req = Request(
        url,
        headers={
            "User-Agent": os.environ.get(
                "SEC_USER_AGENT",
                "PharmaInsight Public Research (educational; contact via project maintainers)",
            )
        },
    )
    with urlopen(req, timeout=30) as res:
        return json.load(res)


def annual(facts, tag, acc, year):
    items = facts["facts"]["us-gaap"][tag]["units"]["USD"]
    vals = {
        x["val"]
        for x in items
        if x["accn"] == acc
        and x["form"] == "10-K"
        and x.get("start") == f"{year}-01-01"
        and x["end"] == f"{year}-12-31"
    }
    if len(vals) != 1 or min(vals) <= 0:
        raise ValueError(f"Invalid annual fact {tag} {year}")
    return vals.pop()


def build(get=fetch):
    docs = {}
    rows = []
    for name, num in COMPANIES.items():
        cik = str(num).zfill(10)
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        sub = get(url)
        if int(sub["cik"]) != num:
            raise ValueError(name)
        f = sub["filings"]["recent"]
        for key, acc in FILINGS[name]:
            i = f["accessionNumber"].index(acc)
            form = f["form"][i]
            if form != ("8-K" if key.endswith("21") else "10-K"):
                raise ValueError(acc)
            docs[key] = dict(
                company=name,
                form=form,
                filed=f["filingDate"][i],
                accession=acc,
                index=url,
                url=f"https://www.sec.gov/Archives/edgar/data/{num}/{acc.replace('-', '')}/{f['primaryDocument'][i]}",
            )
        if name == "Mirati":
            continue
        api = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
        facts = get(api)
        if int(facts["cik"]) != num:
            raise ValueError(name)
        tags = (
            ["Revenues", "ResearchAndDevelopmentExpense"]
            if name != "Amgen"
            else [
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
            ]
        )
        key, acc = FILINGS[name][0]
        rows.append(
            dict(
                company=name,
                source=key,
                api=api,
                tags=tags,
                currency="USD",
                values=[
                    [annual(facts, t, acc, y) / 1e6 for t in tags] for y in (2024, 2025)
                ],
            )
        )
    return dict(fetched=datetime.now(timezone.utc).isoformat(), docs=docs, rows=rows)


if __name__ == "__main__":
    data = build()
    with tempfile.NamedTemporaryFile(
        "w", dir=FILE.parent, delete=False, encoding="utf8"
    ) as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    Path(out.name).replace(FILE)
    print(data["fetched"], len(data["docs"]), [r["values"] for r in data["rows"]])
