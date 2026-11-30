"""Plot native NHAMCS held-out-year accuracy and the selected confusion matrix."""
import argparse
import json
from pathlib import Path


def render(source, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    report = json.loads(Path(source).read_text(encoding="utf-8"))
    rows = sorted(report["results"], key=lambda r: r["test_metrics"]["accuracy"])
    labels = {"logistic_regression": "Logistic regression", "balanced_logistic_regression": "Balanced logistic regression",
        "balanced_random_forest": "Balanced random forest", "hist_gradient_boosting": "Gradient boosting",
        "balanced_hist_gradient_boosting": "Balanced gradient boosting *", "neural_relu_adam": "Neural ReLU + Adam",
        "neural_tanh_adam": "Neural tanh + Adam"}
    selected = next(r for r in rows if r["selected_on_validation"])
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 6.2), gridspec_kw={"width_ratios": [1.25, 1]})
    values = [r["test_metrics"]["accuracy"] * 100 for r in rows]
    bars = axes[0].barh([labels[r["spec"]["id"]] for r in rows], values,
        color=["#00897b" if r["selected_on_validation"] else "#2563eb" for r in rows], height=.65)
    axes[0].bar_label(bars, labels=[f"{n:.2f}%" for n in values], padding=4, fontsize=10,
                      bbox={"facecolor": "white", "edgecolor": "none", "pad": .2})
    axes[0].axvline(report["majority_test_baseline"]["accuracy"] * 100, color="#b45309", linestyle="--",
                   label=f"Majority baseline: {report['majority_test_baseline']['accuracy']*100:.2f}%")
    axes[0].set_xlim(0, 100)
    axes[0].set_xlabel("2022 observed-visit accuracy (%)")
    axes[0].set_title("Seven fixed models: same untouched test year", fontsize=12, pad=12)
    axes[0].legend(loc="lower right", frameon=False, fontsize=9)
    axes[0].spines[["top", "right"]].set_visible(False)
    matrix = np.asarray(selected["test_metrics"]["confusion_matrix"]["matrix"], dtype=float)
    normalized = matrix / matrix.sum(axis=1, keepdims=True)
    axes[1].imshow(normalized, cmap="Blues", vmin=0, vmax=1)
    for i in range(5):
        for j in range(5):
            axes[1].text(j, i, f"{normalized[i,j]*100:.1f}%", ha="center", va="center",
                         color="white" if normalized[i,j]>.5 else "#0f172a", fontsize=9)
    axes[1].set_xticks(range(5), ["1", "2", "3", "4", "5"])
    axes[1].set_yticks(range(5), ["1 Immediate", "2 Emergent", "3 Urgent", "4 Semi-urgent", "5 Nonurgent"])
    axes[1].set_xlabel("Predicted NHAMCS level")
    axes[1].set_ylabel("Recorded NHAMCS level")
    axes[1].set_title("Validation-selected model: row-normalized errors", fontsize=11, pad=12)
    fig.suptitle("Another dataset: CDC NHAMCS temporal benchmark", fontsize=17, fontweight="bold", y=.99)
    fig.text(.5, .025, f"* Selected on 2021 before testing | 2022 test: {report['split']['test_rows']:,} visits | Native IMMEDR labels; separate from KTAS",
             ha="center", fontsize=9, color="#475569")
    fig.tight_layout(rect=[0, .07, 1, .92], w_pad=2.5)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=180, facecolor="white")
    plt.close(fig)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("../docs/NHAMCS_BENCHMARK_RESULTS.json"))
    parser.add_argument("--output", type=Path, default=Path("../docs/figures/nhamcs_benchmark.png"))
    args = parser.parse_args()
    print(render(args.source, args.output))


if __name__ == "__main__":
    main()
