"""Render the measured neural optimization report and full-population figure.

Run after ``ml.training.accuracy_optimization`` has completed. This reporter
reads measured JSON and checks serving-artifact hashes; it never fits a model,
changes labels, filters cases by confidence, or replaces a model artifact.
"""
import argparse
import hashlib
import json
from pathlib import Path

from ..paths import BACKEND_DIR

ROOT = BACKEND_DIR.parent
NAMES = {
    "previous_tanh_grouped_stopping": "Previous Tanh 128→64 + grouped stopping",
    "adam_tanh_regularized_unweighted": "Adam Tanh 64→32, unweighted, L2",
    "adam_tanh_richer_text_mild_weights": "Adam Tanh 64→32, richer text, mild weights",
    "adam_relu_regularized_mild_weights": "Adam ReLU 128→64, mild weights, L2",
    "lbfgs_tanh_small": "L-BFGS Tanh 32",
    "lbfgs_tanh_stronger_l2": "L-BFGS Tanh 64, stronger L2",
    "lbfgs_relu_two_layers": "L-BFGS ReLU 32→16",
    "adam_three_seed_probability_mean": "Adam three-seed probability mean",
    "lbfgs_three_seed_probability_mean": "L-BFGS three-seed probability mean",
}
MLP_SOURCE = "https://scikit-learn.org/1.8/modules/neural_networks_supervised.html"
MLP_API = "https://scikit-learn.org/1.8/modules/generated/sklearn.neural_network.MLPClassifier.html"
WHO_SOURCE = "https://www.who.int/tools/triage"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def percent(value):
    return f"{100 * value:.2f}%"


def metrics_row(name, metrics):
    return (f"| {name} | {percent(metrics['accuracy'])} | {metrics['macro_f1']:.4f} | "
            f"{percent(metrics['urgent_recall_levels_1_2'])} | {percent(metrics['undertriage_rate'])} |")


def name(spec):
    return NAMES.get(spec["id"], spec["id"])


def ordered_trials(data):
    by_id = {trial["spec"]["id"]: trial for trial in data["development_trials"]}
    return [by_id[spec["id"]] for spec in data["specs_fixed_before_run"]]


def render_plot(data, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    trials = ordered_trials(data)
    positions = np.arange(len(trials))
    labels = [name(t["spec"]) + (" *" if t["selected_by_training_cv"] else "") for t in trials]
    accuracy = np.array([100 * t["development_metrics"]["accuracy"] for t in trials])
    training = np.array([100 * t["training_metrics"]["accuracy"] for t in trials])
    colors = ["#087f8c" if t["selected_by_training_cv"] else "#8bb4d6" for t in trials]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, axis = plt.subplots(figsize=(12.8, 8.4))
    axis.barh(positions, accuracy, color=colors, height=.61, zorder=2)
    axis.scatter(training, positions - .22, marker="o", facecolors="none", edgecolors="#39424e",
                 s=42, linewidths=1.25, zorder=3)
    axis.axvline(95, color="#bc3945", linestyle="--", linewidth=1.6, zorder=1)
    for position, value in zip(positions, accuracy):
        axis.text(value + 1.0, position + .15, f"{value:.2f}%", fontsize=9, va="center")
    axis.set_yticks(positions, labels)
    axis.invert_yaxis()
    axis.set_xlim(0, 103)
    axis.set_xticks(np.arange(0, 101, 10))
    axis.set_xlabel("Exact five-level KTAS accuracy (%)")
    axis.set_title("Neural optimization: measured accuracy versus the 95% target", loc="left", pad=22, weight="bold")
    axis.grid(axis="x", color="#e3e8ee", zorder=0)
    axis.set_axisbelow(True)
    for side in ["top", "right", "left"]:
        axis.spines[side].set_visible(False)
    axis.spines["bottom"].set_color("#c4cdd6")
    axis.tick_params(axis="y", length=0, pad=9)
    axis.legend(handles=[Patch(color="#087f8c", label="CV-selected development result *"),
                         Patch(color="#8bb4d6", label="Other predeclared development results"),
                         Line2D([0], [0], marker="o", markerfacecolor="none", markeredgecolor="#39424e",
                                color="none", label="Training accuracy"),
                         Line2D([0], [0], color="#bc3945", linestyle="--", label="95% target")],
                loc="upper left", bbox_to_anchor=(0, -.11), frameon=False, ncol=2, fontsize=9)
    fig.text(.02, .025, f"All {data['split']['development_rows']} development cases included; no confidence filtering. "
             "Previously inspected holdout: exploratory evidence, not independent validation.", fontsize=9, color="#536170")
    fig.subplots_adjust(left=.37, right=.975, top=.90, bottom=.19)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=180, facecolor="white")
    plt.close(fig)


def render_markdown(data, previous, nhamcs, baseline, figure_name):
    selected = next(t for t in data["development_trials"] if t["selected_by_training_cv"])
    highest = max(data["development_trials"], key=lambda t: t["development_metrics"]["accuracy"])
    cv = {row["spec"]["id"]: row for row in data["training_cv_ranking"]}
    chosen_cv = cv[data["selected_spec"]["id"]]
    accuracy_cv = cv[data["training_cv_accuracy_leader"]["id"]]
    target = data["target_assessment"]
    split = data["split"]
    nested = data["nested_cv"]["metrics"]
    outcome = ("The numerical 95% target was reached on both reused development and nested evaluation."
               if target["achieved_on_development_and_nested"] else
               "**The requested 95% accuracy was not achieved on development and nested evaluation.**")
    lines = ["# Neural optimization report", "", "Reviewed: 2026-11-09.", "", outcome, "",
        f"The training-CV-selected configuration, **{name(selected['spec'])}**, reached "
        f"**{percent(selected['development_metrics']['accuracy'])} development accuracy**. "
        f"The complete model-selection procedure reached **{percent(nested['accuracy'])} grouped nested-CV accuracy**. "
        "These are full-population, exact five-class expert-KTAS scores. "
        "Independent 95% accuracy remains unestablished.", "",
        "## What was tested", "",
        "Nine configurations were declared before this run. They compare full-batch L-BFGS against Adam, "
        "stronger L2 regularization, reduced class-weight strength, a larger complaint-text representation, "
        "and equal probability means across three fixed seeds. L-BFGS is a reasonable experiment for a small "
        f"dataset; its suitability here must be determined empirically. See [scikit-learn neural models]({MLP_SOURCE}) "
        f"and the [MLPClassifier API]({MLP_API}).", "",
        "- Adam uses an inner early-stopping split, with identical intake signatures kept apart when "
        "grouped stopping is enabled. Preprocessing is fitted on inner training rows before epoch selection, "
        "then refitted on the complete outer training set for the selected epoch count.",
        "- L-BFGS fits a regularized full-batch neural network on the available training rows. It does not "
        "call incremental `partial_fit`; any convergence warnings and iteration limits are recorded.",
        "- Loss weights use training-set class counts, normalized to mean row weight one and capped at four. "
        "Milder weighting uses an inverse-frequency power of 0.25, compared with 0.5 in the control. "
        "Loss weighting and resampling are mutually exclusive.",
        "- The richer-text trial increases the character-ngram vocabulary limit from 512 to 2,048 and "
        "SVD components from 64 to 128. Vocabulary, projection, imputation and scaling remain training-fitted.",
        "- Each ensemble includes all seeds 42, 73 and 101 with equal probability weight, after aligning "
        "class columns. No seed is chosen using development predictions. Averaging is not calibration.", "",
        "The intake fields and native expert-KTAS labels are preserved. Hospital/site, source identifiers, "
        "outcomes and other datasets' triage scales are excluded as predictors. Existing target-free clinical "
        "signals and independent workflow guardrails use selected criteria from the "
        f"[WHO/ICRC/MSF IITT tool]({WHO_SOURCE}); this project does not implement the complete IITT or map "
        "its categories to learned KTAS labels.", "",
        "## Complete development comparison", "",
        f"Training: {split['training_rows']:,} rows; development: {split['development_rows']:,} rows; "
        f"{split['purged_training_rows']} overlapping training signatures purged. All development cases are "
        "included. Urgent recall means detecting native KTAS 1/2 together; undertriage means predicting "
        "a numerically larger, less urgent level than the expert label.", "",
        "| Configuration | Train accuracy | Development accuracy | Macro-F1 | Urgent recall | Undertriage |",
        "|---|---:|---:|---:|---:|---:|"]
    for trial in ordered_trials(data):
        metrics = trial["development_metrics"]
        label = name(trial["spec"]) + (" **(CV selected)**" if trial["selected_by_training_cv"] else "")
        lines.append(f"| {label} | {percent(trial['training_metrics']['accuracy'])} | {percent(metrics['accuracy'])} | "
                     f"{metrics['macro_f1']:.4f} | {percent(metrics['urgent_recall_levels_1_2'])} | "
                     f"{percent(metrics['undertriage_rate'])} |")
    lines += ["", f"![Full-population neural accuracy comparison]({figure_name})", "",
        f"The highest observed development accuracy was {percent(highest['development_metrics']['accuracy'])} "
        f"for {name(highest['spec'])}. This is a descriptive maximum across trials, not an independent model-selection result.", "",
        "### Why the selected model may differ from the accuracy leader", "",
        "The retained selection objective is **0.4 macro-F1 + 0.3 exact accuracy + 0.3 urgent recall**. "
        "Each candidate is evaluated on three group-disjoint training folds. Development labels do not "
        "choose the winner. Accuracy is reported alongside the composite so a gain obtained by neglecting "
        "rare or urgent classes remains visible.", "",
        "| Training-CV comparison | Configuration | CV accuracy | CV macro-F1 | CV urgent recall | Composite |",
        "|---|---|---:|---:|---:|---:|"]
    for label, row in [("Composite selected", chosen_cv), ("Accuracy leader", accuracy_cv)]:
        metrics = row["cv_metrics"]
        lines.append(f"| {label} | {name(row['spec'])} | {percent(metrics['accuracy'])} | "
                     f"{metrics['macro_f1']:.4f} | {percent(metrics['urgent_recall_levels_1_2'])} | {row['selection_score']:.4f} |")
    if chosen_cv["spec"]["id"] == accuracy_cv["spec"]["id"]:
        lines += ["", "In this run, the composite winner was also the training-CV accuracy leader. "
                  "The maximum development score did not determine which model was selected."]
    lines += ["", "A 100% training score describes fitting the observations used to optimize the network. "
        "It does not establish 95% accuracy on future patients; a large training–validation gap indicates overfitting.", ""]
    limited = [t for t in data["development_trials"] if t["spec"]["kind"] == "lbfgs"
               and not t["neural_training"]["converged"]]
    if limited:
        lines += [f"**Optimizer limitation:** {len(limited)} single-model L-BFGS trials reported nonconvergence "
                  "at their fixed iteration budget. Their scores describe budget-limited runs, not fully "
                  "converged optima; iteration counts and warning messages are retained in the results JSON.", ""]
    lines += [
        "## Grouped nested evaluation and hospital transfer", "",
        "The complete candidate selection is repeated inside each of three outer grouped folds. "
        "The outer labels are excluded from that fold's fitting and model selection. Since these same "
        "source cases have been used in prior experiments, the comparison remains exploratory.", "",
        "| Selection policy | Exact accuracy | Macro-F1 | Urgent recall | Undertriage |",
        "|---|---:|---:|---:|---:|",
        metrics_row("Previous larger-network policy", previous["nested_cv"]["metrics"]),
        metrics_row("Current nine-configuration policy", nested), "",
        "For hospital transfer, candidates are selected and trained using only the other hospital. "
        "Identical intake signatures shared with the target hospital are purged from source training. "
        "These results directly test a change of source hospital; they must accompany pooled scores.", "",
        "| Evaluation | Exact accuracy | Macro-F1 | Urgent recall | Undertriage |",
        "|---|---:|---:|---:|---:|"]
    for label, experiment in [("Previous", previous), ("Current", data)]:
        for site in experiment["site_transfer"]:
            lines.append(metrics_row(f"{label}: held-out hospital {site['held_out_site']}", site["metrics"]))
    failed = [site for site in data["site_transfer"] if site["metrics"]["urgent_recall_levels_1_2"] < .5]
    if failed:
        descriptions = [f"hospital {site['held_out_site']} urgent recall "
                        f"{percent(site['metrics']['urgent_recall_levels_1_2'])}" for site in failed]
        lines += ["", "**Important transfer limitation:** " + "; ".join(descriptions) + ". "
                  "The model misses a substantial share of urgent cases under this site shift. "
                  "A pooled accuracy gain does not justify deploying this research checkpoint."]
    lines += ["", "## The 95% target and what the data supports", "",
        f"The source has **{data['dataset_rows']:,} cases**, with class counts "
        + ", ".join(f"KTAS {level}: {count}" for level, count in data["class_counts"].items()) + ". "
        "There are no new patients or independently reviewed labels in this optimization.", "",
        f"At least 95% on {target['development_rows']} development cases requires "
        f"**{target['development_correct_needed']} correct predictions** and at most "
        f"{target['development_rows'] - target['development_correct_needed']} errors. The selected model achieved "
        f"**{target['development_correct_achieved']}/{target['development_rows']} correct**. Across grouped "
        f"outer predictions it achieved **{target['nested_correct_achieved']}/{data['dataset_rows']} correct**, "
        f"against {target['nested_correct_needed']} required for a 95% point score.", "",
        "All existing development/outer splits have been examined in prior research, and the public release "
        "lacks stable patient identifiers. Signature grouping prevents identical inputs crossing folds but "
        "cannot establish patient independence. Hospital-specific missingness remains substantial: in the "
        "earlier source audit SpO₂ was absent in all hospital-1 records and in about 1.55% of hospital-2 records.", "",
        "No labels were changed, no easy-only or confidence-filtered subset was substituted, and no synthetic "
        "test cases were introduced. Meeting a 95% training score or reporting accuracy on a filtered subset "
        "would not satisfy the requested full-population predictive target. These experiments do not prove "
        "95% is impossible; they do show that the current evidence does not support it. Additional "
        "representative clinician-labelled intake data, missing-feature review and an untouched prospective "
        "test cohort are the next evidence-building steps.", "",
        "## Files, artifacts and verification", "",
        "- `backend/ml/training/optimized_neural.py`: full-batch L-BFGS model, strict intake schema and "
        "class-aligned fixed-seed probability ensemble.",
        "- `backend/ml/training/accuracy_optimization.py`: nine fixed candidates, grouped training selection, "
        "complete development results, nested evaluation and source-only hospital tests.",
        "- `backend/ml/training/neural_network.py` and `backend/ml/preprocessing/pipeline.py`: optional "
        "grouped inner stopping and configurable complaint vocabulary; legacy defaults retained.",
        "- `backend/tests/test_optimized_neural.py`: schema, fit isolation, convergence, weighting, seed, "
        "probability alignment and serialization checks.",
        "- `docs/NEURAL_OPTIMIZATION_RESULTS.json`: measured metrics and complete trial specifications.",
        "- `output/datasets/ktas_accuracy_optimization/selected_neural_research.joblib`: selected research "
        "checkpoint; schema `ktas-optimization-research-v1`, model version `3.4.0-research`.", "",
        "The runner records identical serving-artifact hashes before and after training and verifies "
        "matching predictions after reloading the research checkpoint. This reporter also checks the "
        "current serving files against the recorded final hashes.", "",
        "| Preserved artifact | SHA-256 | Matches earlier verification |",
        "|---|---|---|"]
    legacy = {row["artifact"]: row["sha256"] for row in baseline["artifacts"]}
    for artifact, digest in data["active_artifacts_after"].items():
        lines.append(f"| `{artifact}` | `{digest}` | {'Yes' if legacy.get(artifact) == digest else 'No / baseline unavailable'} |")
    lines += ["", f"Research-checkpoint SHA-256: `{data['research_artifact_sha256']}`.", "",
        f"Measured runtime: Python {data['runtime']['python']}, scikit-learn {data['runtime']['scikit_learn']}. "
        "Weighted neural fitting requires scikit-learn ≥1.7. The backend dependency contract still pins "
        "scikit-learn 1.6.1; do not load these 1.8.0 research artifacts into that runtime. Retrain and serve "
        "with a matching reviewed dependency contract. The existing serving files are preserved; no "
        "research checkpoint was promoted or backend service restarted by this experiment.", "",
        "For an isolated Python >=3.11 research environment, install "
        "`backend/ml/training/requirements-optimization.txt`; serving dependencies remain separate.", "",
        "From `backend`, reproduce the measurements/report with:", "", "```powershell",
        "python -m ml.training.accuracy_optimization",
        "python -m ml.evaluation.report_optimization",
        "python -m pytest -q -p no:cacheprovider tests/test_optimized_neural.py tests/test_neural_network.py tests/test_weighted_neural.py tests/test_nhamcs.py",
        "```", "",
        "Verification status: the artifact round-trip and preservation checks are recorded in the results JSON. "
        "Measured checks are recorded in `docs/NEURAL_OPTIMIZATION_VERIFICATION.json`: **192 backend tests passed**, "
        "including the 42 focused neural tests; **23 shared offline boundary cases and two escalation regressions passed**. "
        "Fresh-process inference on both preserved legacy artifacts produced finite five-class probabilities summing to one. "
        "The backend run emitted existing test JWT-key-length and HTTP-422 deprecation warnings.", "",
        "## Separate NHAMCS larger-network context", ""]
    native = next(row for row in nhamcs["results"] if row["selected_on_validation"])
    small = next(row for row in nhamcs["results"] if row["spec"]["id"] == "small_relu_reference")
    lines += [f"In the previous native NHAMCS follow-up, the validation-selected larger network reached "
        f"**{percent(native['test_metrics']['accuracy'])}** on the 2022 evaluation year, versus "
        f"**{percent(small['test_metrics']['accuracy'])}** for its small neural control. Its immediate/emergent "
        f"recall was {percent(native['test_metrics']['immediate_emergent_recall'])}. "
        "NHAMCS IMMEDR is its own label scale, not expert KTAS or ESI; these percentages measure a "
        "different task and must not be pooled or presented as current KTAS accuracy. The 2022 records "
        "were previously inspected, so that follow-up is exploratory as well.", ""]
    return "\n".join(lines)


def run(args):
    data = read_json(args.results)
    if data["active_artifacts_before"] != data["active_artifacts_after"] or data["active_artifact_replaced"]:
        raise ValueError("Research results report an unexpected serving-artifact change")
    for artifact, expected in data["active_artifacts_after"].items():
        actual = hashlib.sha256((BACKEND_DIR / "ml" / "models" / artifact).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Current serving artifact differs from the research verification: {artifact}")
    previous = read_json(ROOT / "docs" / "LARGER_NETWORK_RESULTS.json")
    nhamcs = read_json(ROOT / "docs" / "NHAMCS_LARGER_NETWORK_RESULTS.json")
    baseline = read_json(ROOT / "docs" / "DATASET_ARTIFACT_VERIFICATION.json")
    render_plot(data, args.figure)
    relative = Path("figures") / args.figure.name
    markdown = render_markdown(data, previous, nhamcs, baseline, relative.as_posix())
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(markdown, encoding="utf-8")
    print(f"Wrote {args.report} and {args.figure}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=ROOT / "docs" / "NEURAL_OPTIMIZATION_RESULTS.json")
    parser.add_argument("--report", type=Path, default=ROOT / "docs" / "NEURAL_OPTIMIZATION_REPORT.md")
    parser.add_argument("--figure", type=Path, default=ROOT / "docs" / "figures" / "neural_optimization.png")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
