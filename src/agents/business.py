"""企业情报分析技能：基于整理好的披露摘录与 SEC 年报财务数据进行核对。"""

import json
import re

from src.data_pipeline.sync_business import FILE

EXCERPTS = FILE.with_name("disclosures.json")


def company(ctx):
    data = json.loads(FILE.read_text(encoding="utf8"))
    extracts = json.loads(EXCERPTS.read_text(encoding="utf8"))
    ctx["bayer"] = bay = extracts["bayer"]
    ctx["license"] = extracts["license"]
    ctx["financials"] = data["rows"]
    docs = data["docs"]
    for key, page, title in [
        ("BY60", 60, "集团销售与研发"),
        ("BY48", 48, "III 期在研药物"),
    ]:
        docs[key] = dict(
            company="Bayer",
            form=f"2025 年报 p.{page} · {title}",
            url=bay["report"] + f"#page={page}",
        )
    docs["B24"] = ctx["license"]["B24"]
    docs["BY"] = dict(company="Bayer", form="在研药物清单 · 实时更新以官网为准", url=bay["pipeline"])
    ctx["report"]["business"] = dict(fetched=data["fetched"], docs=docs)
    return "SEC 索引 4 家 · 拜耳年报与在研药物"


def financial(ctx):
    b = ctx["report"]["business"]
    rows = ctx["financials"] + [ctx["bayer"]["BY60"]]
    for row in rows:
        prev, latest = row["values"]
        if min(*prev, *latest) <= 0:
            raise ValueError("invalid financials")
        row["intensity"] = round(100 * latest[1] / latest[0], 2)
        row["growth"] = round(100 * (latest[1] / prev[1] - 1), 2)
        if row["source"] not in b["docs"]:
            raise ValueError("missing filing")
    b["rows"] = rows
    b["summary"] = (
        "FY2025 集团研发费用占收入或销售额比例："
        + "、".join(f"{x['company']} {x['intensity']}% [{x['source']}]" for x in rows)
        + "。口径不同，不能推算单一靶点预算。"
    )
    return "FY2024–25 · 4 家 · 分币种计算"


def pipeline(ctx):
    r = ctx["report"]
    b = r["business"]
    product = ctx["bayer"]["BY48"]
    b["reference"] = (
        "拜耳 {name} · {target} {indication} {phase} 期（2025 年报）".format(**product)
        + (
            "。同病种、不同靶点，不能计入 KRAS 直接竞品。"
            if r["scope"]["target"] == "KRAS"
            else "。仅反映年报披露时的研发进展。"
        )
    )
    b["summary"] += " " + b["reference"] + " [BY48]"
    b["assets"] = []
    if r["scope"]["target"] == "KRAS":
        for name, pat in [
            ("Adagrasib", r"adagrasib|mrtx[- ]?849|krazati"),
            ("Sotorasib", r"sotorasib|amg[- ]?510|lumakras|lumykras"),
        ]:
            ids = sorted(
                {
                    t["nct"]
                    for t in r["trials"]
                    if any(
                        re.search(r"\b(?:" + pat + r")\b", x, re.IGNORECASE)
                        for x in t["interventions"]
                    )
                }
            )
            b["assets"].append(dict(name=name, ids=ids))
        b["summary"] += (
            " 干预名称匹配："
            + "、".join(f"{x['name']} {len(x['ids'])} 项" for x in b["assets"])
            + "，可能包含对照组。"
        )
    return "分别核对年报披露的药物与试验登记中的药名"


def licensing(ctx):
    b = ctx["report"]["business"]
    if ctx["scope"]["target"] != "KRAS":
        raise ValueError("uncovered license")
    # Independent manual transcriptions, USD million. Verify both counterparties.
    evidence = ctx["license"]
    if evidence["currency"] != "USD" or evidence["asset"] != "Adagrasib":
        raise ValueError("unexpected deal")
    for key in ("Z21", "M21", "M22", "Z23"):
        if b["docs"][key]["accession"] != evidence[key]["accession"]:
            raise ValueError("wrong disclosure")
        b["docs"][key]["section"] = evidence[key]["section"]
    records = {
        k: (evidence[k]["upfront"], evidence[k]["milestones"]) for k in ("Z21", "M21")
    }
    if len(set(records.values())) != 1:
        raise ValueError("conflicting counterparties")
    upfront, limit = records["Z21"]
    dev, sales = evidence["M22"]["development_regulatory"], evidence["M22"]["sales"]
    booked, remaining = (
        evidence["Z23"]["milestone_expense_2022"],
        evidence["Z23"]["potential_remaining"],
    )
    if (
        limit != dev + sales
        or limit != booked + remaining
        or not {"Z21", "M21", "Z23", "M22", "B24"} <= b["docs"].keys()
    ):
        raise ValueError("invalid deal evidence")
    b["deal"] = dict(
        evidence=evidence,
        upfront=upfront,
        limit=limit,
        cap=upfront + limit,
        dev=dev,
        sales=sales,
        booked=booked,
        remaining=remaining,
        rights=None,
        cash=None,
    )
    b["summary"] += (
        f" 2021 再鼎与 Mirati · Adagrasib 大中华区授权，首付款 {upfront}、里程碑最高 {limit} 百万美元 [Z21/M21]。2022 年入账的 {booked} 已包含在上限内 [Z23/M22]。BMS 完成收购 [B24]，当前权益与实际现金支付待核。"
    )
    return "双方 8-K → 2 份年报 → 收购公告 · 1 笔交易"
