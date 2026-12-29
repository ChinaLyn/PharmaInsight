"""固定快照回归评测：独立计算预期试验 ID 进行核对，不依赖大模型打分。"""

# Expected filters are independent from the intent grammar, evaluated over the
# baseline topic cohorts in the original benchmark, not the entire registry.
FILTERS = [
    ("排除 III 期", lambda t: "3" not in t["phase"]),
    ("不考虑 I 期", lambda t: "1" not in t["phase"]),
    ("除了 III 期之外的全部试验", lambda t: "3" not in t["phase"]),
    ("只看 II 期", lambda t: "2" in t["phase"]),
    ("严格 II 期", lambda t: t["phase"] == "2"),
    ("只看 II 期，排除 I 期", lambda t: "2" in t["phase"] and "1" not in t["phase"]),
    ("含 II 期或 III 期", lambda t: "2" in t["phase"] or "3" in t["phase"]),
    ("排除 I 期和 III 期", lambda t: "1" not in t["phase"] and "3" not in t["phase"]),
    ("正在招募", lambda t: t["status"] == "RECRUITING"),
    ("排除已终止", lambda t: t["status"] != "TERMINATED"),
    ("已完成", lambda t: t["status"] == "COMPLETED"),
    ("尚未开始招募", lambda t: t["status"] == "NOT_YET_RECRUITING"),
    ("排除已终止和已完成", lambda t: t["status"] not in ("COMPLETED", "TERMINATED")),
    (
        "2024 年正在招募",
        lambda t: t["posted"].startswith("2024") and t["status"] == "RECRUITING",
    ),
    ("2021年和2025年对比", lambda t: t["posted"][:4] in ("2021", "2025")),
    ("2022 至 2024 年", lambda t: 2022 <= int(t["posted"][:4]) <= 2024),
    (
        "近两年排除 III 期",
        lambda t: int(t["posted"][:4]) >= 2024 and "3" not in t["phase"],
    ),
]
BRANCHES = [
    ("中后期试验", "needs_clarification", None),
    ("最近十二个月", "needs_clarification", None),
    ("仅限美国", "refused", None),
    ("授权交易金额", "refused", None),
    ("2024 年申办方", "completed", ["competition"]),
    ("近三年中国参与", "completed", ["trend", "region", "phase"]),
    ("2025 年文献摘要", "completed", ["topics"]),
    ("近期研发趋势与竞争格局", "completed", ["trend", "competition"]),
]


def evaluate(app):
    checks = []
    for target in ("KRAS", "HER2", "EGFR"):
        base = app.run(target, provider="mock").research["trials"]
        for suffix, predicate in FILTERS:
            query = target + " " + suffix
            st = app.run(query, provider="mock")
            expected = {t["nct"] for t in base if predicate(t)}
            actual = {t["nct"] for t in st.research.get("trials", [])}
            ok = actual == expected and st.status == (
                "completed" if expected else "refused"
            )
            checks.append(
                dict(query=query, ok=ok, expected=len(expected), actual=len(actual))
            )
        for suffix, status, branch in BRANCHES:
            query = target + " " + suffix
            st = app.run(query, provider="mock")
            selected = [
                x["skill"]
                for x in st.plan
                if x["skill"] not in ("cohort", "evidence", "verify")
            ]
            if target == "KRAS" and suffix == "授权交易金额":
                status, branch = (
                    "completed",
                    ["trend", "company", "financial", "pipeline", "licensing"],
                )
            ok = st.status == status and selected == (branch or [])
            if status == "completed":
                ok &= [x["skill"] for x in st.plan] == [
                    x["skill"] for x in st.research["execution"]
                ]
            checks.append(dict(query=query, ok=ok, status=st.status, skills=selected))
    return dict(passed=sum(x["ok"] for x in checks), total=len(checks), checks=checks)
