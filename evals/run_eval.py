"""固定快照基准评测脚本：纯离线运行，不联网生成，也不依赖用户历史记录。"""

import json
import statistics
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from src.agents.research import ResearchWorkflow
from src.config import EVAL_DIR
from src.data_pipeline.init_db import init_database
from src.tools.research import snapshot
from evals.collaboration import evaluate
from evals.business import evaluate as business
from evals.extended import evaluate as extended


def run_evaluation():
    cases = json.loads((EVAL_DIR / "dataset.json").read_text(encoding="utf-8"))
    details = []
    root = EVAL_DIR / "results"
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "eval.db"
        init_database(db)
        app = ResearchWorkflow(db_path=db)
        for i, case in enumerate(cases, 1):

            def ask(session):
                if "prior" in case:
                    app.run(
                        case["prior"], provider="mock", owner="eval", session=session
                    )
                return app.run(
                    case["query"], provider="mock", owner="eval", session=session
                )

            start = time.monotonic()
            a = ask(f"a{i}")
            ms = round((time.monotonic() - start) * 1000, 2)
            b = ask(f"b{i}")
            stable = (a.status, a.final_answer, a.research) == (
                b.status,
                b.final_answer,
                b.research,
            )
            r = a.research
            total = r.get("total", {})
            ok = a.status == case.get("status", "completed")
            yearly = None
            if "annual" in case:
                yearly = [y["trials"] for y in r.get("annual", [])] == case["annual"]
                ok = (
                    ok
                    and yearly
                    and total.get("papers") == case["papers"]
                    and total.get("sponsors") == case["sponsors"]
                )
                ok = (
                    ok
                    and a.review_status == "draft"
                    and len(a.citations) == (5 if "china" in case else 4)
                    and a.citation_grounding_rate == 1
                )
                ok = (
                    ok
                    and bool(a.evidence_chunks)
                    and len({t["nct"] for t in r["trials"]}) == sum(case["annual"])
                )
                if "china" in case:
                    g = r.get("regions", {})
                    ok = ok and [y["china"] for y in g["annual"]] == case["china"]
                    ok = (
                        ok
                        and g["joint"] == case["joint"]
                        and g["unknown"] == case["unknown"]
                    )
                    ok = ok and g["china"] == sum(case["china"])
                    ok = (
                        ok
                        and g["outside"] == total["trials"] - g["china"] - g["unknown"]
                    )
                if "assets" in case:
                    ok = ok and [len(x["ids"]) for x in r["assets"]] == case["assets"]
            elif case.get("require") == "cross_target":
                ok = ok and {
                    d["target"]: [y["trials"] for y in d["annual"]]
                    for d in r.get("comparison", [])
                } == {"HER2": [12, 11, 11, 20, 10], "EGFR": [63, 60, 62, 82, 67]}
            else:
                ok = ok and a.llm_mode_used == "未调用"
            details.append(
                dict(
                    id=f"R{i:02}",
                    query=case["query"],
                    prior=case.get("prior"),
                    status=a.status,
                    n=total.get("trials"),
                    china=r.get("regions", {}).get("china")
                    if "china" in case
                    else None,
                    annual_ok=yearly,
                    ok=ok,
                    stable=stable,
                    citation_count=len(a.citations) if yearly is not None else 0,
                    grounded_count=sum(c.grounded for c in a.citations) if yearly is not None else 0,
                    latency_ms=ms,
                    match=a.citation_grounding_rate if yearly is not None else None,
                    reason=""
                    if ok
                    else "不支持跨靶点合并"
                    if case.get("require")
                    else "与固定快照预期不符",
                )
            )
        extra = extended(app)
        commercial = business(app)
    mean = statistics.mean
    livefile = root / "deepseek.json"
    live = "未运行"
    if livefile.exists():
        runs = json.loads(livefile.read_text(encoding="utf-8"))
        live = f"DeepSeek · {sum(x['accepted'] for x in runs)}/{len(runs)} 份假设通过格式检查，中位耗时 {statistics.median(x['elapsed'] for x in runs):.2f} 秒。"
    result = dict(
        collaboration=evaluate(),
        extended=extra,
        business=commercial,
        regional=sum(d["ok"] for d in details if d["china"] is not None),
        regional_total=sum("china" in case for case in cases),
        mode="mock",
        generated=datetime.now(timezone.utc).isoformat(),
        snapshot=snapshot()["fetched"],
        total=len(details),
        passed=sum(t["ok"] for t in details),
        annual=mean(t["annual_ok"] for t in details if t["annual_ok"] is not None),
        match=mean(t["match"] for t in details if t["match"] is not None),
        stable=mean(t["stable"] for t in details),
        live=live,
        details=details,
    )
    (root / "eval_results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# PharmaInsight 研发情报评测",
        "",
        f"快照 {result['snapshot']} · Mock {result['passed']}/{len(details)}",
        live,
        "",
        "| ID | 任务 | 状态 | 中国参与 | 结果 |",
        "|---|---|---|---|---|",
    ]
    for t in details:
        q = (t["prior"] + " → " if t["prior"] else "") + t["query"]
        lines.append(
            f"| {t['id']} | {q} | {t['status']} | {t['china'] if t['china'] is not None else '—'} | {t['reason'] or '通过'} |"
        )
    lines.extend(["", f"## 商业情报 {commercial['passed']}/{commercial['total']}", ""])
    lines.extend(
        f"- {item['case']}　{'通过' if item['ok'] else '失败'}"
        for item in commercial["checks"]
    )
    collab = result["collaboration"]
    lines.extend(["", f"## 跨角色协作 {collab['passed']}/{collab['total']}", ""])
    lines.extend(
        f"- {item['case']}　{'通过' if item['ok'] else '失败'}"
        for item in collab["checks"]
    )
    lines.extend(
        [
            "",
            f"## 条件与规划 {extra['passed']}/{extra['total']}",
            "",
            "同一组 25 种输入在三个靶点上复测。前 17 种按基线队列独立筛选并比对完整 NCT 集合，其余检查终态与执行分支。",
            "",
        ]
    )
    lines.extend(
        f"- {x['query']}　{'通过' if x['ok'] else '失败'}" for x in extra["checks"]
    )
    (root / "eval_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    result = run_evaluation()
    print(
        {
            k: v
            for k, v in result.items()
            if k not in ("details", "extended", "collaboration", "business")
        }
    )
    print(
        "扩展测试通过",
        result["extended"]["passed"],
        [x for x in result["extended"]["checks"] if not x["ok"]],
    )
    print([t["id"] for t in result["details"] if not t["ok"]])
