"""在独立临时数据库中离线回放报告审批全生命周期，并统计热启动耗时。"""

import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

from src.agents.research import ResearchWorkflow
from src.data_pipeline.init_db import init_database
from src.web.reports import ANALYST, LEAD, Conflict, Reports


def ref(s):
    return {k: s["work"][k] for k in ("task", "version", "revision")}


q = "KRAS 近三年非小细胞肺癌全球趋势与中国参与，核对竞争格局、文献摘要和大中华区授权交易"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "run.db"
        init_database(db)
        a = ResearchWorkflow(db_path=db)
        print(
            sys.version.split()[0],
            platform.system(),
            platform.machine(),
            sqlite3.sqlite_version,
            a.engine_name,
            a.settings.enable_checkpointing,
        )
        repo = Reports(db)

        def run():
            x = a.run(q, provider="mock")
            assert x.status == "completed"
            return x

        first = run()
        print([x["skill"] for x in first.plan])
        v = repo.create(ANALYST, first)
        v = repo.act(ANALYST, dict(**ref(v), action="submit", text="请审核"))
        old = ref(v)
        v = repo.act(LEAD, dict(**ref(v), action="return", text="核对分期"))
        try:
            repo.act(
                LEAD, dict(**old, action="approve", checked=[0, 1, 2], text="复核")
            )
        except Conflict:
            print("stale rejected")
        else:
            raise AssertionError
        second = a.run(
            "只看 II 期和 III 期，复核授权里程碑",
            provider="mock",
            base_scope=repo.context(ANALYST, ref(v)),
        )
        for s in (first, second):
            r = s.research
            print(
                r["raw_count"],
                r["annual"],
                {k: v for k, v in r["regions"].items() if isinstance(v, (int, float))},
                [(x["name"], len(x["ids"])) for x in r["business"]["assets"]],
                len(s.citations),
                s.citation_grounding_rate,
                len(s.evidence_chunks),
                r["abstract_count"],
            )
        v = repo.create(ANALYST, second, ref(v))
        v = repo.act(ANALYST, dict(**ref(v), action="submit", text="已核对"))
        v = repo.act(
            LEAD, dict(**ref(v), action="approve", checked=[0, 1, 2], text="同意归档")
        )
        assert v["work"]["status"] == "archived"
        assert [x["action"] for x in v["work"]["events"]] == [
            "create",
            "submit",
            "return",
            "revise",
            "submit",
            "approve",
        ]
        assert [x.research["regions"]["china"] for x in (first, second)] == [23, 18]
        assert {x["nct"] for x in second.research["trials"]} < {
            x["nct"] for x in first.research["trials"]
        }
        assert first.research["business"]["deal"] == second.research["business"]["deal"]
        with sqlite3.connect(db) as c:
            print(
                c.execute(
                    "select version,revision,status,length(cast(snapshot as blob)) from report_versions"
                ).fetchall()
            )
            print(
                c.execute(
                    "select version,action from report_events order by seq"
                ).fetchall()
            )
        measurements = []
        for i in range(30):
            start = time.perf_counter()
            run()
            measurements.append((time.perf_counter() - start) * 1000)
        print(
            "median p95 max ms",
            *[
                round(v, 2)
                for v in [
                    statistics.median(measurements),
                    sorted(measurements)[28],
                    max(measurements),
                ]
            ],
        )


if __name__ == "__main__":
    main()
