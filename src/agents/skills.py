"""确定性规划器与受限技能调度：按固定规则组合预置分析技能，绝不把用户输入当作可执行代码或 SQL。"""

import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable

from src.agents import business
from src.tools.research import analyze
from src.tools.regions import validate


@dataclass(frozen=True)
class Skill:
    title: str
    run: Callable


def cohort(ctx):
    ctx["report"], ctx["sql"], ctx["hits"] = analyze(
        query=ctx["query"], **{k: v for k, v in ctx["scope"].items() if k != "business"}
    )
    r = ctx["report"]
    r["scope"].update(ctx["scope"])
    r["insights"] = []
    if not r["trials"] or not ctx["hits"]:
        return "empty"
    return f"{len(r['trials'])} 项登记"


def insight(ctx, title, text, source, ids=()):
    ctx["report"]["insights"].append(
        dict(title=title, text=text, source=source, ids=list(ids))
    )
    return title


def trend(ctx):
    r = ctx["report"]
    years = r["annual"]
    first, last = years[0], years[-1]
    if len(years) == 1:
        return insight(
            ctx,
            "单年样本",
            f"{first['year']} 年首次登记公开 {first['trials']} 项，无法判断跨年趋势。",
            "SQL-1",
        )
    changes = [
        (b["trials"] - a["trials"], a["year"], b["year"])
        for a, b in zip(years, years[1:])
    ]
    delta, start, end = max(changes, key=lambda d: abs(d[0]))
    text = f"{first['year']} 至 {last['year']} 年首末净变化 {last['trials'] - first['trials']:+d} 项。"
    if not delta:
        text = f"所选年份每年均有 {first['trials']} 项登记，需进一步核查分期构成。"
    elif len(years) > 2:
        text += f"相邻观测年中，{start} 至 {end} 年变化幅度最大（{delta:+d} 项）。"
    return insight(ctx, "登记活动", text, "SQL-1")


def regional(ctx):
    g = ctx["report"]["regions"]
    a, b = g["annual"][0], g["annual"][-1]
    base = f"列出中国中心 {g['china']}/{g['total']} 项，另有 {g['unknown']} 项参与情况不明。"
    if a != b and a["total"] and b["total"]:
        change = 100 * (b["china"] / b["total"] - a["china"] / a["total"])
        base = (
            f"{a['year']} → {b['year']} 年，中国参与占比由 {a['share_pct']}% 变为 {b['share_pct']}%（{change:+.1f} 个百分点）。"
            + base
        )
    return insight(ctx, "中国参与", base, "regions")


def phases(ctx):
    rows = ctx["report"]["trials"]
    selected = [t for t in rows if {"2", "3"}.intersection(t["phase"].split("/"))]
    cn = sum("China" in t["countries"] for t in selected)
    return insight(
        ctx,
        "分期结构",
        f"含 II 或 III 期的登记共 {len(selected)}/{len(rows)} 项，其中 {cn} 项列出中国中心。混合分期只计一次，不能推断晋级率。",
        "trials",
        [t["nct"] for t in selected],
    )


def sponsors(ctx):
    r = ctx["report"]
    top = r["sponsors"][:3]
    n = sum(item["n"] for item in top)
    names = {s["sponsor"] for s in top}
    rows = r["trials"]
    ids = [t["nct"] for t in rows if t["sponsor"] in names]
    if len(ids) != n:
        raise ValueError("sponsor count mismatch")
    text = f"前 {len(names)} 家牵头机构合计 {n}/{len(rows)} 项（{100 * n / len(rows):.1f}%）。按登记原名计，含医院和高校，不代表市场份额。"
    if len(r["annual"]) > 1:
        end = str(r["scope"]["end"])
        by_year = Counter(t["sponsor"] for t in rows if t["posted"].startswith(end))
        earlier = {t["sponsor"] for t in rows if not t["posted"].startswith(end)}
        text += f" {end} 年有 {len(set(by_year) - earlier)} 家在所选样本中首次出现。"
    return insight(ctx, "申办方集中度", text, "SQL-3", ids)


def evidence_map(ctx):
    # Show term matches, not model-inferred treatment effects.
    vocabulary = {
        "耐药": r"resistan\w*",
        "突变": r"mutat\w*|mutant\w*",
        "联合": r"combination\w*",
        "生物标志物": r"biomarker\w*",
        "免疫治疗": r"immunotherap\w*",
    }
    evidence = {}
    for key, pattern in vocabulary.items():
        for hit in ctx["hits"]:
            if hit.metadata["kind"] != "abstract":
                continue
            match = re.search(r"\b" + pattern, hit.content, re.I)
            if match:
                evidence.setdefault(key, []).append(
                    dict(pmid=hit.metadata["pmid"], word=match[0])
                )
    ctx["report"]["topics"] = evidence
    return f"当前摘要片段命中 {len(evidence)} 个主题"


def literature(ctx):
    hits = ctx["hits"]
    passages = [h for h in hits if h.metadata["kind"] == "abstract"]
    ctx["report"]["abstract_count"] = len(passages)
    return f"摘要 {len(passages)} 篇，题录 {len(hits) - len(passages)} 篇"


def verify(ctx):
    rows = ctx["report"]["trials"]
    ids = {t["nct"] for t in rows}
    if not validate(ctx["report"]) or len(ids) != len(rows):
        raise ValueError("invalid cohort")
    if any(set(i["ids"]) - ids for i in ctx["report"]["insights"]):
        raise ValueError("invalid provenance")
    if len({h.doc_id for h in ctx["hits"]}) != len(ctx["hits"]):
        raise ValueError("duplicate evidence")
    return "编号与分组一致"


SKILLS = {
    "company": Skill("企业披露索引", business.company),
    "financial": Skill("财报指标核算", business.financial),
    "pipeline": Skill("核对在研药物与临床试验", business.pipeline),
    "licensing": Skill("授权条款交叉核查", business.licensing),
    "cohort": Skill("双源取证与筛选", cohort),
    "trend": Skill("年度变化", trend),
    "region": Skill("中国参与", regional),
    "phase": Skill("分期交叉分析", phases),
    "competition": Skill("申办方集中度", sponsors),
    "evidence": Skill("文献证据分级", literature),
    "topics": Skill("摘要主题定位", evidence_map),
    "verify": Skill("来源校验", verify),
}


def plan(scope, query):
    keys = ["cohort"]
    if len(scope["years"]) > 1 or "趋势" in query:
        keys.append("trend")
    if scope["regional"]:
        keys.append("region")
    if (
        scope["regional"]
        or scope["phases"]
        or scope["exclude_phases"]
        or "分期" in query
    ):
        keys.append("phase")
    if re.search("竞争|申办|布局|管线|在研药物|格局|机构", query):
        keys.append("competition")
    keys.append("evidence")
    if re.search("摘要|文献|论文|耐药|免疫|突变|联合|生物标志物", query):
        keys.append("topics")
    if scope.get("business"):
        keys.extend(["company", "financial", "pipeline"])
        if scope["business"] == "deal":
            keys.append("licensing")
    keys.append("verify")
    return [
        dict(skill=k, action=SKILLS[k].title, step=i + 1) for i, k in enumerate(keys)
    ]


def execute(steps, scope, query):
    if (
        len(steps) > len(SKILLS)
        or steps[0]["skill"] != "cohort"
        or steps[-1]["skill"] != "verify"
    ):
        raise ValueError("invalid plan")
    ctx = {"scope": scope, "query": query}
    log = []
    for item in steps:
        result = SKILLS[item["skill"]].run(ctx)
        log.append(dict(**item, result=result))
        if result == "empty":
            break
        if item["skill"] == "cohort" and ctx["report"].get("supplement"):
            log.append(
                dict(
                    action="缺少摘要，补检末年一次",
                    skill="supplement",
                    result=ctx["report"]["supplement"]["status"],
                )
            )
    ctx["report"]["execution"] = log
    return ctx["report"], ctx["sql"], ctx["hits"]
