"""公开研究数据分析工具（仅用公开元数据）：分别统计临床试验队列与文献趋势，两者使用各自独立分母，互不混淆。"""

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from functools import lru_cache

from src.data_pipeline.sync_research import FILE, YEARS, DISEASES, TARGETS, live_topic
from src.tools.regions import classify, summarize, validate
from src.models import SQLQueryResult
from src.tools.abstracts import retrieve
from src.data_pipeline.sync_research import papers as fetch_papers

PATTERNS = {"HER2": r"HER[- ]?2|ERBB2", "KRAS": "KRAS", "EGFR": "EGFR"}
ONLINE_TARGETS = (
    "ALK",
    "ROS1",
    "BRAF",
    "MET",
    "RET",
    "PD-L1",
    "FGFR2",
    "PIK3CA",
    "BRCA1",
    "BRCA2",
    "NTRK",
    "CLDN18.2",
)
for symbol in ONLINE_TARGETS:
    PATTERNS[symbol] = rf"(?<![A-Z0-9]){re.escape(symbol)}(?![A-Z0-9])"


def source_for(target, disease, live):
    return "live" if live or disease != "NSCLC" or target not in TARGETS else "snapshot"


PHASE_LABELS = {
    "1": "I",
    "2": "II",
    "3": "III",
    "4": "IV",
    "1/2": "I/II",
    "2/3": "II/III",
    "EARLY_1": "早期 I",
    "NA": "未标注",
}


@lru_cache(maxsize=2)
def _load(version):
    return json.loads(FILE.read_text(encoding="utf8"))


def snapshot():
    return _load(FILE.stat().st_mtime_ns)


def included(row, target, mutation=False):
    text = " ".join([row["title"], *row["conditions"]])
    pattern = PATTERNS[target]
    if mutation:
        pattern = rf"(?:{pattern})[ -]{{0,3}}(?:mutat|mutant|mut\b)|mutat\w* (?:in )?(?:{pattern})"
    return bool(re.search(pattern, text, re.I))


def analyze(
    target,
    start=2021,
    end=2025,
    phases=None,
    mutation=False,
    query="",
    disease="NSCLC",
    live=False,
    regional=False,
    years=None,
    exclude_phases=(),
    exact_phase=False,
    statuses=(),
    exclude_statuses=(),
):
    if (
        target not in PATTERNS
        or disease not in DISEASES
        or start not in YEARS
        or end not in YEARS
        or start > end
    ):
        raise ValueError("研究范围超出公开快照")
    source = source_for(target, disease, live)
    data = live_topic(target, disease, start, end) if source == "live" else snapshot()
    topic = data["topics"][target]
    years = years or list(range(start, end + 1))
    if sorted(set(years)) != years or years[0] != start or years[-1] != end:
        raise ValueError("invalid years")
    rows = [
        r
        for r in topic["trials"]
        if int(r["posted"][:4]) in years
        and included(r, target, mutation)
        and (
            not phases
            or set(r["phase"].replace("EARLY_1", "1").split("/")).intersection(phases)
        )
        and (not exact_phase or "/" not in r["phase"])
        and not set(r["phase"].replace("EARLY_1", "1").split("/")).intersection(
            exclude_phases
        )
        and (not statuses or r["status"] in statuses)
        and r["status"] not in exclude_statuses
    ]
    rows = [dict(row, group=classify(row)) for row in rows]
    literature = [topic["literature"][str(y)] for y in years]
    hits = retrieve(literature, target, disease, query)
    supplement = None
    if (
        source == "live"
        and topic.get("core")
        and not any(c.metadata["kind"] == "abstract" for c in hits)
    ):
        # A single extra query, never add supplemental counts to the year totals.
        supplement = {"year": years[-1], "status": "failed"}
        try:
            _, _, extra = fetch_papers((target, years[-1]), disease, supplemental=True)
            updated = retrieve([extra], target, disease, query)
            if any(c.metadata["kind"] == "abstract" for c in updated):
                hits = updated
            supplement.update(url=extra["query"], status="retrieved")
        except (OSError, TypeError, ValueError, KeyError):
            pass
    regions = summarize(rows, years)
    results = []
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute(
            "CREATE TABLE cohort(nct TEXT PRIMARY KEY, year INTEGER, phase TEXT, sponsor TEXT, status TEXT, site_group TEXT)"
        )
        db.executemany(
            "INSERT INTO cohort VALUES(?,?,?,?,?,?)",
            [
                (
                    r["nct"],
                    int(r["posted"][:4]),
                    r["phase"],
                    r["sponsor"],
                    r["status"],
                    classify(r),
                )
                for r in rows
            ],
        )
        db.execute("CREATE TABLE publications(year INTEGER PRIMARY KEY,hits INTEGER)")
        db.executemany(
            "INSERT INTO publications VALUES(?,?)",
            zip(years, [p["count"] for p in literature]),
        )
        db.execute("PRAGMA query_only=ON")

        def select(label, sql):
            cur = db.execute(sql)
            records = [dict(row) for row in cur]
            results.append(
                SQLQueryResult(
                    f"SQL-{len(results) + 1}",
                    label,
                    sql,
                    [col[0] for col in cur.description],
                    records,
                    len(records),
                )
            )
            return records

        annual = select(
            "首次公开试验与论文命中",
            """SELECT year, count(nct) AS trials, hits AS papers,
            count(nct)-lag(count(nct)) OVER (ORDER BY year) AS delta
            FROM publications LEFT JOIN cohort USING(year) GROUP BY year ORDER BY year""",
        )
        stages = select(
            "原始分期组合",
            "SELECT phase,count(*) AS n FROM cohort GROUP BY phase ORDER BY n DESC,phase",
        )
        sponsors = select(
            "牵头申办方",
            "SELECT sponsor,count(*) AS n FROM cohort GROUP BY sponsor ORDER BY n DESC,sponsor",
        )
        total = select(
            "样本总览",
            """SELECT count(*) AS trials,count(DISTINCT sponsor) AS sponsors,
            (SELECT sum(hits) FROM publications) AS papers FROM cohort""",
        )[0]
        if regional and rows:
            geo = select(
                "研究地点按登记编号去重",
                """SELECT count(*) AS total,
                sum(site_group IN ('china_only','joint','partial_china')) AS china,
                sum(site_group='joint') AS joint,
                sum(site_group='outside') AS outside,
                sum(site_group='unknown') AS unknown
                FROM cohort""",
            )[0]
            if any(regions[k] != v for k, v in geo.items()):
                raise ValueError("region count mismatch")
    report = dict(
        regions=regions,
        supplement=supplement,
        fetched=data["fetched"],
        source=source,
        disease_label=DISEASES[disease],
        raw_count=topic["count"],
        scope=dict(
            target=target,
            disease=disease,
            live=live,
            regional=regional,
            start=start,
            end=end,
            phases=phases or [],
            years=years,
            exclude_phases=list(exclude_phases),
            exact_phase=exact_phase,
            statuses=list(statuses),
            exclude_statuses=list(exclude_statuses),
            mutation=mutation,
        ),
        annual=annual,
        stages=stages,
        sponsors=sponsors,
        total=total,
        trials=rows,
        assets=tracked_assets(rows),
        registry=topic["query"],
        literature=[g["query"] for g in literature],
        interventions=Counter(
            i for r in rows for i in set(x.strip().lower() for x in r["interventions"])
        ).most_common(12),
    )
    if not validate(report):
        raise ValueError("inconsistent site groups")
    return report, results, hits


def tracked_assets(rows):
    # Curated examples only. An intervention may be a comparator or part of a combination.
    mapping = [
        (
            "Sevabertinib",
            r"sevabertinib|bay[ -]?2927088",
            "TKI",
            "2026/219972s001lbl.pdf",
        ),
        ("Zongertinib", r"zongertinib", "TKI", "2026/219042s005lbl.pdf"),
        (
            "Trastuzumab deruxtecan",
            r"trastuzumab[ -]deruxtecan|T-DXd",
            "ADC",
            "2025/761139s038s042lbl.pdf",
        ),
    ]
    assets = []
    for name, pattern, kind, source in mapping:
        matches = [
            r["nct"]
            for r in rows
            if re.search(pattern, " ".join(r["interventions"]), re.I)
        ]
        if matches:
            assets.append(
                dict(
                    name=name,
                    kind=kind,
                    ids=matches,
                    url="https://www.accessdata.fda.gov/drugsatfda_docs/label/"
                    + source,
                )
            )
    return assets
