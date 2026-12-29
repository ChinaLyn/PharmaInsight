"""固定 KRAS 企业披露案例的独立对照检查（核对管线、财务与授权信息）。"""


def evaluate(app):
    first = app.run(
        "KRAS 近三年中国参与、竞争格局、文献摘要和授权交易", provider="mock"
    )
    follow = app.run(
        "只看 II 期和 III 期", base_scope=first.research["scope"], provider="mock"
    )
    b = first.research["business"]
    d = b["deal"]
    docs = b["docs"]
    rows = {x["company"]: x for x in b["rows"]}
    profile = app.run("HER2 拜耳年报", provider="mock")
    checks = {
        "四个技能按依赖顺序执行": [x["skill"] for x in first.research["execution"]][-5:]
        == ["company", "financial", "pipeline", "licensing", "verify"],
        "双方 8-K 独立申报": [docs[k]["accession"] for k in ("Z21", "M21")]
        == ["0001193125-21-177816", "0001193125-21-177916"],
        "首付款和里程碑去重": (d["upfront"], d["limit"], d["cap"]) == (65, 273, 338),
        "开发监管及销售拆分": (d["dev"], d["sales"]) == (93, 180),
        "历史入账与剩余潜在金额": (d["booked"], d["remaining"]) == (10, 263),
        "现金及当前权益保持未知": d["cash"] is None
        and d["rights"] is None
        and docs["B24"]["filed"] == "2024-01-23",
        "再鼎总收入与集团研发强度": rows["再鼎医药"]["values"][1] == [460.156, 220.904]
        and rows["再鼎医药"]["intensity"] == 48.01,
        "BMS 研发费用与同比基期": [v[1] for v in rows["BMS"]["values"]]
        == [11159, 9951],
        "Amgen 研发标签": rows["Amgen"]["tags"][1]
        == "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"
        and rows["Amgen"]["values"][1][1] == 7272,
        "拜耳原币与管线参照": rows["Bayer"]["currency"] == "EUR"
        and rows["Bayer"]["values"][1] == [45575, 5769]
        and "HER2" in b["reference"],
        "药物命中与队列回链": [len(x["ids"]) for x in b["assets"]] == [8, 6]
        and all(
            set(x["ids"]) <= {t["nct"] for t in first.research["trials"]}
            for x in b["assets"]
        ),
        "补查沿用授权证据": follow.research["business"]["deal"] == d
        and follow.research["total"]["trials"] == 40,
        "企业调研不附无关交易": "deal" not in profile.research["business"],
        "跨靶点误用拒答": app.run("EGFR 授权交易金额", provider="mock").status
        == "refused",
        "拒绝靶点收入推断": app.run("KRAS 营收", provider="mock").status == "refused",
    }
    return dict(
        passed=sum(checks.values()),
        total=len(checks),
        checks=[dict(case=k, ok=v) for k, v in checks.items()],
    )
