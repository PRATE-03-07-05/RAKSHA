"""Create a reproducible report and comparison plot from the Danish benchmark."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

NAMES = {"logistic": "Logistic regression", "balanced_logistic": "Balanced logistic regression",
    "hist_gradient_boosting": "Gradient boosting", "balanced_hist_gradient_boosting": "Balanced gradient boosting",
    "extra_trees": "Extra Trees (CV selected)", "neural_relu_64_32": "ReLU neural network 64/32",
    "neural_tanh_64_32_weighted": "Weighted tanh network 64/32",
    "neural_he_128_64_32_weighted": "Weighted He-ReLU network 128/64/32"}


def render(results_path, docs_dir):
    result = json.loads(Path(results_path).read_text(encoding="utf-8"))
    docs_dir = Path(docs_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "DANISH_ED_BENCHMARK_RESULTS.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (docs_dir / "DANISH_ED_IMPORT_PROFILE.json").write_text(json.dumps(result["import_profile"], indent=2), encoding="utf-8")
    rows = sorted(result["results"], key=lambda r: -r["later_all_labels_metrics"]["accuracy"])
    selected = next(r for r in rows if r["selected_on_earlier_cohort"])
    best_nn = next(r for r in rows if r["spec"]["family"] == "neural")
    baseline = result["majority_baseline"]["accuracy"]
    sel = selected["later_all_labels_metrics"]
    pct = lambda x: f"{100*x:.2f}%"
    ci = selected["accuracy_interval"]["accuracy_95_interval"]
    lines = ["# Danish emergency-department dataset experiment", "", "Completed 9 November 2026.", "",
        f"**Outcome:** the new dataset did not reach 95% accuracy. Highest observed later-cohort accuracy was {pct(rows[0]['later_all_labels_metrics']['accuracy'])}; "
        f"the best neural network reached {pct(best_nn['later_all_labels_metrics']['accuracy'])}. Always predicting the earlier-cohort majority colour (yellow) achieved {pct(baseline)}. "
        "Every trained candidate scored below that baseline on exact accuracy, although some detected more red/orange cases. This experiment does not establish an improvement to expert-KTAS prediction.", "",
        "## Dataset and relevance", "",
        "Kristensen and Iversen's [Danish ED release](https://doi.org/10.5061/dryad.m2bq5) is a new source for this project, "
        "published under CC0. The [associated study](https://doi.org/10.1186/s13049-017-0458-x) describes selected emergency admissions "
        "from Nordsjaelland/Hilleroed hospital in two periods. Its original research outcome was mortality; this experiment instead predicts the released clinician-assigned intake triage colours.", "",
        "The original RData files were obtained from the [OpenIntro source repository](https://github.com/OpenIntroStat/openintro/tree/be3dc62dd51954975085c7520fd5967226a195b1/data-raw) "
        "because direct Dryad download endpoints returned 401/403 errors. Both files match Dryad's published MD5 checksums exactly and have pinned SHA256 hashes. "
        "The primary readme also matches Dryad; the later readme was obtained from the [linked Zenodo archive](https://zenodo.org/records/4995034) and its MD5 verified. No access-controlled patient records were used.", "",
        "| Partition | Raw release rows | Eligible labelled rows | Used for fitting/evaluation |",
        "|---|---:|---:|---:|",
        "| Earlier, 2009-2010 HAPT | 6,249 | 6,203 | 6,117 for training and model selection |",
        "| Later, 2013 DEPT | 6,383 | 6,285 | All 6,285 for later-cohort evaluation |", "",
        "The files contain **12,632 actual rows**, rather than reproducing the differing headline counts in the papers. "
        "Import excluded 139 rows with missing triage labels and five additional labelled rows with missing/out-of-scope age. "
        "Age is rounded down in the release; eligibility uses recorded age 16-120 and cannot reconstruct exact age >16. "
        "Another 86 earlier records sharing an exact input signature with later records were removed only from training. No later eligible records were removed for overlap.", "",
        "**Inputs:** age, SpO2, respiratory rate, heart rate and systolic blood pressure. Values keep their documented units. "
        "All laboratory values, mortality, ICU use, length of stay and readmission were excluded. Sex was available but outside this shared RAKSHA-feature experiment. "
        "GCS exists only in the earlier file, so it was excluded from this temporal comparison; it was not converted into AVPU. "
        "Temperature, diastolic pressure, pain, injury and complaint text are absent from the shared release inputs.", "",
        "**Target:** `danish_triage_colour`, with severity order red, orange, yellow, green, blue. "
        "These remain native HAPT/DEPT colours. They are not KTAS levels or RAKSHA workflow categories. "
        "Training has four observed colours; the later set includes 63 blue cases. Those cases stay in the headline denominator, receive zero blue probability, "
        "and have 0% blue recall. A secondary four-colour subset score is reported explicitly. The release's blue cases differ from the paper's described exclusions.", "",
        "## Training and evaluation", "",
        "Eight configurations were fixed before training. Model selection used three folds within the earlier cohort, grouping identical intake signatures. "
        "Selection maximized `0.4 * macro-F1 + 0.3 * accuracy + 0.3 * red/orange recall`. "
        "The selected configuration was saved before any later-cohort predictions were scored. Later labels were not used for tuning, epoch selection, imputation or scaling. "
        "Only later input signatures were consulted to purge matching earlier rows.", "",
        "The neural networks use Adam, learning rate 0.001, L2 alpha 0.1, batch size 128, a 160-epoch ceiling and patience 18. "
        "The weighted networks use capped square-root inverse-frequency loss weights (mean 1, cap 4) without oversampling. "
        "An inner group-disjoint split selects epochs using log loss; new preprocessing and weights are then fitted on the complete outer training set. "
        "Five measurements plus four missingness flags produce nine network inputs. Outputs are four native colour probabilities.", "",
        "| Model | Later accuracy | Macro-F1 (5 colours) | Red/orange recall | Less-urgent prediction rate |",
        "|---|---:|---:|---:|---:|"]
    for row in rows:
        m = row["later_all_labels_metrics"]
        lines.append(f"| {NAMES[row['spec']['id']]} | {pct(m['accuracy'])} | {m['macro_f1']:.4f} | {pct(m['red_or_orange_recall'])} | {pct(m['less_urgent_prediction_rate'])} |")
    lines += [f"| Always yellow baseline | {pct(baseline)} | {result['majority_baseline']['macro_f1']:.4f} | 0.00% | {pct(result['majority_baseline']['less_urgent_prediction_rate'])} |", "",
        "All comparisons are on the same later cohort. Extra Trees is the pre-test selected model; higher observed test scores of other candidates do not change that choice. "
        "Macro-F1 equally weights all five colours, including unsupported blue. Red/orange recall counts a red or orange case as detected when either high-priority colour is predicted; exact red recall is reported separately below.", "",
        f"The selected model got **{sel['correct']}/{sel['rows']} correct ({pct(sel['accuracy'])})**. Its approximate signature-bootstrap accuracy interval is "
        f"{pct(ci[0])}-{pct(ci[1])}. Its four-colour subset accuracy is {pct(selected['later_four_colour_subset_metrics']['accuracy'])}; "
        f"excluding the 76 rows with four recorded zero vitals gives {pct(selected['later_excluding_all_four_zero_metrics']['accuracy'])}. "
        "Zeros were preserved in the main experiment because the readmes do not document them as missing-value codes. The exclusion analysis is descriptive, not a new selection criterion.", "",
        "| Selected-model class | Later support | Precision | Exact-colour recall | F1 |",
        "|---|---:|---:|---:|---:|"]
    for colour in sel["label_order"]:
        m = sel["per_class"][colour]
        lines.append(f"| {colour} | {int(m['support'])} | {pct(m['precision'])} | {pct(m['recall'])} | {m['f1-score']:.4f} |")
    lines += ["", "| Neural configuration | Fitted architecture | Epochs selected | Parameters |", "|---|---|---:|---:|"]
    for row in rows:
        if row["neural_training"]:
            n = row["neural_training"]
            lines.append(f"| {NAMES[row['spec']['id']]} | {' -> '.join(map(str,n['architecture']))} | {n['selected_epoch']} | {n['parameter_count']:,} |")
    lines += ["", "![Accuracy comparison and selected-model confusion matrix](figures/danish_ed_benchmark.png)", "",
        "## Interpretation and limitations", "",
        "The results show weak transfer between the two cohorts. The triage protocol changed from HAPT to DEPT, important complaint/context fields are missing, "
        "the later cohort has more missing vitals, and the red class shrank from 273 eligible earlier cases to 38 later cases. "
        "These are plausible contributors, not experimentally isolated causes. No stable patient identifiers are released, so matching-patient overlap across periods cannot be ruled out. "
        "Signature grouping is only a partial safeguard. The uncertainty interval does not establish patient or hospital independence. "
        "This is one hospital's historical, selected-admission population and cannot validate current RAKSHA patients.", "",
        "The dataset is useful for testing ingestion and performance under a change in triage protocol. It is a poor replacement for the current KTAS source. "
        "No transfer-learning benefit to KTAS was measured here; none is claimed. Progress toward the 95% goal still needs labels matching the intended task and richer intake information, "
        "with evaluation on independently collected records. A high mortality/non-mortality accuracy would be a different task and is not substituted for triage accuracy.", "",
        "## Project changes and reproducibility", "",
        "- `backend/ml/data/prepare_danish_ed.py`: checksum-pinned acquisition, native import, strict predictor allowlist and quality profile.",
        "- `backend/ml/training/danish_models.py`: three neural configurations plus five linear/tree controls with native colour outputs.",
        "- `backend/ml/training/danish_benchmark.py`: earlier-only model selection, signature grouping/purging, later evaluation, per-class metrics, uncertainty and artifact checks.",
        "- `backend/ml/evaluation/report_danish.py`: reproducible report and plot.",
        "- `backend/ml/data/ktas.py`: rejects Danish-labelled records from expert-KTAS training, even if a KTAS column is also present.",
        "- `backend/tests/test_danish_ed.py`: 14 checks covering label separation, outcome exclusion, temporal grouping, unseen blue, probability alignment and isolated neural preprocessing.",
        "- `backend/ml/data/dataset_catalog.json`: provenance, results and search decisions.", "",
        "Run from `backend/` using the research dependencies in `ml/training/requirements-optimization.txt` and reader dependencies in `ml/data/requirements-readers.txt`:", "",
        "```powershell",
        "python -B -m ml.data.prepare_danish_ed --source-dir ../output/datasets/danish_ed_dryad --output ../output/datasets/danish_ed_dryad/danish_native.csv --reader-dir ../output/dataset_readers --download",
        "python -u -B -m ml.training.danish_benchmark --data ../output/datasets/danish_ed_dryad/danish_native.csv --output-dir ../output/datasets/danish_benchmark",
        "python -B -m ml.evaluation.report_danish --results ../output/datasets/danish_benchmark/results.json --docs-dir ../docs",
        "python -B -m pytest -q -p no:cacheprovider tests",
        "```", "",
        "The benchmark requires a fresh output directory to preserve prior protocol and selection records. After this run, further comparisons on 2013 are exploratory reuse. "
        "Original and normalized patient rows, local predictions and all eight model artifacts remain in ignored `output/datasets/` directories; only aggregate reports/provenance are added to documentation.", "",
        "Each saved artifact was reloaded and reproduced all later-cohort probabilities bit-for-bit. The benchmark captured no fit warnings. "
        "All artifacts are marked research-only with a native Danish schema that the KTAS loader rejects. Both active model SHA256 hashes are unchanged. "
        "RAKSHA's live form, workflow rules and serving model were not altered. See `DANISH_ED_VERIFICATION.json` for final regression checks.", "",
        "Aggregate metrics: `DANISH_ED_BENCHMARK_RESULTS.json`. Data audit: `DANISH_ED_IMPORT_PROFILE.json`.", ""]
    (docs_dir / "DANISH_ED_BENCHMARK_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    figure_dir = docs_dir / "figures"
    figure_dir.mkdir(parents=True, exist_ok=True)
    with plt.rc_context({"font.size": 10}):
        fig, axes = plt.subplots(1, 2, figsize=(15, 6.7), gridspec_kw={"width_ratios": [1.5, 1]})
        values = [r["later_all_labels_metrics"]["accuracy"]*100 for r in rows]
        colours = ["#2378b5" if r["spec"]["family"] == "neural" else "#657887" for r in rows]
        axes[0].barh(range(len(rows)), values, color=colours)
        axes[0].set_yticks(range(len(rows)), [NAMES[r["spec"]["id"]] for r in rows])
        axes[0].invert_yaxis()
        for i, value in enumerate(values):
            axes[0].text(value+.8, i, f"{value:.2f}%", va="center", fontsize=9)
        axes[0].axvline(baseline*100, color="#b85f18", linestyle="--", label=f"Always yellow: {baseline*100:.2f}%")
        axes[0].axvline(95, color="#b02a37", linestyle=":", label="95% target")
        axes[0].set(xlim=(0, 103), xlabel="Exact colour accuracy (%)", title="Later-cohort accuracy (6,285 records)")
        axes[0].legend(loc="lower right", fontsize=8)
        matrix = np.asarray(sel["confusion_matrix"])
        proportions = matrix / matrix.sum(axis=1, keepdims=True)
        axes[1].imshow(proportions, cmap="Blues", vmin=0, vmax=1)
        for i in range(5):
            for j in range(5):
                axes[1].text(j, i, f"{matrix[i,j]}\n{proportions[i,j]*100:.1f}%", ha="center", va="center", fontsize=9,
                    color="white" if proportions[i,j] > .6 else "#102b40")
        axes[1].set(xticks=range(5), yticks=range(5), xticklabels=sel["label_order"], yticklabels=sel["label_order"],
            xlabel="Predicted colour", ylabel="Actual colour", title="CV-selected Extra Trees: counts / row %")
        fig.suptitle("New Danish ED dataset: HAPT training -> DEPT evaluation", fontsize=15)
        fig.text(.5, .025, "Blue has no training examples. This measures native Danish colours, not KTAS. Blue bars indicate neural networks.", ha="center", fontsize=10)
        fig.tight_layout(rect=(0, .06, 1, .94))
        fig.savefig(figure_dir / "danish_ed_benchmark.png", dpi=160)
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--docs-dir", type=Path, required=True)
    args = parser.parse_args()
    render(args.results, args.docs_dir)


if __name__ == "__main__":
    main()
