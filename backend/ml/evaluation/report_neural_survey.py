"""Render the activation/optimizer audit from saved measurements."""
import argparse
import json
from pathlib import Path


def render(source, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    report = json.loads(Path(source).read_text(encoding="utf-8"))
    base = next(r for r in report["results"] if r["variant"] == "no_transfer")
    by_id = {r["spec"]["id"]: r for r in base["training_cv_ranking"]}
    ids = [s["id"] for s in report["specs_fixed_before_run"]]
    labels = [f"{s['activation'].replace('logistic', 'sigmoid').upper()}\n{s['solver'].upper()}" for s in report["specs_fixed_before_run"]]
    values = [by_id[name]["cv_accuracy"] * 100 for name in ids]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), gridspec_kw={"width_ratios": [1.6, 1]})
    colors = ["#2563eb" if name.endswith("adam") else "#94a3b8" for name in ids]
    bars = axes[0].bar(labels, values, color=colors, width=.7)
    axes[0].bar_label(bars, labels=[f"{v:.1f}%" for v in values], fontsize=9, padding=5)
    axes[0].set_title("KTAS training-only CV: same inputs and architecture", fontsize=11, pad=12)
    axes[0].set_ylabel("Mean exact accuracy (%)")
    new_labels = ["No\ntransfer", "Yale random\nfeatures", "Yale trained\nfeatures"]
    nested = [r["nested_cv"]["metrics"]["accuracy"] * 100 for r in report["results"]]
    bars = axes[1].bar(new_labels, nested, color=["#2563eb", "#64748b", "#00897b"], width=.65)
    axes[1].bar_label(bars, labels=[f"{v:.2f}%" for v in nested], fontsize=10, padding=5)
    axes[1].set_title("Nested evaluation of neural model selection", fontsize=11, pad=12)
    axes[1].set_ylabel("Pooled exact accuracy (%)")
    for ax in axes:
        ax.set_ylim(0, 100)
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=.15)
        ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle("RAKSHA neural networks: activation, optimizer and new-dataset experiments", fontsize=15, fontweight="bold", y=.99)
    fig.text(.5, .025, "ReLU / tanh / sigmoid × Adam / momentum SGD | Same grouped folds | Reused KTAS data; no active model replacement",
             ha="center", fontsize=9, color="#475569")
    fig.tight_layout(rect=[0, .07, 1, .91], w_pad=2)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=180, facecolor="white")
    plt.close(fig)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("../docs/NEURAL_SURVEY_RESULTS.json"))
    parser.add_argument("--output", type=Path, default=Path("../docs/figures/neural_survey.png"))
    args = parser.parse_args()
    print(render(args.source, args.output))


if __name__ == "__main__":
    main()
