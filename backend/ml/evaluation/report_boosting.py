"""Render the fixed KTAS boosting experiment, preserving unsuccessful results."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def render(source, docs):
    result = json.loads(Path(source).read_text(encoding="utf-8"))
    docs = Path(docs)
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "KTAS_BOOSTING_RESULTS.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    pct = lambda x: f"{x*100:.2f}%"
    policy = result["selected_policy"]
    selected = next(row for row in result["development_results"] if row["policy"] == policy)
    dev, nested = selected["metrics"], result["nested_evaluation"]["metrics"]
    best = max(result["development_results"], key=lambda row: row["metrics"]["accuracy_exact"])
    control = next(row for row in result["development_results"] if row["policy"]["id"] == "neural_control")
    text = ["# KTAS boosting and neural fusion experiment", "", "Completed 9 November 2026.", "",
        f"**Requested outcome:** at least 95% exact five-level expert-KTAS accuracy. "
        f"**Measured:** selected-model development accuracy {pct(dev['accuracy_exact'])}; complete nested-selection accuracy {pct(nested['accuracy_exact'])}. "
        f"The selected model {'reached' if result['95_percent_target']['development_reached_by_selected'] else 'did not reach'} 95% on development; "
        f"the nested selection procedure {'reached' if result['95_percent_target']['nested_selection_reached'] else 'did not reach'} 95%. "
        "All results are reported, including failures. No serving model was replaced.", "",
        "## Data and task", "",
        "The experiment uses all 1,267 records from Moon et al. (2019), "
        "[original expert-labelled KTAS source](https://doi.org/10.1371/journal.pone.0216972), under CC BY 4.0. "
        "Target: original `ktas_expert` levels 1-5. Inputs: age, oxygen saturation, respiratory rate, temperature, heart rate, "
        "systolic/diastolic pressure, pain score, mental status, injury and English chief complaint. "
        "No ESI/Danish/NHAMCS labels, outcomes, hospital IDs, source rows or other metadata enter predictors.", "",
        f"Dataset SHA256: `{result['protocol']['data_sha256']}`. The existing split contains "
        f"{result['protocol']['training_rows']} training records after {result['protocol']['training_rows_purged']} overlap removals and "
        f"{result['protocol']['development_rows']} development records. Both this split and the whole source have been inspected in prior experiments. "
        "Nested evaluation here is exploratory reuse, not a new independent test. Exact intake signatures are grouped because stable patient IDs are unavailable.", "",
        "## New techniques", "",
        "The initial seven-model/eleven-policy attempt included CatBoost. Its training-selected CatBoost/XGBoost/neural blend scored 74.02% on development, "
        "but repeated checkpoint reloads failed with a Windows native access violation (exit 3221225477 / 0xC0000005). "
        "Some isolated reloads succeeded, so one successful reload was insufficient evidence of reliability. The underlying native-library cause remains unconfirmed. "
        "Those artifacts are retained only as failed experiments and excluded from the completed model comparison. "
        "A new protocol fixed four base models (three XGBoost variants and the neural control) and eight policies. "
        "The results below refer to this completed XGBoost/neural experiment. The same reused development data had already been inspected; this is exploratory follow-up.", "",
        "[CatBoost](https://catboost.ai/docs/en/references/training-parameters/common) supplies ordered boosting and native categorical processing. "
        "Two configurations use native unigram bag-of-words complaint features, numeric missing values, categorical mental/injury fields, "
        "the existing clinical signal features and arithmetic BP/heart-rate interactions. A third uses fold-fitted character TF-IDF/SVD. "
        "Ordered and plain boosting, tree depth and L2 regularization are fixed configuration differences. "
        "Text dictionaries are fitted on training rows only; no supervised text feature calculators are used.", "",
        "[XGBoost](https://xgboost.readthedocs.io/en/stable/parameter.html) supplies regularized histogram tree boosting. "
        "Three configurations compare depth 2/4/3 and capped square-root inverse-frequency sample weights. "
        "Numeric imputation/scaling and complaint TF-IDF/SVD are refitted inside each training partition. "
        "The remaining base model in the completed experiment is the existing grouped-stopping tanh 128/64 neural control. "
        "Four additional policies average fixed, class-aligned combinations of these models. No learned meta-model or test-derived weights are introduced.", "",
        "Configurations are fixed before training. Model selection maximizes exact training-fold accuracy; macro-F1, then urgent recall break ties. "
        "The 254 development labels do not choose the policy. The full procedure is repeated within each of three grouped outer folds, "
        "with three inner folds choosing the model. Each hospital evaluation also chooses/fits using only the other hospital. "
        "Urgent recall and less-urgent prediction errors are retained alongside accuracy. Predictions always cover every evaluated record; "
        "there is no exclusion of difficult cases, change to the labels or substitution of training accuracy for evaluation accuracy.", "",
        "## Development comparison", "",
        f"Training-fold-selected policy: **`{policy['id']}`**. "
        f"Its full-training accuracy is {pct(result['selected_training_metrics']['accuracy_exact'])}. "
        f"The strongest observed development policy was `{best['policy']['id']}` at {pct(best['metrics']['accuracy_exact'])}; "
        "the policy was not reselected using that development result.", "",
        "| Policy | Development accuracy | Macro-F1 | KTAS 1/2 recall | Less-urgent predictions |",
        "|---|---:|---:|---:|---:|"]
    for row in sorted(result["development_results"], key=lambda r: -r["metrics"]["accuracy_exact"]):
        m = row["metrics"]
        name = row["policy"]["id"] + (" (selected)" if row["policy"] == policy else "")
        text.append(f"| {name} | {pct(m['accuracy_exact'])} | {m['macro_f1']:.4f} | {pct(m['urgent_recall_levels_1_2'])} | {pct(m['undertriage_rate'])} |")
    text += ["", f"The selected policy correctly predicted {dev['correct']}/{dev['rows']} development records. "
        f"At least {result['95_percent_target']['development_required_correct']}/{dev['rows']} would be needed for 95%.", "",
        f"Relative to the neural control, the selected policy raised development accuracy from {pct(control['metrics']['accuracy_exact'])} to {pct(dev['accuracy_exact'])}, "
        f"but urgent-case recall fell from {pct(control['metrics']['urgent_recall_levels_1_2'])} to {pct(dev['urgent_recall_levels_1_2'])}. "
        "The higher accuracy therefore does not establish a better clinical triage model. Hospital performance below further limits promotion.", "",
        "## Nested and hospital checks", "",
        f"The complete nested selection procedure correctly predicted **{nested['correct']}/{nested['rows']} ({pct(nested['accuracy_exact'])})**. "
        f"Macro-F1: {nested['macro_f1']:.4f}; urgent recall: {pct(nested['urgent_recall_levels_1_2'])}; "
        f"less-urgent prediction rate: {pct(nested['undertriage_rate'])}. "
        f"Reaching 95% would require at least {result['95_percent_target']['nested_required_correct']} correct predictions. "
        "Fixed-policy outer results in the JSON are descriptive comparisons; the overall result uses the policy selected separately within each outer fold.", "",
        "| Outer fold | Training-only selected policy | Accuracy | Urgent recall |",
        "|---|---|---:|---:|"]
    for row in result["nested_evaluation"]["folds"]:
        m = row["metrics"]
        text.append(f"| {row['fold']} | {row['selected_policy']['id']} | {pct(m['accuracy_exact'])} | {pct(m['urgent_recall_levels_1_2'])} |")
    text += ["", "| Held-out hospital | Source-only selected policy | Accuracy | Urgent recall | Less-urgent predictions |",
             "|---|---|---:|---:|---:|"]
    for row in result["hospital_evaluation"]:
        m = row["metrics"]
        text.append(f"| {row['held_site']} | {row['selected_policy']['id']} | {pct(m['accuracy_exact'])} | {pct(m['urgent_recall_levels_1_2'])} | {pct(m['undertriage_rate'])} |")
    text += ["", "![KTAS development and nested comparison](figures/ktas_boosting.png)", "",
        "## Interpretation", "",
        "A larger search cannot guarantee a chosen accuracy. More iterations, stronger model capacity or repeated searches may memorize this small source "
        "without improving predictions for new patients. The rarest KTAS level has only 26 source records, key intake information is missing, "
        "and measurement availability differs strongly between the two hospitals. No fixed performance ceiling has been proved; "
        "these experiments simply do not provide evidence for the requested 95%. Training and development results must not be presented as clinical validation.", "",
        "Further gains should be evaluated using additional expert-labelled intake cases and a locked patient/site test, with labels and complaint/context fields "
        "matching the intended KTAS task. An abstaining model plus clinician review could be a different operating approach, but subset accuracy would not meet "
        "the current full-population 95% requirement. This experiment does not claim that outcome.", "",
        "## Files and verification", "",
        "- `backend/ml/training/boosted_intake.py`: CatBoost/XGBoost intake wrappers, native text transforms and fixed neural/boosting fusion.",
        "- `backend/ml/training/boosting_experiments.py`: grouped selection, nested/hospital evaluation, checkpoint roundtrip and serving-hash checks.",
        "- `backend/ml/training/requirements-boosting.txt`: optional pinned research dependencies; backend serving dependencies are separate.",
        "- `backend/ml/evaluation/report_boosting.py`: aggregate report and plot.",
        "- `backend/ml/evaluation/verify_boosting.py`: fresh-interpreter checkpoint verification, checked repeatedly for the completed XGBoost/neural artifact.",
        "- `backend/tests/test_boosted_intake.py`: input/target separation, train-only vocabulary and medians, class-aligned probabilities and saved-model checks.",
        "- `output/datasets/ktas_xgb_neural/`: completed local research checkpoint, protocol, selection records and predictions (ignored by git).", "",
        "The first sequential run was stopped for computational latency before model scores were compared. "
        "The same predeclared configurations were restarted using three isolated workers. Its later native checkpoint failure caused the XGBoost-only follow-up described above. "
        "The original partial logs/protocols and failed CatBoost checkpoint were retained. "
        "Each individual model uses one thread. External packages are local research dependencies; no backend installation or deployment was performed.", "",
        "From `backend/` with the optional research packages installed:", "",
        "```powershell",
        "python -u -B -m ml.training.boosting_experiments --output-dir ../output/datasets/ktas_xgb_neural --xgboost-only --jobs 3",
        "python -B -m ml.evaluation.report_boosting --results ../output/datasets/ktas_xgb_neural/results.json --docs-dir ../docs",
        "```", "",
        "For local packages in this workspace, add `--package-dir ../output/dataset_readers` to the training command. "
        "Re-runs require a fresh output directory and remain exploratory reuse. The selected checkpoint reproduced all 254 development probabilities exactly after reload. "
        "Both serving artifact hashes remained unchanged. See `KTAS_BOOSTING_VERIFICATION.json` for test and artifact verification.", ""]
    (docs / "KTAS_BOOSTING_REPORT.md").write_text("\n".join(text), encoding="utf-8")
    (docs / "figures").mkdir(exist_ok=True)
    rows = sorted(result["development_results"], key=lambda row: row["metrics"]["accuracy_exact"])
    fig, axes = plt.subplots(1, 2, figsize=(14, 7), gridspec_kw={"width_ratios": [1.8, 1]})
    axes[0].barh(range(len(rows)), [100*r["metrics"]["accuracy_exact"] for r in rows],
                 color=["#14816a" if r["policy"] == policy else "#4685b4" for r in rows])
    axes[0].set_yticks(range(len(rows)), [r["policy"]["id"] for r in rows], fontsize=9)
    for i, row in enumerate(rows):
        value = row["metrics"]["accuracy_exact"]*100
        axes[0].text(value+1, i, f"{value:.2f}%", va="center", fontsize=9)
    axes[0].axvline(95, color="#b43437", linestyle=":", label="95% target")
    axes[0].set(xlim=(0, 105), xlabel="Exact five-level accuracy (%)", title="Reused development split (254 records)")
    axes[0].legend(loc="lower right", fontsize=9)
    fixed_control = next(r for r in result["nested_evaluation"]["fixed_policy_metrics"] if r["policy"]["id"] == "neural_control")
    labels = ["Neural control", "Selected procedure"]
    xx = np.arange(2)
    axes[1].bar(xx-.17, [fixed_control["metrics"]["accuracy_exact"]*100, nested["accuracy_exact"]*100], .34, label="Accuracy")
    axes[1].bar(xx+.17, [fixed_control["metrics"]["urgent_recall_levels_1_2"]*100, nested["urgent_recall_levels_1_2"]*100], .34, label="Urgent recall")
    axes[1].axhline(95, color="#b43437", linestyle=":")
    axes[1].set(xticks=xx, xticklabels=labels, ylim=(0, 105), ylabel="Percent", title="Grouped outer-fold predictions")
    axes[1].legend(fontsize=9)
    fig.suptitle("KTAS: boosted models and neural combinations", fontsize=15)
    fig.text(.5, .025, "Exploratory reuse of 1,267 original expert-labelled records. Serving models unchanged.", ha="center", fontsize=10)
    fig.tight_layout(rect=(0, .06, 1, .94))
    fig.savefig(docs / "figures/ktas_boosting.png", dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--docs-dir", type=Path, required=True)
    args = parser.parse_args()
    render(args.results, args.docs_dir)


if __name__ == "__main__":
    main()
