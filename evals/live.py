"""可选的真实大模型试跑脚本：仅使用明确公开测试题，不带历史记忆或旧报告。"""

import argparse
import tempfile
import time
import json
from pathlib import Path
from datetime import datetime, timezone
from src.agents.research import ResearchWorkflow
from src.data_pipeline.init_db import init_database
from src.config import EVAL_DIR


def main(provider):
    cases = [
        "调研 HER2 非小细胞肺癌近三年研发趋势及竞争管线",
        "EGFR 非小细胞肺癌近五年申办方分布",
        "KRAS 非小细胞肺癌近三年研发趋势",
        "HER2 突变非小细胞肺癌近三年研发趋势",
        "EGFR 非小细胞肺癌 2024 年 III 期研究",
    ]
    runs = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "live.db"
        init_database(db)
        app = ResearchWorkflow(db_path=db)
        for query in cases:
            start = time.monotonic()
            state = app.run(query, provider=provider)
            if (
                not state.llm_mode_used.startswith(provider + ":")
                or not state.draft_answer
            ):
                raise RuntimeError(state.llm_mode_used)
            runs.append(
                dict(
                    query=query,
                    mode=state.llm_mode_used,
                    elapsed=round(time.monotonic() - start, 2),
                    raw=state.draft_answer,
                    accepted=state.draft_answer == state.research["hypothesis"],
                    total=state.research["total"],
                    timestamp=datetime.now(timezone.utc).isoformat(),
                )
            )
            print(query, state.llm_mode_used, flush=True)
    (EVAL_DIR / "results" / (provider + ".json")).write_text(
        json.dumps(runs, indent=2, ensure_ascii=False), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--provider", required=True, choices=["deepseek", "ollama", "dashscope"]
    )
    main(parser.parse_args().provider)
