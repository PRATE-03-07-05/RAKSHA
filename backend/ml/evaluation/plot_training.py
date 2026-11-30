"""Optional development chart: requires matplotlib; not imported by the API."""
import argparse
import json
from pathlib import Path

from ..paths import BACKEND_DIR, MODELS_DIR


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparison", type=Path, default=MODELS_DIR / "neural_network_comparison.json")
    parser.add_argument("--baseline", type=Path, default=BACKEND_DIR.parent / "docs/KTAS_BASELINE.json")
    parser.add_argument("--output", type=Path, default=BACKEND_DIR.parent / "docs/figures/ktas_neural_network_training.png")
    args = parser.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    report = json.loads(args.comparison.read_text(encoding="utf-8"))
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    if (baseline["dataset"]["sha256"] != report["dataset"]["sha256"]
            or baseline["split"]["test_source_rows"] != report["split"]["test_source_rows"]):
        parser.error("Baseline and neural report must use the same dataset and holdout rows")
    details = report["neural_training"]
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.8))
    fig.suptitle("RAKSHA: neural-network training and development results", fontsize=16, fontweight="bold")
    curve = details["validation_log_loss"]
    axes[0].plot(range(1, len(curve) + 1), curve, color="#2563eb", linewidth=2)
    axes[0].axvline(details["selected_epoch"], color="#d97706", linestyle="--",
                    label=f"Selected epoch {details['selected_epoch']}")
    axes[0].set(title="1. Choose epoch count on inner validation", xlabel="Search epoch", ylabel="Validation log loss")
    axes[0].legend(fontsize=9)
    curve = details["full_training_refit_loss"]
    axes[1].plot(range(1, len(curve) + 1), curve, color="#0f766e", linewidth=2)
    axes[1].set(title=f"2. Refit on all {report['split']['train_rows']:,} training rows", xlabel="Refit epoch",
                ylabel="Balanced training loss + L2 penalty")
    metrics = [baseline["test_metrics"], report["neural_test_metrics"], report["majority_test_metrics"]]
    x = np.arange(3)
    first = axes[2].bar(x - .19, [m["accuracy"] for m in metrics], .36, label="Accuracy", color="#2563eb")
    second = axes[2].bar(x + .19, [m["macro_f1"] for m in metrics], .36, label="Macro-F1", color="#0f766e")
    axes[2].bar_label(first, fmt="%.3f", fontsize=9, padding=3)
    axes[2].bar_label(second, fmt="%.3f", fontsize=9, padding=3)
    axes[2].set_xticks(x, ["Previous LR", "Neural MLP", "Majority"])
    axes[2].set(title="3. Compare the fixed development holdout", ylim=(0, .48), ylabel="Score")
    axes[2].legend(fontsize=9, loc="upper left")
    for ax in axes:
        ax.grid(axis="y", alpha=.18)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    fig.text(.5, .015, f"{report['split']['test_rows']} holdout records; reused development split. Research only; no independent clinical validation.",
             ha="center", fontsize=10, color="#475569")
    fig.tight_layout(rect=(0, .055, 1, .90), w_pad=2.5)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(args.output)


if __name__ == "__main__":
    main()
