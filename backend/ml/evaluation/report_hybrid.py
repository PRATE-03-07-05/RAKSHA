"""Render measured heterogeneous KTAS combinations without fitting models.

Run after ml.training.hybrid_experiments completes. Only the Markdown report
and figure are written; labels, checkpoints and serving artifacts stay intact.
"""
import argparse
import hashlib
import json
from pathlib import Path

from ..paths import BACKEND_DIR

ROOT = BACKEND_DIR.parent
NAMES = {
    "base_rich_lr": "Word + character logistic regression",
    "base_svm": "RBF support-vector machine",
    "base_extra_trees": "ExtraTrees",
    "base_vitals_hgb": "Vitals/context gradient boosting",
    "base_neural": "Standard neural network",
    "base_ordinal_neural": "Ordinal neural network (four heads)",
    "equal_vote_all": "Equal vote: all six experts",
    "text_kernel_neural_vote": "Equal vote: text + SVM + neural",
    "oof_weighted_blend": "OOF learned weighted blend",
    "oof_stacking_c03": "OOF stacking, C=0.3",
    "oof_stacking_c3": "OOF stacking, C=3",
}
SOURCES = {
    "stacking": "https://scikit-learn.org/1.8/modules/generated/sklearn.ensemble.StackingClassifier.html",
    "voting": "https://scikit-learn.org/1.8/modules/generated/sklearn.ensemble.VotingClassifier.html",
    "isotonic": "https://scikit-learn.org/1.8/modules/generated/sklearn.isotonic.isotonic_regression.html",
    "slsqp": "https://docs.scipy.org/doc/scipy/reference/optimize.minimize-slsqp.html",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def percent(value):
    return f"{100 * value:.2f}%"


def name(spec):
    return NAMES.get(spec["id"], spec["id"])


def ordered_trials(data):
    trials = {row["spec"]["id"]: row for row in data["development_trials"]}
    return [trials[policy["id"]] for policy in data["protocol"]["policies_fixed_before_run"]]


def metrics_row(label, metrics):
    return (f"| {label} | {percent(metrics['accuracy'])} | {metrics['macro_f1']:.4f} | "
            f"{percent(metrics['urgent_recall_levels_1_2'])} | {percent(metrics['undertriage_rate'])} |")


def render_plot(data, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    trials = ordered_trials(data)
    selected_id = data["selected_policy"]["id"]
    positions = np.arange(len(trials))
    labels = [name(t["spec"]) + (" *" if t["spec"]["id"] == selected_id else "") for t in trials]
    accuracy = [100 * t["metrics"]["accuracy"] for t in trials]
    urgent = [100 * t["metrics"]["urgent_recall_levels_1_2"] for t in trials]
    fills = ["#087f8c" if t["spec"]["id"] == selected_id else "#8bb4d6" for t in trials]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, axis = plt.subplots(figsize=(13.2, 9.2))
    axis.barh(positions, accuracy, color=fills, height=.60, zorder=2)
    axis.scatter(urgent, positions - .20, color="#273647", s=30, marker="D", zorder=3)
    axis.axvline(95, color="#bc3945", linestyle="--", linewidth=1.5)
    for y, value in zip(positions, accuracy):
        axis.text(value + .9, y + .15, f"{value:.2f}%", va="center", fontsize=9)
    axis.set_yticks(positions, labels)
    axis.invert_yaxis()
    axis.set_xlim(0, 103)
    axis.set_xticks(np.arange(0, 101, 10))
    axis.set_xlabel("Development-set score (%)")
    axis.set_title("Complementary models and combinations: accuracy and urgent recall", loc="left", pad=23, weight="bold")
    axis.grid(axis="x", color="#e3e8ee")
    axis.set_axisbelow(True)
    axis.tick_params(axis="y", length=0, pad=9)
    for side in ["top", "right", "left"]:
        axis.spines[side].set_visible(False)
    axis.spines["bottom"].set_color("#c4cdd6")
    axis.legend(handles=[Patch(color="#087f8c", label="CV-selected accuracy *"),
                         Patch(color="#8bb4d6", label="Other fixed-policy accuracies"),
                         Line2D([0], [0], marker="D", linestyle="none", color="#273647", label="KTAS 1/2 recall"),
                         Line2D([0], [0], color="#bc3945", linestyle="--", label="95% accuracy target")],
                loc="upper left", bbox_to_anchor=(0, -.09), ncol=2, frameon=False, fontsize=9)
    fig.text(.02, .024, f"All {data['split']['development_rows']} development cases retained. * Selected using training CV. "
             "Reused holdout: exploratory, not independent validation.", color="#536170", fontsize=9)
    fig.subplots_adjust(left=.34, right=.975, top=.90, bottom=.17)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=180, facecolor="white")
    plt.close(fig)


def render_report(data, previous, figure_name, verification=None, convergence_warning=False):
    selected_id = data["selected_policy"]["id"]
    selected = next(row for row in data["development_trials"] if row["spec"]["id"] == selected_id)
    best = max(data["development_trials"], key=lambda row: row["metrics"]["accuracy"])
    ranking = {row["spec"]["id"]: row for row in data["training_cv_ranking"]}
    chosen_cv = ranking[selected_id]
    neural_cv = ranking["base_neural"]
    accuracy_cv = ranking[data["training_cv_accuracy_leader"]["id"]]
    nested = data["nested_cv"]["metrics"]
    fixed = next(row["metrics"] for row in data["nested_cv"]["fixed_policy_metrics"]
                 if row["policy"]["id"] == selected_id)
    target = data["target_assessment"]
    split = data["split"]
    folds = data["protocol"]["folds"]
    numerical_target = target["numerical_target_met_on_development_and_nested"]
    outcome = ("The numerical 95% point target was reached on both reused development and nested evaluation."
               if numerical_target else "**The requested 95% accuracy was not achieved on development and nested evaluation.**")
    lines = ["# Hybrid combination experiment report", "", "Reviewed: 2026-11-09.", "", outcome, "",
        f"Training cross-validation selected **{name(data['selected_policy'])}**. Its exact five-class "
        f"expert-KTAS development accuracy is **{percent(selected['metrics']['accuracy'])}**, with urgent "
        f"KTAS 1/2 recall **{percent(selected['metrics']['urgent_recall_levels_1_2'])}**. "
        f"The **entire policy-selection procedure** achieved **{percent(nested['accuracy'])}** in grouped "
        "nested evaluation. These are different evaluations: the development result belongs to the "
        "single policy chosen on the development-training set; nested accuracy pools predictions from "
        "policies chosen independently inside each outer training fold. Independent 95% performance "
        "remains unestablished.", "",
        "## Techniques and combinations implemented", "",
        "Six complementary experts feed eleven predeclared policies. The experiment preserves the "
        "original expert KTAS 1–5 target, the eleven reviewed intake fields and every evaluation case.", "",
        "| Expert | What it adds |",
        "|---|---|",
        "| Standard neural network | Tanh 128→64 MLP, partial inverse-frequency loss weights, isolated grouped early stopping |",
        "| Ordinal neural network | Four binary MLP heads learn P(KTAS > k), k=1…4, with distinct fixed seeds and training-only weights |",
        "| Rich logistic regression | English word/bigram and character-ngram complaint TF-IDF plus numeric and context features |",
        "| RBF SVM | Nonlinear kernel boundaries; normalized one-vs-rest decision margins are explicitly uncalibrated score surrogates |",
        "| ExtraTrees | Randomized tree ensemble with 300 trees and minimum leaf size 3 |",
        "| Vitals/context gradient boosting | Excludes SpO₂, complaint text and raw numeric missing flags to test a different dependence on hospital-specific inputs |", "",
        "The ordinal heads' cumulative scores can cross. A per-row bounded, nonincreasing "
        f"[isotonic projection]({SOURCES['isotonic']}) reconciles them before differences produce five class "
        "probabilities. The projection operates on four predictions; it does not fit evaluation labels "
        "or assign KTAS labels from workflow rules.", "",
        "Optional arithmetic inputs are HR/SBP, SBP−DBP and (SBP+2×DBP)/3. Missing measurements remain "
        "unknown, and zero/nonpositive systolic pressure cannot become a valid ratio. These arithmetic "
        "features do not implement a validated clinical risk score.", "",
        "The vitals/context expert still receives derived clinical signals and their unknown-value "
        "indicators. Removing raw numeric missing flags does not make that expert independent of all "
        "missingness information or hospital-specific shortcuts.", "",
        "The five combined policies are:", "",
        "1. Equal probability mean of all six experts.",
        "2. Equal mean of rich logistic regression, SVM and the standard neural network.",
        "3. A nonnegative, sum-to-one blend learned from grouped training-only out-of-fold (OOF) predictions. "
        "It minimizes training OOF log loss plus a fixed 0.01 shrinkage penalty toward uniform weights "
        f"using [SciPy SLSQP]({SOURCES['slsqp']}). Invalid optimization results fall back to uniform weights.",
        "4. A logistic stacking model with C=0.3, trained on concatenated log scores from OOF experts.",
        "5. A second fixed stacking model with C=3.", "",
        f"The combination designs follow the principles of [soft voting]({SOURCES['voting']}) and "
        f"[cross-validated stacking]({SOURCES['stacking']}). This project uses explicit grouped "
        "cross-fitting rather than the estimators' default random/internal folds. Voting, projection "
        "and stacking do not establish probability calibration, particularly for normalized SVM margins.", "",
        "## Complete development results", "",
        f"Training has {split['training_rows']:,} cases and the reused development set has "
        f"{split['development_rows']} cases; {split['purged_training_rows']} training rows sharing an "
        "intake signature with development were purged. The table includes all eleven fixed policies. "
        "Urgent recall means detecting native KTAS 1/2 together. Undertriage means predicting a less "
        "urgent, numerically larger KTAS level than the expert label.", "",
        "| Policy | Development accuracy | Macro-F1 | Urgent recall | Undertriage |",
        "|---|---:|---:|---:|---:|"]
    for row in ordered_trials(data):
        label = name(row["spec"]) + (" **(CV selected)**" if row["spec"]["id"] == selected_id else "")
        lines.append(metrics_row(label, row["metrics"]))
    lines += ["", f"![All-case development accuracy and urgent recall]({figure_name})", "",
        f"The maximum development accuracy among these policies is {percent(best['metrics']['accuracy'])} "
        f"for {name(best['spec'])}. It is a descriptive maximum, not a reason to reselect a policy after "
        "examining development labels.", "",
        "### Training-CV selection", "",
        "The retained objective is **0.4 macro-F1 + 0.3 exact accuracy + 0.3 urgent recall**. "
        "The same held-out training folds are used for every policy, including the neural control.", "",
        "| Comparison | Policy | CV accuracy | CV macro-F1 | CV urgent recall | Composite |",
        "|---|---|---:|---:|---:|---:|"]
    for label, row in [("Selected composite", chosen_cv), ("Accuracy leader", accuracy_cv), ("Neural control", neural_cv)]:
        metrics = row["metrics"]
        lines.append(f"| {label} | {name(row['spec'])} | {percent(metrics['accuracy'])} | "
                     f"{metrics['macro_f1']:.4f} | {percent(metrics['urgent_recall_levels_1_2'])} | {row['selection_score']:.4f} |")
    delta = 100 * (chosen_cv["metrics"]["accuracy"] - neural_cv["metrics"]["accuracy"])
    lines += ["", f"The selected policy changes same-fold CV accuracy by {delta:+.2f} percentage points "
        "relative to the neural control. This is a training-selection comparison, not an untouched "
        "test result. " + ("The composite winner and training-CV accuracy leader are the same policy."
                          if chosen_cv["spec"]["id"] == accuracy_cv["spec"]["id"] else
                          "The composite winner differs from the training-CV accuracy leader because macro-F1 and urgent recall also contribute."), "",
        "## Three levels of leakage control", "",
        f"1. **Outer evaluation: {folds['outer_selection_audit']} grouped folds.** Each outer holdout is "
        "excluded from expert fitting, fusion fitting and policy selection for that fold.",
        f"2. **Policy selection: {folds['policy_selection']} grouped folds inside each outer training "
        "set.** Held-out selection-fold labels score complete candidate policies; they do not fit "
        "that fold's blend weights or stacking coefficients.",
        f"3. **Expert OOF generation: {folds['meta_expert_crossfit']} grouped folds inside each "
        "policy-selection training subset.** Each row's meta-training scores come from experts that "
        "did not train on its group. Blend weights and stackers are fitted only on these source OOF "
        "scores and source labels. Experts are then refitted on that source subset to predict the "
        "policy-selection holdout.", "",
        "After a policy is chosen, expert OOF generation and fusion fitting are repeated using only "
        "the available outer source data. Hospital-transfer runs repeat the same process using only "
        "the other hospital. Recorded overlap counts are zero, and each OOF row is predicted exactly "
        "once. All learned preprocessing stays within its training context. Grouping identical full "
        "intake signatures is a partial safeguard; stable patient identifiers are unavailable.", "",
        "## Nested evaluation and hospital transfer", "",
        "| Selection procedure | Exact accuracy | Macro-F1 | Urgent recall | Undertriage |",
        "|---|---:|---:|---:|---:|",
        metrics_row("Previous nine-configuration neural selection", previous["nested_cv"]["metrics"]),
        metrics_row("Current eleven-policy hybrid selection", nested), "",
        "The current row measures the full selection procedure, allowing a different chosen policy "
        "in each outer fold. It is not simply the initial development-selected policy evaluated once "
        "on all rows. JSON also retains each fixed policy's outer scores for descriptive inspection.", "",
        f"Keeping the initial {name(data['selected_policy'])} policy fixed gives a descriptive "
        f"outer accuracy of {percent(fixed['accuracy'])} and urgent recall of "
        f"{percent(fixed['urgent_recall_levels_1_2'])}. That result does not replace the "
        "full selection audit above or justify choosing a policy after inspecting outer outcomes.", "",
        "| Held-out hospital | Source-selected policy | Accuracy | Macro-F1 | Urgent recall | Undertriage |",
        "|---|---|---:|---:|---:|---:|"]
    for site in data["site_transfer"]:
        metrics = site["metrics"]
        urgent = percent(metrics["urgent_recall_levels_1_2"])
        urgent = f"**{urgent}**" if metrics["urgent_recall_levels_1_2"] < .5 else urgent
        lines.append(f"| {site['held_out_site']} | {name(site['selected_policy'])} | {percent(metrics['accuracy'])} | "
                     f"{metrics['macro_f1']:.4f} | {urgent} | {percent(metrics['undertriage_rate'])} |")
    failures = [site for site in data["site_transfer"] if site["metrics"]["urgent_recall_levels_1_2"] < .5]
    if failures:
        description = "; ".join(f"hospital {s['held_out_site']}: urgent recall "
                                f"{percent(s['metrics']['urgent_recall_levels_1_2'])}" for s in failures)
        lines += ["", f"**Hospital-shift failure remains: {description}.** These source-selected models "
                  "miss more than half of urgent cases under that shift. Better pooled accuracy does "
                  "not establish adequate deployment performance."]
    fusion = data["development_training_audit"]["fusion"]
    lines += ["", "### Learned blend weights", "",
        "These weights are fitted on source-training OOF predictions for the development comparison. "
        "Each outer/site run refits its own weights. They are combination parameters, not causal "
        "feature importance or individual patient explanations.", "",
        "| Expert | Global source-OOF weight |", "|---|---:|"]
    for expert, weight in fusion["blend_weights"].items():
        lines.append(f"| {NAMES.get('base_' + expert, expert)} | {percent(weight)} |")
    diagnostics = fusion["blend_optimizer"]
    lines += ["", f"SLSQP success: **{diagnostics['optimizer_success']}**; uniform fallback used: "
        f"**{diagnostics['used_uniform_fallback']}**. Zero or small neural weights, if observed, mean "
        "the trained combination relied more heavily on other experts; they do not demonstrate a "
        "standalone neural gain.", "",
        "## What the 95% target requires", "",
        f"The original dataset contains **{data['dataset_rows']:,} expert-labelled KTAS cases**. "
        "Class counts are " + ", ".join(f"KTAS {label}: {count}" for label, count in data["class_counts"].items()) + ". "
        "Rare-class performance therefore rests on small samples. There are no new patients or "
        "independently reviewed labels in this run.", "",
        f"On the {split['development_rows']} development cases, at least 95% requires "
        f"**{target['development_correct_needed']} correct predictions** and at most "
        f"{split['development_rows'] - target['development_correct_needed']} errors. The selected policy "
        f"achieved **{target['development_correct_achieved']}/{split['development_rows']} correct**. "
        f"The outer selection procedure achieved **{target['nested_correct_achieved']}/{data['dataset_rows']} "
        f"correct**, against {target['nested_correct_needed']} required for a 95% point score.", "",
        "All source cases and existing holdouts have been inspected in earlier work. Even fully "
        "nested scoring here remains exploratory evidence on that reused source population. It "
        "cannot establish independent patient-level or prospective Indian community-care performance. "
        "No original labels were changed, no alternative triage scales were merged, and no "
        "confidence-filtered or synthetic test set was substituted. More representative "
        "clinician-labelled intake data, source-missingness review and an untouched prospective "
        "test cohort are needed before making a 95% deployment claim.", "",
        "## Files, artifacts and reproduction", "",
        "- `backend/ml/training/hybrid_models.py`: strict intake experts, richer text and arithmetic features.",
        "- `backend/ml/training/ordinal_neural.py`: four threshold heads and label-free monotone projection.",
        "- `backend/ml/training/hybrid_fusion.py`: grouped OOF generation, learned blend, stacking and frozen predictor.",
        "- `backend/ml/training/hybrid_experiments.py`: fixed policies, three-level selection audit, development and hospital tests.",
        "- `docs/HYBRID_COMBINATION_RESULTS.json`: complete measured specifications, scores, folds and fitting diagnostics.",
        "- `output/datasets/ktas_hybrid_combinations/selected_hybrid_research.joblib`: "
        "version `3.5.0-research`, separate schema `ktas-hybrid-research-v1`; not promoted to serving.", "",
        "The runner verifies matching predictions after checkpoint reload and identical active-model "
        "hashes before and after training. The reporter rechecks current serving files against those "
        "recorded hashes.", "",
        "| Preserved artifact | SHA-256 |", "|---|---|"]
    for artifact, sha in data["active_artifacts_after"].items():
        lines.append(f"| `{artifact}` | `{sha}` |")
    lines += ["", f"Research checkpoint SHA-256: `{data['research_artifact_sha256']}`.", "",
        f"Measured runtime: Python {data['runtime']['python']}, scikit-learn {data['runtime']['scikit_learn']}. "
        "No new training dependency was installed and the backend requirement pins remain unchanged. "
        "Weighted neural fitting requires scikit-learn ≥1.7; the backend currently pins 1.6.1, so "
        "these measured research artifacts require matching reviewed training/serving versions and "
        "must not be copied directly into that older runtime. Workflow escalation rules remain "
        "independent of the five-level model output.", "",
        "From `backend`:", "", "```powershell", "python -m ml.training.hybrid_experiments",
        "python -m ml.evaluation.report_hybrid", "```", "",
        "Verification: model round-trip and artifact preservation are recorded in the results JSON.", ""]
    if verification and "backend_tests" in verification:
        tests = verification["backend_tests"]
        lines += [f"The recorded full backend suite passed **{tests['passed']} tests**, including "
                  f"**{tests['new_hybrid_and_ordinal_tests']} new hybrid/ordinal tests**, in "
                  f"{tests['elapsed_seconds']:.2f} seconds. It reported {tests['warnings']} warnings: "
                  f"{tests['warning_context']} Exact outcomes are retained in "
                  "`docs/HYBRID_COMBINATION_VERIFICATION.json`.", "", "```powershell", tests["command"], "```", ""]
    else:
        lines += ["Completed focused/full-suite test outcomes are recorded separately in the final delivery; "
                  "this reporter does not invent test or build results.", ""]
    if convergence_warning:
        lines += ["Optimization caveat: `output/hybrid_combinations.log` contains convergence warnings "
                  "from some logistic fits reaching their iteration budget. Their measured predictions "
                  "remain included; this report does not claim that every expert/stacking fit converged.", ""]
    return "\n".join(lines)


def run(args):
    data = read_json(args.results)
    if data["active_artifact_replaced"] or data["active_artifacts_before"] != data["active_artifacts_after"]:
        raise ValueError("Unexpected active-artifact change in hybrid results")
    if not data["artifact_roundtrip_predictions_match"]:
        raise ValueError("Hybrid checkpoint round-trip was not verified")
    for artifact, expected in data["active_artifacts_after"].items():
        current = hashlib.sha256((BACKEND_DIR / "ml" / "models" / artifact).read_bytes()).hexdigest()
        if current != expected:
            raise ValueError(f"Serving artifact changed after hybrid research verification: {artifact}")
    checkpoint = ROOT / "output" / "datasets" / "ktas_hybrid_combinations" / "selected_hybrid_research.joblib"
    if checkpoint.exists() and hashlib.sha256(checkpoint.read_bytes()).hexdigest() != data["research_artifact_sha256"]:
        raise ValueError("Hybrid research checkpoint hash no longer matches its results JSON")
    previous = read_json(ROOT / "docs" / "NEURAL_OPTIMIZATION_RESULTS.json")
    verification_path = ROOT / "docs" / "HYBRID_COMBINATION_VERIFICATION.json"
    verification = data.get("verification") or (read_json(verification_path) if verification_path.exists() else None)
    log_path = ROOT / "output" / "hybrid_combinations.log"
    convergence_warning = log_path.exists() and "ConvergenceWarning" in log_path.read_text(encoding="utf-8", errors="replace")
    markdown = render_report(data, previous, (Path("figures") / args.figure.name).as_posix(), verification, convergence_warning)
    render_plot(data, args.figure)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(markdown, encoding="utf-8")
    print(f"Wrote {args.report} and {args.figure}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=ROOT / "docs" / "HYBRID_COMBINATION_RESULTS.json")
    parser.add_argument("--report", type=Path, default=ROOT / "docs" / "HYBRID_COMBINATION_REPORT.md")
    parser.add_argument("--figure", type=Path, default=ROOT / "docs" / "figures" / "hybrid_combination.png")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
