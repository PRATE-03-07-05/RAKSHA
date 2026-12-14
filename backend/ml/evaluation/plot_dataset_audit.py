"""Render the stored, exploratory dataset audit (matplotlib needed for plotting)."""
import argparse
import json
from pathlib import Path


def render(source, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    report = json.loads(Path(source).read_text(encoding="utf-8"))
    results = report["results"]
    labels = ["All inputs", "Exclude SpO2", "No numeric\nmissing flags"]
    colors = ["#2563eb", "#00897b", "#cc6e18"]
    fig, axes = plt.subplots(1, 3, figsize=(15, 5.2))
    for ax, field, title in [
        (axes[0], "accuracy", "Grouped nested-validation accuracy"),
        (axes[1], "urgent_recall_levels_1_2", "Recall of urgent KTAS levels 1/2")]:
        values = [r["nested_cv"]["metrics"][field] * 100 for r in results]
        bars = ax.bar(labels, values, color=colors, width=.65)
        ax.bar_label(bars, labels=[f"{v:.2f}%" for v in values], padding=4, fontsize=10)
        ax.set_ylim(0, 100)
        ax.set_title(title, fontsize=12, pad=12)
        ax.set_ylabel("Percent")
        ax.grid(axis="y", alpha=.15)
        ax.set_axisbelow(True)
    ax = axes[2]
    x = np.arange(len(results))
    for idx, color in enumerate(["#64748b", "#b09ac6"]):
        values = [r["site_transfer"][idx]["metrics"]["accuracy"] * 100 for r in results]
        bars = ax.bar(x + (idx - .5) * .35, values, width=.35, color=color, label=f"Held-out hospital {idx+1}")
        ax.bar_label(bars, labels=[f"{v:.1f}" for v in values], padding=4, fontsize=9)
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 100)
    ax.set_title("Transfer to the other hospital", fontsize=12, pad=12)
    ax.set_ylabel("Exact-match accuracy (%)")
    ax.legend(loc="upper right", frameon=False, fontsize=9)
    ax.grid(axis="y", alpha=.15)
    ax.set_axisbelow(True)
    for ax in axes:
        ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle("RAKSHA: missing clinical data and hospital transfer", fontsize=17, fontweight="bold", y=.98)
    fig.text(.5, .02, "1,267 expert-KTAS records | Same grouped folds, training-only model selection | Exploratory, reused data; active model unchanged",
             ha="center", fontsize=9, color="#475569")
    fig.tight_layout(rect=[0, .06, 1, .91], w_pad=2)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=180, facecolor="white")
    plt.close(fig)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("../docs/DATASET_ROBUSTNESS_RESULTS.json"))
    parser.add_argument("--output", type=Path, default=Path("../docs/figures/dataset_robustness.png"))
    args = parser.parse_args()
    print(render(args.source, args.output))


if __name__ == "__main__":
    main()
