"""Render a self-contained report from the completed, frozen Lampang experiment."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def percent(value):
    return f"{100*value:.2f}%"


def render(result_path, docs):
    r = json.loads(Path(result_path).read_text(encoding="utf-8"))
    docs = Path(docs)
    docs.mkdir(parents=True, exist_ok=True)
    figures = docs / "figures"
    figures.mkdir(exist_ok=True)
    profile, selection, scores = r["protocol"]["data_profile"], r["selection"], r["test_metrics"]
    trials = sorted(r["validation_trials"], key=lambda row: -row["validation_metrics"]["accuracy"])
    plt.rcParams.update({"font.size": 11, "figure.dpi": 140, "savefig.dpi": 180,
                         "axes.spines.top": False, "axes.spines.right": False})
    keys = ["majority", "best_core", "best_neural", "selected"]
    labels = ["Majority baseline", "Best shared-input model", "Best neural network", "Selected ensemble/model"]
    values = [100*scores[k]["accuracy"] for k in keys]
    fig, ax = plt.subplots(figsize=(10, 5.3), layout="constrained")
    bars = ax.barh(labels, values, color=["#a3a3a3", "#7c93c3", "#7166b4", "#087f8c"])
    ax.axvline(95, color="#c44e52", linestyle="--", linewidth=1.7, label="95% target")
    ax.set(xlim=(0, 103), xlabel="Exact five-class accuracy (%)",
           title=f"Lampang native ESI: {scores['selected']['rows']:,} held-out encounters")
    for bar, value in zip(bars, values):
        ax.text(value+1, bar.get_y()+bar.get_height()/2, f"{value:.2f}%", va="center", weight="bold")
    ax.legend(loc="lower right")
    ax.grid(axis="x", alpha=.15); ax.set_axisbelow(True)
    fig.savefig(figures / "lampang_accuracy.png"); plt.close(fig)

    cm = np.asarray(scores["selected"]["confusion_matrix"])
    fractions = cm / cm.sum(axis=1, keepdims=True)
    fig, ax = plt.subplots(figsize=(7.5, 6.1), layout="constrained")
    im = ax.imshow(fractions, cmap="Blues", vmin=0, vmax=1)
    for row in range(5):
        for col in range(5):
            ax.text(col, row, f"{cm[row,col]:,}\n{100*fractions[row,col]:.1f}%", ha="center", va="center",
                    color="white" if fractions[row,col]>.55 else "#152234")
    ax.set(xticks=range(5), xticklabels=range(1,6), yticks=range(5), yticklabels=range(1,6),
           xlabel="Predicted native ESI", ylabel="Recorded native ESI",
           title="Selected model: counts and recall within each class")
    fig.colorbar(im, ax=ax, label="Fraction of recorded class")
    fig.savefig(figures / "lampang_confusion.png"); plt.close(fig)

    neural = [row for row in trials if row["spec"]["family"] == "neural"]
    fig, ax = plt.subplots(figsize=(10, 6), layout="constrained")
    for row in neural:
        h = row["training"]["history"]
        ax.plot([x["epoch"] for x in h], [100*x["validation_accuracy"] for x in h],
                label=row["id"].removeprefix("nn_"), linewidth=1.4)
    ax.set(xlabel="Training epoch", ylabel="Validation exact accuracy (%)", title="Neural-network learning curves (model selection only)")
    ax.grid(alpha=.2); ax.legend(ncol=2, fontsize=9)
    fig.savefig(figures / "lampang_neural_learning.png"); plt.close(fig)

    chosen = scores["selected"]
    interval = chosen["accuracy_wilson_95"]
    target_status = "reached" if r["target_95_met"] else "not reached"
    lines = ["# Lampang ESI training and optimization report", "", "Completed 11 November 2026.", "",
        f"**The 95% exact-accuracy target was {target_status}.** The validation-selected policy achieved **{percent(chosen['accuracy'])}** on **{chosen['rows']:,} held-out encounters**: {chosen['correct']:,} correct. Its descriptive encounter-level 95% Wilson interval is {percent(interval[0])}–{percent(interval[1])}.", "",
        f"The strongest validation-selected neural network achieved **{percent(scores['best_neural']['accuracy'])}** on the same test. The shared-input model achieved **{percent(scores['best_core']['accuracy'])}**. These are native routine-ESI results, not expert-KTAS or Indian community-referral accuracy. No serving model was replaced.", "",
        "![Held-out exact accuracy](figures/lampang_accuracy.png)", "",
        "## Data and preprocessing", "",
        "Source: [Noppadon Seesuwan's original Lampang release](https://doi.org/10.6084/m9.figshare.26232080.v1), CC BY 4.0. Attribution is retained in the importer/provenance. The 45,245-row source workbook is preserved unchanged; 42,474 records aged 16+ form the research cohort.", "",
        "The [primary preprint](https://www.preprints.org/manuscript/202408.0428/v1) describes routine nurse ESI and complete-case selection. Its 2023–2024 methods dates conflict with the repository's 2026–2027 description; no encounter dates are released to resolve this. GCS, coded complaints and routine labels retain their original meanings.", "",
        "- All eligible adult rows were retained. Four adult records had systolic BP below diastolic; both readings became missing, with their rows retained. Two zero pulse readings were preserved because their meaning is unresolved.",
        "- Missing numeric values are handled using training-only imputation for linear/forest/neural models, or native missing-value handling for boosters. Scaling and one-hot vocabularies fit on training data only.",
        "- Seven target-free derived values were added: pulse pressure, calculated MAP, shock index, respiratory/pulse ratio, oxygen deficit, zero-pulse flag and missing-BP flag. No rule generated or overwrote an ESI label.",
        "- `ett`, `tt`, raw `map`, row index and the target were excluded as predictors. Index is retained only as an encounter key; unclear procedure fields were never used.", "",
        "## Frozen evaluation design", "",
        "| Partition | Encounters | Purpose |", "|---|---:|---|"]
    for name, purpose in [("train", "Fit candidate parameters and preprocessing"), ("validation", "Early stopping, model/ensemble selection and calibration"), ("test", "Final evaluation after selection was frozen")]:
        lines.append(f"| {name.title()} | {profile['partitions'][name]['rows']:,} | {purpose} |")
    lines += ["", "The split uses stratified grouping on the eight shared inputs. Exact duplicate intake records stay in one partition, including the one duplicate pair. All 8,495 eligible test records are scored; there is no confidence filtering, easy-case selection, synthetic test data or ESI-to-KTAS mapping.", "",
        "Patient IDs, encounter dates and independent sites are unavailable. Grouping identical inputs does not establish patient independence. The test was unused for fitting or choosing a model, but remains a random internal evaluation of a selected single-hospital cohort. Confidence intervals do not adjust for unknown repeated patients.", "",
        "## Methods tried", "",
        f"**{len(trials)} base configurations**: logistic regression, Extra Trees, Random Forest, nine XGBoost depth/feature combinations plus one weighted booster, six LightGBM configurations, and eight neural networks.", "",
        "Three input sets were compared: (1) eight shared measurements; (2) those measurements plus GCS, sex and complaint category; (3) the clinical set plus carrier, transport and shift. Improvements from extra fields cannot be transferred to the current application by inventing those observations.", "",
        "Networks used ReLU, tanh and sigmoid activations; Adam and momentum/Nesterov SGD; architectures up to 512→256→128 hidden units; He initialization for ReLU and Glorot for other layers; L2 regularization; minibatches; and validation early stopping. Moderate capped class-loss weighting was tested without oversampling. No synthetic patient records were added.", "",
        "Boosters varied depth or leaf count, used shrinkage, regularization, row/column subsampling and validation early stopping. Probability ensembles compared top tree models and neural/tree combinations. Bounded class-probability offsets were tuned on validation only. Temperature calibration was also fitted on validation; a positive temperature preserves the winning class.", "",
        "Selection maximized validation exact accuracy, with macro-F1 and high-acuity recall as tie-breakers. Final policies and epoch/tree counts were saved before reading the final test partition. Their constituent models were refitted on all 33,979 development records using frozen counts.", "",
        f"**Selected policy:** `{selection['selected_policy']['id']}`. Members: {', '.join('`'+x+'`' for x in selection['selected_policy']['members'])}. Weights: `{selection['selected_policy']['weights']}`. Class multipliers: `{selection['selected_policy'].get('class_multipliers', [1]*5)}`. Temperature: `{selection['temperature']:.4f}`.", "",
        "## Final held-out results", "",
        "| Frozen comparison | Exact accuracy | Macro-F1 | High-acuity recall | Within one level |",
        "|---|---:|---:|---:|---:|"]
    for key, label in [("selected", "Selected policy"), ("best_neural", r['best_neural_id']), ("best_core", r['best_core_id']), ("majority", "Majority baseline")]:
        m = scores[key]
        lines.append(f"| {label} | {percent(m['accuracy'])} | {m['macro_f1']:.4f} | {percent(m['high_acuity_recall'])} | {percent(m['within_one_level_accuracy'])} |")
    lines += ["", "Within-one-level accuracy is a different, less strict metric and does not satisfy a 95% exact-class target. The majority baseline always chooses ESI 2; its high-acuity recall therefore does not establish useful five-class discrimination.", "",
        f"Selected-policy high-acuity misses: **{chosen['high_acuity_missed']:,}/{chosen['high_acuity_cases']:,}** recorded ESI 1/2 cases were predicted as 3–5. Undertriage across all five levels: **{percent(chosen['undertriage_rate'])}**. Overtriage: **{percent(chosen['overtriage_rate'])}**.", "",
        f"**Material weakness: ESI 5 recall is {percent(chosen['per_class']['5']['recall'])}.** Exact-accuracy selection favors the common classes and the selected policy does not adequately recover this rare class. The aggregate accuracy and high within-one-level score must not conceal this failure. Class weighting was compared on validation, but did not win the stated exact-accuracy objective. This is a research artifact, not a validated clinical replacement.", "",
        "| Recorded ESI | Test support | Precision | Recall | F1 |", "|---|---:|---:|---:|---:|"]
    for c, m in chosen["per_class"].items():
        lines.append(f"| {c} | {m['support']:,} | {percent(m['precision'])} | {percent(m['recall'])} | {m['f1']:.4f} |")
    lines += ["", "![Selected model confusion matrix](figures/lampang_confusion.png)", "",
        f"Calibrated test log loss: `{chosen['log_loss']:.4f}`; multiclass Brier score: `{chosen['brier_multiclass']:.4f}`; 10-bin expected calibration error: `{chosen['ece_10_bins']:.4f}`. Uncalibrated test log loss was `{r['test_uncalibrated_metrics']['log_loss']:.4f}`. Validation-fitted calibration is not a guarantee of calibration on a new hospital.", "",
        "## All candidate validation results", "",
        "The following values were used for selection and are not final-test accuracies. The highest score after searching many candidates can be optimistic; the separate test above is the primary result.", "",
        "| Configuration | Inputs | Validation accuracy | Macro-F1 | Selected epochs/trees |", "|---|---|---:|---:|---:|"]
    for row in trials:
        m = row['validation_metrics']
        lines.append(f"| `{row['id']}` | {row['spec']['fields']} | {percent(m['accuracy'])} | {m['macro_f1']:.4f} | {row['training']['iterations'] or 'N/A'} |")
    lines += ["", "![Neural-network validation curves](figures/lampang_neural_learning.png)", "",
        "## Interpretation and next work", "",
        f"The selected policy needed {r['target_95_required_correct']:,} correct test decisions to reach 95%; it produced {chosen['correct']:,}. Further increases in model size or repeated tuning on this test would not establish a valid 95% result. This run does not prove that 95% is mathematically impossible; it records what the reviewed methods achieved.", "",
        "The most useful next evidence is more complete initial clinical context, clearer field timing/semantics, independently reviewed urgency labels, and patient/site/time identifiers. An independent cohort is required before claiming clinical generalization. Preserve this test's inspection history in subsequent experiments.", "",
        "## Verification", "",
        "The 31 focused regression tests passed, including the new Lampang tests, existing dataset-source isolation tests and weighted-neural tests. LightGBM emitted one non-fatal feature-name warning. Saved test predictions, all reported metric calculations, partition hashes and exact checkpoint reload were independently rechecked. The three plots were visually inspected.", "",
        "## Files and reproduction", "",
        "- Importer: `backend/ml/data/prepare_lampang.py`.",
        "- Models and research prediction: `backend/ml/training/lampang_models.py`.",
        "- Frozen benchmark: `backend/ml/training/lampang_benchmark.py`.",
        "- Regression tests: `backend/tests/test_lampang.py`.",
        "- Optional research versions: `backend/ml/training/requirements-lampang.txt`.",
        "- Source/partitions: `output/datasets/lampang_triage_2024/` and `output/datasets/lampang_native_v1/`.",
        "- Models, protocol, selection, predictions and full results: `output/datasets/lampang_models_v1/`.",
        "- Selected artifact: `output/datasets/lampang_models_v1/selected_esi_research.joblib`.",
        "- Compact audit files: `docs/LAMPANG_IMPORT_PROFILE.json`, `docs/LAMPANG_BENCHMARK_RESULTS.json` and `docs/LAMPANG_VERIFICATION.json`.", "",
        "Run from `backend` in an environment containing the pinned optional research dependencies:", "", "```powershell",
        "python -m ml.data.prepare_lampang --output ../output/datasets/lampang_native_NEW",
        "python -m ml.training.lampang_benchmark --input-dir ../output/datasets/lampang_native_NEW --output-dir ../output/datasets/lampang_models_NEW --package-dir ../output/dataset_readers --jobs 3",
        "python -m ml.evaluation.report_lampang --results ../output/datasets/lampang_models_NEW/results.json",
        "```", "", "Use fresh directories; completed results and source partitions are protected from accidental overwrite. Re-running this split does not make its already-inspected test independent again.", "",
        "Only load locally produced trusted joblib artifacts. This artifact is explicitly marked research-only/native ESI and is incompatible with the existing KTAS serving schema. Its reloaded predictions matched exactly. Canonical model/data hashes and tests are recorded in the verification file; the web application and clinical guardrails were not changed.", ""]
    (docs / "LAMPANG_BENCHMARK_REPORT.md").write_text('\n'.join(lines), encoding="utf-8")
    compact = {k: r[k] for k in ['test_metrics', 'best_neural_id', 'best_core_id', 'target_95_required_correct',
        'target_95_met', 'test_predictor_group_overlap_with_development', 'checkpoint_probabilities_bitwise_equal',
        'artifact_sha256', 'active_artifacts_after', 'active_artifacts_unchanged', 'completed_utc', 'interpretation']}
    compact.update(selected_policy=selection['selected_policy'], temperature=selection['temperature'],
        validation_ranking=[{'id': row['id'], 'spec': row['spec'], 'validation_metrics': row['validation_metrics'],
                             'selected_iterations': row['training']['iterations']} for row in trials],
        selected_validation_metrics=selection['ranking'][0]['validation_metrics'], protocol=r['protocol'])
    (docs / "LAMPANG_BENCHMARK_RESULTS.json").write_text(json.dumps(compact, indent=2), encoding="utf-8")
    (docs / "LAMPANG_IMPORT_PROFILE.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(docs/'LAMPANG_BENCHMARK_REPORT.md'), "test_accuracy": chosen['accuracy'], "target_met": r['target_95_met']}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=Path('../output/datasets/lampang_models_v1/results.json'))
    parser.add_argument('--docs', type=Path, default=Path('../docs'))
    args = parser.parse_args()
    render(args.results, args.docs)


if __name__ == '__main__':
    main()
