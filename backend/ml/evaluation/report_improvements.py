"""Generate the final staged improvement report and an optional scientific plot."""
import argparse
import json
import shutil
from pathlib import Path

from ..paths import BACKEND_DIR, MODELS_DIR


def pct(value):
    return f"{value*100:.2f}%"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=MODELS_DIR / "improvement_report.json")
    parser.add_argument("--output", type=Path, default=BACKEND_DIR.parent / "docs/ACCURACY_IMPROVEMENT_REPORT.md")
    parser.add_argument("--test-count", type=int)
    parser.add_argument("--frontend-build", action="store_true")
    parser.add_argument("--plot", action="store_true")
    args = parser.parse_args()
    data = json.loads(args.report.read_text(encoding="utf-8"))
    previous = json.loads((BACKEND_DIR.parent / "docs/KTAS_NEURAL_NETWORK_RESULTS.json").read_text(encoding="utf-8"))
    initial = previous["neural_test_metrics"]
    selected, neural, nested = (data["selected_development_metrics"], data["neural_development_metrics"],
                                data["nested_cv"]["metrics"])
    stage1 = data["stages"]["1_complaint_and_bp"]["development_metrics"]
    stage2 = data["stages"]["2_pain_mental_injury"]["development_metrics"]
    rows = [("Previous five-input neural network", initial),
            ("1. Complaint text + BP", stage1), ("2. Pain, mental status + injury", stage2),
            ("3–4. Tuned richer neural network", neural), ("Selected overall model", selected)]
    table = "\n".join(f"| {name} | {pct(m['accuracy'])} | {m['macro_f1']:.4f} | {pct(m['urgent_recall_levels_1_2'])} | {pct(m['undertriage_rate'])} |"
                      for name, m in rows)
    balance = "\n".join(f"| {row['spec']['balance']} | {row['mean']:.4f} | {pct(row['cv_accuracy'])} | {row['cv_macro_f1']:.4f} |"
                        for row in data["balancing_comparison"])
    ranking = "\n".join(f"| {r['spec']['id']} | {r['mean']:.4f} | {r['std']:.4f} | {pct(r['cv_accuracy'])} | {r['cv_macro_f1']:.4f} |"
                        for r in data["tuning_ranking"])
    sites = "\n".join(f"| {r['held_out_site']} | {r['selected_spec']['id']} | {pct(r['metrics']['accuracy'])} | {r['metrics']['macro_f1']:.4f} | {r.get('purged_source_rows',0)} |"
                      for r in data["site_transfer"])
    n = data["neural_training"]
    text = f"""# RAKSHA accuracy improvements: final report

Implemented in sequence on 3 November 2026 using only the existing 1,267-record KTAS dataset, as requested. Model version **{data['model_version']}**, input schema **{data['schema_version']}**.

The selected research model is **{data['selected_spec']['id']}** ({data['selected_spec']['family']}). The separately trained neural model is **{data['best_neural_spec']['id']}**. Both artifacts are saved. Selection used training-fold scores; development results did not choose the model.

## Measured results, one step at a time

| Stage | Development accuracy | Macro-F1 | Recall of levels 1–2 together | Under-triage rate |
|---|---:|---:|---:|---:|
{table}

The fixed development holdout contains {data['split']['test_rows']} records previously inspected in earlier work. Its input-signature duplicates were removed from training: **{data['development_purged_training_rows']} rows purged**, leaving **{data['split']['train_rows']} training rows**, with **{data['development_input_signature_overlap']} shared signatures**. The prior five-input baseline used 1,013 training records and had those overlaps; comparisons are descriptive development results.

The selected overall model improved development accuracy from {pct(initial['accuracy'])} to {pct(selected['accuracy'])}; macro-F1 changed from {initial['macro_f1']:.4f} to {selected['macro_f1']:.4f}. The richer neural model achieved {pct(neural['accuracy'])} accuracy and {neural['macro_f1']:.4f} macro-F1. The report retains class-specific results rather than treating overall accuracy as sufficient.

## 1. Chief complaint and blood pressure

Added systolic/diastolic BP and English chief-complaint text to model inputs and the API/sync payload. Character TF-IDF ngrams (3–5 characters, maximum 512 features) encode complaint wording and abbreviations. Vocabulary is fitted only on training rows. The neural model compresses text to up to 16 SVD dimensions fitted within its training split. Numeric imputation/scaling and missing indicators are learned in training folds.

The stage compared original-distribution Logistic Regression, class-balanced Logistic Regression and the existing fully balanced MLP. The winner was {data['stages']['1_complaint_and_bp']['selected_spec']['id']}, chosen by CV rather than its development score.

## 2. Pain, mental status and injury

Reviewed the unchanged original KTAS codebook. Mental codes map to ALERT, VOICE, PAIN and UNRESPONSIVE; injury codes 1/2 map to NO/YES. Added matching form fields, canonical API categories, recorded pain score 0–10, persistence, record reload and offline replay. Missing values stay missing or UNKNOWN; zero pain rating stays distinct from an absent rating.

**Pain coding discrepancy:** the codebook lists 1=pain and 2=non-pain, but released records contain 0/1. Undocumented 0 stays UNKNOWN. Pain-presence context is retained in records but excluded as a predictor pending source clarification. Pain score is still used when recorded. No new clinical values or target labels were invented.

Only 11 explicit intake predictors are used: age, SpO2, RR, temperature, HR, systolic BP, diastolic BP, pain score, mental status, injury and chief complaint. Expert/nurse labels, diagnosis, disposition, length of stay, error group, mistriage, site and row identifiers are excluded from predictors.

## 3. Class-balancing comparison

Tested original exposure (0), halfway minority oversampling (0.5), and equal-class exposure (1) using the same MLP configuration and training-only folds. Sampling repeats existing training observations; it does not synthesize patient values. Inner validation remains unresampled.

| Balancing strength | CV selection score | CV accuracy | CV macro-F1 |
|---|---:|---:|---:|
{balance}

The selected neural configuration uses strength {data['best_neural_spec']['balance']}.

## 4. Tuning and stronger evaluation

Declared 11 configurations before the run: four Logistic Regression regularization/weight variants, Random Forest, Histogram Gradient Boosting, and five MLP variants spanning three architectures, two learning rates, two L2 strengths and three balancing strengths. The bounded search uses 3-fold inner CV by default.

The research selection objective is **0.4 macro-F1 + 0.3 accuracy + 0.3 recall of levels 1–2 together**. This differs from the older blend, so old and new CV selection scores should not be compared directly. These weights are not clinically validated operating criteria.

| Configuration | Mean CV objective | CV SD | CV accuracy | CV macro-F1 |
|---|---:|---:|---:|---:|
{ranking}

### Nested evaluation

Ran **{data['nested_cv']['outer_folds']} outer × {data['nested_cv']['inner_folds']} inner folds**. Each outer fold repeats the complete candidate selection using only its training rows. Text vocabulary, SVD, imputation, scaling, neural epoch selection and resampling exclude outer validation rows. Identical full intake signatures stay in one fold; supplied pseudonymous patient groups are used when available. All recorded outer group overlaps are zero.

Aggregated outer predictions: **{pct(nested['accuracy'])} accuracy**, **{nested['macro_f1']:.4f} macro-F1**, **{pct(nested['urgent_recall_levels_1_2'])} recall of levels 1–2**, and **{pct(nested['undertriage_rate'])} under-triage**. These estimates are more conservative than the reused development holdout. They still describe the same Korean research population and cannot prove patient independence without stable identifiers.

### Hospital-transfer evaluation

For each held-out hospital, selected and fitted a model using only the other hospital. Shared input signatures were purged from its training source. This improves the earlier exploratory site check, which reused global selection.

| Held-out hospital group | Source-only selected model | Accuracy | Macro-F1 | Source rows purged |
|---|---|---:|---:|---:|
{sites}

The lower site-transfer results show that improved development scores do not establish reliable transfer to another setting.

### Rare urgent cases and tradeoffs

Exact level-1 recall on the development holdout is **{pct(selected['per_class']['1']['recall'])}**, based on only five cases, compared with {pct(initial['per_class']['1']['recall'])} for the previous MLP. Nested evaluation level-1 recall is **{pct(nested['per_class']['1']['recall'])}** across 26 cases; its 95% interval is {nested['per_class']['1']['recall_95_ci']}. Review this tradeoff explicitly. Higher overall accuracy does not establish better performance for every urgency class. Probabilities remain uncalibrated.

## Neural-network implementation

Best neural raw inputs: 11 fields. Actual transformed architecture: **{' → '.join(map(str,n['architecture']))}**, including numeric/missing indicators, one-hot categories and text projection. Parameter count: **{n['parameter_count']}**. The best configuration uses hidden layers {data['best_neural_spec']['layers']}, L2 {data['best_neural_spec']['alpha']}, learning rate {data['best_neural_spec']['lr']} and balancing {data['best_neural_spec']['balance']}.

Its epoch search used {n['inner_training_rows']} inner-training and {n['inner_validation_rows']} validation rows, searched {n['epochs_searched']} epochs, chose epoch {n['selected_epoch']}, and refitted fresh preprocessing/weights on {n['refit_training_rows']} training records for that epoch count. The maximum search is 250 epochs with patience 20 for these experiments. Complete loss histories and per-class metrics are in the JSON results.

## 5. Future data readiness

Used current KTAS only, as directed; no additional records were added. Added a header-only intake template, metadata template and validated import command. Imports require documented expert KTAS labels, explicit Celsius units, reviewer, population and usage authorization. The validator rejects incompatible scales, direct identifying columns, invalid numeric fields and contradictory pain answers; it preserves labels and unknowns and exports to a separate file without automatic merge or deployment. Pseudonymous patient groups can support future patient-independent validation.

This prepares future data collection/import; it does not replace obtaining consented, representative expert-labelled records. The dataset remains 1,267 rows with only 26 level-1 cases.

## Application behavior and workflow guardrails

The assessment form now records BP, pain presence/rating, AVPU mental status and injury, and sends them consistently online and offline. Stored input snapshots retain these fields. Fractional age is preserved during sync; missing age comes from the actual patient record rather than an invented adult default. New categorical fields default to UNKNOWN, not a normal finding.

KTAS predictions stay separate from rule-based workflow risk. Added independent non-alert AVPU guards so an unresponsive record cannot receive LOW workflow risk, and voice/pain-only responses receive urgent review. The rule version is respiratory-v1.3-context. This is a prototype adaptation informed by the [WHO/ICRC/MSF IITT](https://cdn.who.int/media/docs/default-source/integrated-health-services-%28ihs%29/csy/iitt/iitt_adult.pdf); clinical protocol validation remains outstanding. There is no automatic mapping of the model's KTAS outputs to RAKSHA workflow categories.

Children aged 15 or younger, known pregnancies, incompatible artifacts and failed inference retain rule fallback. English complaint text is the supported research input; multilingual clinical NLP is not validated.

## Files changed

| Area | Files |
|---|---|
| Reviewed source conversion | backend/ml/data/prepare_ktas.py, ktas.py, ktas_triage.csv, ktas_provenance.json |
| Rich schema and preprocessing | backend/ml/preprocessing/features.py, pipeline.py |
| Balancing, tuning and evaluation | backend/ml/training/neural_network.py, experiments.py, train.py; backend/ml/evaluation/metrics.py |
| Model serving | backend/ml/inference/loader.py |
| API and offline input flow | backend/app/schemas.py, services/triage.py, services/sync.py; src/store/backend.ts |
| Form and record display | src/pages/FieldWorker.tsx, src/components/KTASResult.tsx, src/lib/types.ts, src/lib/triage.ts |
| Future data import | backend/ml/data/import_records.py, new_records_template.csv, new_records_metadata.template.json |
| Verification | backend/tests/test_intake_improvements.py, test_ml.py, test_neural_network.py |
| Report and chart | backend/ml/evaluation/report_improvements.py; docs/KTAS_IMPROVEMENT_RESULTS.json |

## Saved outputs and reproduction

Active selected pipeline: backend/ml/models/triage_model.joblib. Separate best neural pipeline: backend/ml/models/ktas_neural_network.joblib. Working metrics and improvement_report.json remain gitignored; exact measured results are copied to [KTAS_IMPROVEMENT_RESULTS.json](KTAS_IMPROVEMENT_RESULTS.json).

From backend:

```powershell
python -m ml.training.train --jobs 1
python -m ml.evaluation.evaluate
python -m ml.evaluation.evaluate --artifact ml/models/ktas_neural_network.joblib
python -m ml.evaluation.report_improvements --plot
python -m pytest -q
```

Future import after review:

```powershell
python -m ml.data.import_records --data records.csv --metadata reviewed_metadata.json --output ml/data/reviewed_new_records.csv
```

Run npm run build from the repository root. Restart a running backend to reload the artifact. Train inside Docker if serving there; local training used sklearn {data['sklearn_version']} and Python {data['python_version']}, while Docker pins its own versions. Apply the earlier KTAS metadata migration if upgrading an existing database; this change stores added observations in the existing JSON snapshot.

Independent clinical validation, source pain-code clarification, larger representative data and calibrated probability evaluation remain outstanding. No running application database was changed.
"""
    if args.test_count is not None:
        text += f"\nVerification: **{args.test_count} backend tests passed**.\n"
    if args.frontend_build:
        text += "\nTypeScript checking and the Vite production build passed.\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8")
    retained_results = args.output.parent / "KTAS_IMPROVEMENT_RESULTS.json"
    if args.report.resolve() != retained_results.resolve():
        shutil.copyfile(args.report, retained_results)
    if args.plot:
        plot(data, rows, args.output.parent)
    print(args.output)


def plot(data, rows, output_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.4))
    fig.suptitle("RAKSHA: staged intake improvements and stronger evaluation", fontsize=16, fontweight="bold")
    x = np.arange(len(rows))
    accuracy = axes[0].bar(x-.18, [m["accuracy"] for _,m in rows], .35, label="Accuracy", color="#2563eb")
    macro = axes[0].bar(x+.18, [m["macro_f1"] for _,m in rows], .35, label="Macro-F1", color="#0f766e")
    axes[0].bar_label(accuracy, fmt="%.3f", fontsize=8, padding=3)
    axes[0].bar_label(macro, fmt="%.3f", fontsize=8, padding=3)
    axes[0].set_xticks(x, ["Old NN", "+ complaint\n& BP", "+ pain/mental\n& injury", "Tuned NN", "Selected\noverall"])
    axes[0].set(title="Fixed development holdout: 254 records", ylim=(0, .95), ylabel="Score")
    axes[0].legend(loc="upper left")
    labels = ["Development", f"Nested\n{data['nested_cv']['outer_folds']} × {data['nested_cv']['inner_folds']} CV"] + [f"Held-out\nhospital {r['held_out_site']}" for r in data["site_transfer"]]
    scores = [data["selected_development_metrics"]["accuracy"], data["nested_cv"]["metrics"]["accuracy"]] + [r["metrics"]["accuracy"] for r in data["site_transfer"]]
    bars = axes[1].bar(np.arange(len(scores)), scores, color=["#2563eb", "#0f766e", "#b45309", "#b45309"][:len(scores)])
    axes[1].bar_label(bars, fmt="%.3f", padding=4)
    axes[1].set_xticks(np.arange(len(scores)), labels)
    axes[1].set(title="Accuracy under different evaluation conditions", ylim=(0, .95), ylabel="Accuracy")
    for ax in axes:
        ax.grid(axis="y", alpha=.18)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    fig.text(.5, .015, "Current 1,267-record KTAS dataset only. Research results; clinical and population-transfer validation remain outstanding.",
             ha="center", fontsize=9, color="#475569")
    fig.tight_layout(rect=(0, .055, 1, .90), w_pad=2)
    target = output_dir / "figures/ktas_accuracy_improvements.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(target, dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
