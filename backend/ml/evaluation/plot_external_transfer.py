"""Plot the fixed external-transfer experiment from stored results."""
import argparse
import json
from pathlib import Path


def render(source, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    report = json.loads(Path(source).read_text(encoding="utf-8"))
    labels = ["Current\ninputs", "Random\nfeatures", "Iran-trained\nfeatures"]
    colors = ["#2563eb", "#64748b", "#00897b"]
    fig, axes = plt.subplots(1, 3, figsize=(14, 5))
    for ax, field, title in zip(axes,
            ["accuracy", "urgent_recall_levels_1_2", "undertriage_rate"],
            ["KTAS accuracy (higher is better)", "KTAS urgent recall (higher is better)", "KTAS undertriage (lower is better)"]):
        values = [r["nested_cv"]["metrics"][field] * 100 for r in report["results"]]
        bars = ax.bar(labels, values, color=colors, width=.65)
        ax.bar_label(bars, labels=[f"{value:.2f}%" for value in values], padding=5, fontsize=11)
        ax.set_ylim(0, 100)
        ax.set_title(title, fontsize=11, pad=12)
        ax.set_ylabel("Percent")
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=.15)
        ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle("New open dataset: transfer helps recall, with accuracy and undertriage trade-offs", fontsize=15, fontweight="bold", y=.99)
    fig.text(.5, .02, "1,267 KTAS records | Identical grouped nested folds | Native source labels stay separate | Reused data; active model unchanged",
             fontsize=9, color="#475569", ha="center")
    fig.tight_layout(rect=[0, .07, 1, .90], w_pad=2)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=180, facecolor="white")
    plt.close(fig)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("../docs/EXTERNAL_TRANSFER_RESULTS.json"))
    parser.add_argument("--output", type=Path, default=Path("../docs/figures/external_transfer.png"))
    args = parser.parse_args()
    print(render(args.source, args.output))


if __name__ == "__main__":
    main()
