"""使用 matplotlib 绘制 PharmaInsight 评测结果总览图（输出至 evals/results/eval_overview.png）。"""

import json
import statistics
import unittest
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# 配置中文字体（兼容 macOS / Windows / Linux）
plt.rcParams["font.sans-serif"] = [
    "PingFang SC",
    "Hiragino Sans GB",
    "Microsoft YaHei",
    "SimHei",
    "Arial Unicode MS",
    "DejaVu Sans",
]
plt.rcParams["axes.unicode_minus"] = False

OUT_PATH = Path(__file__).resolve().parent / "results" / "eval_overview.png"


def main() -> None:
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.2, 5.4), dpi=220, gridspec_kw={"width_ratios": [1.35, 1.0]}
    )
    fig.patch.set_facecolor("#ffffff")

    # ---------------- Left Panel: Suite Pass Rates ----------------
    suites = [
        "单元与集成测试\n(tests/)",
        "基础回归基准\n(run_eval)",
        "条件与规划专项\n(extended)",
        "商业与授权核查\n(business)",
        "跨角色协作审批\n(collaboration)",
        "双轮一致性校验\n(determinism)",
        "DeepSeek 格式检查\n(历史记录)",
    ][::-1]
    # Group counts come from the stored evaluation, actual tests and saved model runs.
    folder = OUT_PATH.parent
    def load(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    report = load("eval_results.json")
    live = load("deepseek.json")
    initial = load("first-pass.json")
    cases = unittest.defaultTestLoader.discover(str(folder.parents[1] / "tests"))
    tests = unittest.TextTestRunner(verbosity=0).run(cases)
    if not tests.wasSuccessful() or tests.skipped or not tests.testsRun:
        raise RuntimeError("测试未完整通过，请先处理失败或跳过项。")
    groups = [report, report["extended"], report["business"], report["collaboration"]]
    details = report["details"]
    passed = [tests.testsRun, *(g["passed"] for g in groups),
              sum(d["stable"] for d in details), sum(r["accepted"] for r in live)][::-1]
    totals = [tests.testsRun, *(g["total"] for g in groups), len(details), len(live)][::-1]
    rates = [p / t * 100 for p, t in zip(passed, totals)]
    colors = ["#2563eb", "#0f766e", "#0f766e", "#0f766e", "#0f766e", "#0f766e", "#0284c7"]

    y = np.arange(len(suites))
    bars = ax1.barh(y, rates, height=0.58, color=colors, alpha=0.9, edgecolor="none")
    ax1.set_yticks(y)
    ax1.set_yticklabels(suites, fontsize=10, color="#1e293b")
    ax1.set_xlim(0, 122)
    ax1.set_xlabel("通过率 (%)", fontsize=10, color="#475569")
    ax1.set_title("各评测维度实测通过率（独立分项统计）", fontsize=12.5, fontweight="bold", color="#0f172a", pad=12)
    ax1.grid(axis="x", linestyle="--", alpha=0.35, color="#94a3b8")
    ax1.set_axisbelow(True)
    for spine in ("top", "right"):
        ax1.spines[spine].set_visible(False)
    ax1.spines["left"].set_color("#cbd5e1")
    ax1.spines["bottom"].set_color("#cbd5e1")

    for bar, p, t, r in zip(bars, passed, totals, rates):
        ax1.text(
            r + 2.0,
            bar.get_y() + bar.get_height() / 2,
            f"{p}/{t} ({r:.0f}%)",
            va="center",
            ha="left",
            fontsize=9.5,
            fontweight="bold",
            color="#0f172a",
        )

    # ---------------- Right Panel: Eval-Driven Improvement ----------------
    # The original 73/75 is a documented development baseline, not a new run.
    categories = ["条件与规划", "DeepSeek 格式"]
    first_pass = [73 / 75 * 100, 100 * sum(r["accepted"] for r in initial) / len(initial)]
    after_fix = [100 * report["extended"]["passed"] / report["extended"]["total"],
                 100 * sum(r["accepted"] for r in live) / len(live)]

    x = np.arange(len(categories))
    w = 0.34
    b1 = ax2.bar(x - w / 2, first_pass, width=w, label="首轮基线", color="#94a3b8", alpha=0.85)
    b2 = ax2.bar(x + w / 2, after_fix, width=w, label="修复后复测", color="#0f766e", alpha=0.92)

    ax2.set_xticks(x)
    ax2.set_xticklabels(categories, fontsize=10, color="#1e293b")
    ax2.set_ylim(0, 130)
    ax2.set_ylabel("通过率 (%)", fontsize=10, color="#475569")
    ax2.set_title("评测驱动迭代前后对比（Eval-Driven Fix）", fontsize=12.5, fontweight="bold", color="#0f172a", pad=12)
    ax2.grid(axis="y", linestyle="--", alpha=0.35, color="#94a3b8")
    ax2.set_axisbelow(True)
    ax2.legend(frameon=False, loc="upper center", ncol=2, fontsize=9.5)
    for spine in ("top", "right"):
        ax2.spines[spine].set_visible(False)
    ax2.spines["left"].set_color("#cbd5e1")
    ax2.spines["bottom"].set_color("#cbd5e1")

    for bars_grp in (b1, b2):
        for b in bars_grp:
            h = b.get_height()
            ax2.text(
                b.get_x() + b.get_width() / 2,
                h + 2.2,
                f"{h:.1f}%",
                ha="center",
                va="bottom",
                fontsize=9,
                fontweight="bold",
                color="#0f172a",
            )

    grounded = sum(d["grounded_count"] for d in details)
    citations = sum(d["citation_count"] for d in details)
    median = statistics.median(r["elapsed"] for r in live)
    fig.suptitle(
        f"PharmaInsight 评测总览  |  统计引用匹配 {grounded}/{citations} · DeepSeek 历史中位耗时 {median:.2f} s",
        fontsize=13.5,
        fontweight="bold",
        color="#0f172a",
        y=0.98,
    )
    plt.tight_layout(rect=[0, 0, 1, 0.93])
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PATH, dpi=220)
    plt.close(fig)
    print(f"Saved evaluation chart to {OUT_PATH}")


if __name__ == "__main__":
    main()
