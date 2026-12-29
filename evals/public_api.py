"""可选的公开接口联调检查：验证两个公开医药数据源，不需要大模型 API Key。"""

import json
import tempfile
from pathlib import Path

from src.agents.research import ResearchWorkflow
from src.data_pipeline.sync_research import FILE


def verify():
    before = FILE.read_bytes()
    with tempfile.TemporaryDirectory() as folder:
        app = ResearchWorkflow(db_path=Path(folder) / "test.db")
        reports = []
        for query in (
            "联网对比近三年 ALK 非小细胞肺癌全球趋势和中国参与",
            "只看 II 期和 III 期",
            "2025 年 HER2 乳腺癌中外对比",
        ):
            state = app.run(query, owner="integration", session="one", provider="mock")
            assert state.status == "completed", state.final_answer
            r = state.research
            assert r["source"] == "live" and state.review_status == "draft"
            assert (
                len(state.citations) == 5
                and state.citations[-1].grounded
                and state.evidence_chunks
            )
            assert len({t["nct"] for t in r["trials"]}) == sum(
                a["trials"] for a in r["annual"]
            )
            assert (
                app.harness.load_run(state.run_id)["research"]["registry"]
                == r["registry"]
            )
            assert r["abstract_count"] > 0
            r["passages"] = [
                {
                    "pmid": c.metadata["pmid"],
                    "offset": c.metadata["offset"],
                    "length": len(c.content),
                }
                for c in state.evidence_chunks
                if c.metadata["kind"] == "abstract"
            ]
            g = r["regions"]
            cn = {t["nct"] for t in r["trials"] if "China" in t["countries"]}
            joint = sorted(
                t["nct"]
                for t in r["trials"]
                if t["nct"] in cn and len(t["countries"]) > 1
            )
            assert len(cn) == g["china"] and len(joint) == g["joint"]
            r["regional_check"] = dict(
                china_ids=sorted(cn),
                joint_ids=joint,
                **{
                    k: g[k]
                    for k in (
                        "annual",
                        "china",
                        "joint",
                        "unknown",
                        "outside",
                        "china_only",
                    )
                },
            )
            reports.append(
                {
                    k: r[k]
                    for k in (
                        "passages",
                        "execution",
                        "scope",
                        "fetched",
                        "source",
                        "raw_count",
                        "regional_check",
                        "annual",
                        "total",
                        "registry",
                        "literature",
                    )
                }
            )
        assert reports[0]["scope"]["target"] == reports[1]["scope"]["target"] == "ALK"
        assert reports[1]["scope"]["phases"] == ["2", "3"]
        assert reports[2]["scope"]["disease"] == "breast cancer"
        assert FILE.read_bytes() == before
        return reports


if __name__ == "__main__":
    results = verify()
    Path(__file__).with_name("results").joinpath("public_api.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf8"
    )
    print([result["total"] for result in results])
