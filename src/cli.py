"""PharmaInsight 命令行演示工具（支持单次提问和交互式对话）。"""

from __future__ import annotations

import argparse
import json
import sys

from src.agents.research import ResearchWorkflow as PharmaInsightWorkflow
from src.data_pipeline.init_db import init_database
from src.config import DB_PATH


def _print_result(result: dict) -> None:
    print("\n" + "=" * 76)
    print(f"Run ID      : {result['run_id']}  |  Status: {result['status']}  |  LLM Mode: {result['llm_mode_used']}")
    print("公开登记与论文元数据快照，研究假设须人工验证。")
    print(f"Review: {result['review_status']} | Query: {result['query']}")
    if result['status'] == 'completed':
        print(f"Skill: {result['skill_name']} | Citation rule match: {result['citation_grounding_rate']:.0%} | Coverage: {result['citation_coverage']:.0%}")
    print("=" * 76)
    print("\n" + result["final_answer"])

    data = result.get("research", {})
    if result["status"] == "completed":
        print(data["source"], data["fetched"], data["registry"], *data["literature"], sep="\n")
    hitl = result["hitl"]
    if hitl["requires_human_review"]:
        print("\n" + "-" * 76)
        print(f"[HITL HUMAN REVIEW REQUIRED] Risk Level: {hitl['risk_level'].upper()}")
        for t in hitl["triggers"]:
            print(f"  * Trigger: {t}")
        for c in hitl["review_checklist"]:
            print(f"  [ ] Checklist: {c}")

    print("\n" + "-" * 76)
    print("Workflow Trace (Harness Observability):")
    for tr in result["traces"]:
        print(f"  Step {tr['step']} | {tr['node']:<22} | {tr['status']:<9} | {tr['latency_ms']:>6.2f} ms | {tr['summary']}")
    print("=" * 76 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="PharmaInsight CLI Demo")
    parser.add_argument("-q", "--query", type=str, help="Single query to execute")
    parser.add_argument(
        "-p", "--provider",
        type=str,
        default=None,
        choices=["auto", "deepseek", "dashscope", "ollama", "openai", "mock"],
        help="LLM provider override (default: from .env LLM_PROVIDER)",
    )
    parser.add_argument("--json", action="store_true", help="Output raw JSON state")
    parser.add_argument("--session", help="Reuse a named local CLI session")
    args = parser.parse_args()
    import uuid
    session = args.session or (uuid.uuid4().hex if not args.query else None)

    if not DB_PATH.exists():
        init_database()

    workflow = PharmaInsightWorkflow()

    if args.query:
        state = workflow.run(args.query, provider=args.provider, owner="cli", session=session)
        if args.json:
            print(json.dumps(state.to_dict(), ensure_ascii=False, indent=2))
        else:
            _print_result(state.to_dict())
        return

    print("PharmaInsight Interactive CLI (type 'exit' to quit)")
    print("Example: 调研近三年 HER2 非小细胞肺癌研发趋势与竞争管线")
    while True:
        try:
            user_input = input("\nPharmaInsight> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            sys.exit(0)
        if not user_input or user_input.lower() in ("exit", "quit", "q"):
            break
        state = workflow.run(user_input, provider=args.provider, owner="cli", session=session)
        _print_result(state.to_dict())


if __name__ == "__main__":
    main()
