"""Report the larger native dataset experiment, matched comparisons and caveats."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ..data.prepare_nhamcs_expanded import TARGET

NAMES = {"linear_reason_svd": "Linear + reason SVD", "xgb_native_missing_d3": "XGBoost depth 3, five reasons",
    "xgb_native_missing_d5": "XGBoost depth 5, five reasons", "xgb_three_reasons_d3": "XGBoost depth 3, three reasons",
    "neural_reason_relu": "ReLU neural + reason SVD", "neural_reason_tanh_weighted": "Weighted tanh neural + reason SVD",
    "shallow_xgb_neural_mean": "Depth-3 XGBoost + neural", "deep_xgb_neural_mean": "Depth-5 XGBoost + neural",
    "two_xgb_neural_mean": "Two XGBoost models + neural"}


def paired_interval(actual, old_predicted, new_predicted, groups, seed=42):
    actual, old_predicted, new_predicted, groups = map(np.asarray, [actual, old_predicted, new_predicted, groups])
    if not len(actual) or not (actual.shape == old_predicted.shape == new_predicted.shape == groups.shape):
        raise ValueError("Paired comparisons require the same nonempty encounters in matching order")
    difference = (actual == new_predicted).astype(int)-(actual == old_predicted).astype(int)
    values = pd.DataFrame({"group": groups, "rows": 1, "delta_correct": difference})
    totals = values.groupby("group")[["rows", "delta_correct"]].sum().to_numpy(float)
    rng = np.random.default_rng(seed)
    draws = totals[rng.integers(0, len(totals), (1000, len(totals)))].sum(axis=1)
    return {"correct_prediction_difference": int(difference.sum()), "accuracy_difference": float(difference.mean()),
        "accuracy_difference_95_interval": np.quantile(draws[:, 1]/draws[:, 0], [.025, .975]).tolist(),
        "masked_hospital_codes": len(totals), "method": "1000 paired masked-hospital bootstrap draws; descriptive, not design-based national inference"}


def render(results, data_path, docs):
    results, docs = Path(results), Path(docs)
    r = json.loads(results.read_text(encoding="utf-8"))
    directory = results.parent
    recent, expanded = r["regime_results"]
    test = pd.read_csv(data_path, dtype={TARGET: str})
    test = test[test.year.eq(2022)]
    predictions = {}
    for regime in [recent, expanded]:
        with np.load(directory / f"{regime['name']}_probabilities.npz", allow_pickle=False) as saved:
            if not np.array_equal(saved["encounter_ids"], test.encounter_id.to_numpy(dtype=str)):
                raise ValueError("Evaluation encounter ordering differs between regimes")
            predictions[regime["name"]] = {p["id"]: np.asarray(["1", "2", "3", "4", "5"])[saved[p["id"]].argmax(axis=1)] for p in r["protocol"]["policies"]}
    old_predictions, new_predictions = predictions[recent["name"]], predictions[expanded["name"]]
    selected_delta = paired_interval(test[TARGET].to_numpy(), old_predictions[recent["selected_policy"]["id"]],
        new_predictions[expanded["selected_policy"]["id"]], test.hospital_group.to_numpy())
    matched_delta = paired_interval(test[TARGET].to_numpy(), old_predictions[expanded["selected_policy"]["id"]],
        new_predictions[expanded["selected_policy"]["id"]], test.hospital_group.to_numpy())
    r["paired_history_comparisons"] = {"each_regime_selected_on_2021": selected_delta, "same_expanded_selected_policy_in_both_regimes": matched_delta}
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "NHAMCS_EXPANDED_RESULTS.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
    (docs / "NHAMCS_EXPANDED_IMPORT_PROFILE.json").write_text(json.dumps(r["data_profile"], indent=2), encoding="utf-8")
    pct = lambda v: f"{100*v:.2f}%"
    old, new = recent["selected_test_metrics"], expanded["selected_test_metrics"]
    old_rows = {a["policy"]["id"]: a for a in recent["results"]}
    rows = sorted(expanded["results"], key=lambda a: -a["test_metrics"]["accuracy_exact"])
    ci = selected_delta["accuracy_difference_95_interval"]
    lines = ["# Larger dataset and new native-urgency models", "", "Completed 10 November 2026 (Asia/Calcutta client date).", "",
        f"**Outcome:** expanded the official CDC cohort to **{r['protocol']['eligible_rows']:,} eligible visits** from "
        f"{r['protocol']['raw_rows']:,} released visits. Final expanded training used **{expanded['final_training_rows']:,} records**, "
        f"compared with {recent['final_training_rows']:,} in the recent-history control. "
        f"On all {new['rows']:,} eligible 2022 cases, selected-model accuracy changed from **{pct(old['accuracy_exact'])} to {pct(new['accuracy_exact'])}** "
        f"({selected_delta['correct_prediction_difference']} additional correct predictions). "
        f"Immediate/emergent recall changed from **{pct(old['immediate_emergent_recall'])} to {pct(new['immediate_emergent_recall'])}**. "
        "The 95% goal remains unmet; the larger history did not produce a substantial improvement or support model promotion.", "",
        "## Bigger data actually used", "",
        "The source is the [CDC/NCHS NHAMCS public-use emergency-department data](https://www.cdc.gov/nchs/nhamcs/documentation/index.html). "
        "Four new releases (2015-2018) extend the previous 2019-2022 source. All eight original SAS archives were obtained from the official CDC server, "
        "with URLs, byte counts and SHA256 hashes recorded. The new cohort is about 2.22 times the previous 36,031-record CDC cohort and about 63 times "
        "the 1,267-record KTAS cohort. It contains real released visits; no generated patients were added.", "",
        "| Year | Released visits | Eligible labelled age-16+ visits |",
        "|---|---:|---:|"]
    for year in r["data_profile"]["years"]:
        lines.append(f"| {year['year']} | {year['raw_rows']:,} | {year['retained_rows']:,} |")
    lines += ["", "Eligibility requires a documented IMMEDR category 1-5 and recorded/calculated age 16-120; "
        "records whose age derives from an imputed birth date are excluded. Missing vital signs do not exclude evaluation cases. "
        "Measured zeros are preserved; negative/special/out-of-range readings become missing. TEMPF's implied decimal is decoded before conversion "
        "from Fahrenheit to Celsius. Initial vital signs and patient reason-for-visit codes are the only predictors. "
        "Survey weights and masked hospital/encounter keys are metadata; outcomes, diagnoses, procedures, laboratory tests, waiting times and post-triage vitals are excluded.", "",
        "**Target distinction:** `nhamcs_immediacy` is the native CDC IMMEDR category, not expert KTAS or a guaranteed ESI assignment. "
        "The [2015 codebook](https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc15_ed.pdf) explains that "
        "some three-/four-level hospital systems are rescaled by CDC into these five categories. The project preserves released categories; "
        "it does not map them into expert KTAS or RAKSHA workflow risk. This experiment therefore does not change the measured accuracy of the existing KTAS model.", "",
        "RAKSHA currently supplies free-text complaints rather than five native NHAMCS reason codes. These source models require the coded inputs; "
        "no unvalidated complaint-to-code mapping or form change was introduced.", "",
        "## New fields and techniques", "",
        "- **Five patient reasons:** previous source experiments imported RFV1-3. This adds RFV4/5, available as intake reasons. "
        "Primary and secondary roles remain distinct; repeated secondary reasons contribute counts. Full codes and their first three digits become symbolic tokens. "
        "Prefixes are string features, not invented diagnoses or English complaints.",
        "- **Native-missing-value XGBoost:** depths 3 and 5, 400 rounds, learning rate 0.04, L2 10, L1 0.1, minimum child weight 5, "
        "subsampling/column sampling 0.85. Eight raw numeric columns retain NaN so the tree can learn split directions for missing readings. "
        "[Feature hashing](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.FeatureHasher.html) encodes reason tokens into 512 nonnegative columns. "
        "Dense matrices preserve explicit numeric zero separately from missing; hash collisions are possible.",
        "- **Train-only coded-reason projections:** DictVectorizer, TF-IDF and 32-component SVD learn from each training partition. "
        "This compresses code co-occurrence; it is not a pretrained medical-language encoder. Numeric median imputation/missing flags and standardization "
        "are used by the linear/neural models. Future codes cannot expand the learned dictionary.",
        "- **Neural models:** ReLU and weighted tanh networks with hidden layers 64/32, Adam learning rate 0.001, L2 0.3, batch 256, "
        "80-epoch ceiling and patience 10. Weighted tanh uses square-root inverse-frequency loss weights, capped at four and normalized to mean one, "
        "with no oversampling. Inner stopping uses grouped raw intake signatures and log loss; preprocessing is fitted after the inner split, "
        "then refitted with fresh weights on all permitted training data for the selected epoch count.",
        "- **Controls and combinations:** a linear reason-SVD control, a three-reason XGBoost control, and three fixed XGBoost/neural probability means. "
        "Six base configurations and nine policies are evaluated in each history regime.", "",
        "## Controlled temporal comparison", "",
        "| Regime | Initial model training | Selection | Final refit | Evaluation |",
        "|---|---|---|---|---|",
        "| Recent history | 2019-2020: 18,681 visits | 2021: 8,939 | 2019-2021: 27,620 | 2022: 8,411 |",
        "| Expanded history | 2015-2020: 62,798 visits | Same 2021 visits | 2015-2021: 71,737 | Same 2022 visits |", "",
        "Candidate settings are fixed before fitting. Each regime chooses the highest 2021 exact accuracy, with macro-F1 and immediate/emergent recall "
        "breaking ties. Both selection records are saved before any 2022 predictions are scored. Every fixed candidate is then refitted on its past years. "
        "All eligible 2022 records remain in the denominator, including missing vitals. The 2022 cohort was inspected in earlier project experiments, "
        "so this is exploratory temporal reuse, not a fresh independent test. Stable patient IDs and cross-year hospital identity are unavailable. "
        "Exact past/input matches are audited rather than treated as proof of repeat patients or removed from evaluation.", "",
        f"Recent-history selected policy: `{recent['selected_policy']['id']}`. Expanded-history selected policy: `{expanded['selected_policy']['id']}`.", "",
        "| Fixed policy | Recent-history accuracy | Expanded-history accuracy | Expanded macro-F1 | Expanded immediate/emergent recall |",
        "|---|---:|---:|---:|---:|"]
    for row in rows:
        identifier, m = row["policy"]["id"], row["test_metrics"]
        name = NAMES[identifier] + (" (expanded selected)" if row["selected_on_2021"] else "")
        lines.append(f"| {name} | {pct(old_rows[identifier]['test_metrics']['accuracy_exact'])} | {pct(m['accuracy_exact'])} | {m['macro_f1']:.4f} | {pct(m['immediate_emergent_recall'])} |")
    lines += ["", f"Always predicting the training majority category ({expanded['majority_baseline']['predicted_class']}) scores "
        f"{pct(expanded['majority_baseline']['accuracy'])} on 2022. The expanded selected model got **{new['correct']:,}/{new['rows']:,}** correct; "
        f"95% would require at least **{r['target_95_required_correct']:,}/{new['rows']:,}** correct.", "",
        f"Comparing the separately selected procedures gives a **{selected_delta['accuracy_difference']*100:+.2f} percentage-point** change. "
        f"The descriptive paired masked-hospital bootstrap interval is **{ci[0]*100:+.2f} to {ci[1]*100:+.2f} points**. "
        f"Holding the expanded selected policy fixed in both histories changes its correct total by **{matched_delta['correct_prediction_difference']}** "
        f"({matched_delta['accuracy_difference']*100:+.2f} points). "
        "Adding earlier years changes both sample size and historical case mix, so this is not a pure causal estimate of sample-size benefit. "
        "The uncertainty calculation is descriptive and not a survey-design-based national inference.", "",
        "## Detection by native urgency category", "",
        "| Expanded selected model: actual category | Support | Precision | Exact-category recall | F1 |",
        "|---|---:|---:|---:|---:|"]
    for label, name in r["data_profile"]["labels"].items():
        m = new["per_class"][label]
        lines.append(f"| {label}: {name} | {m['support']:,} | {pct(m['precision'])} | {pct(m['recall'])} | {m['f1']:.4f} |")
    lines += ["", f"Immediate/emergent recall counts native categories 1/2 as detected when either 1 or 2 is predicted. "
        f"The expanded selected model detects only {pct(new['immediate_emergent_recall'])} of these visits. "
        f"Its less-urgent prediction rate is {pct(new['less_urgent_prediction_rate'])}. "
        "Most correct predictions come from common categories. The accuracy improvement does not compensate for weak high-acuity detection; "
        "these results do not support clinical deployment.", "",
        "## Did the added fields help?", ""]
    expanded_rows = {row["policy"]["id"]: row for row in expanded["results"]}
    full = expanded_rows["xgb_native_missing_d3"]["test_metrics"]
    short = expanded_rows["xgb_three_reasons_d3"]["test_metrics"]
    lines += [f"With the same expanded history and depth-3 XGBoost configuration, five reasons score {pct(full['accuracy_exact'])} "
        f"versus {pct(short['accuracy_exact'])} using the first three. "
        "This is a matched feature ablation, reported after the pre-test model choice; it does not justify reselecting a model on 2022.", "",
        "| Regime / neural model | Architecture | Selected epochs |",
        "|---|---|---:|"]
    for regime in [recent, expanded]:
        for row in regime["fit_audit"]:
            if "neural_training" in row["training"]:
                n = row["training"]["neural_training"]
                lines.append(f"| {regime['name']} / {NAMES[row['id']]} | {' -> '.join(map(str,n['architecture']))} | {n['selected_epoch']} |")
    lines += ["", "![Expanded-data comparison](figures/nhamcs_expanded.png)", "",
        "## Other larger sources searched", "",
        "- [Gu et al., 2026](https://doi.org/10.1186/s12873-026-01489-9) describes 113,302 cleaned triage entries; data are available from the corresponding author upon reasonable request, without a public download established here.",
        "- [Hinson et al., 2018](https://doi.org/10.1186/s12245-017-0161-8) describes 96,071 Brazilian encounters; a limited deidentified dataset requires written request and participating institutional review-board approval. Its reference score also uses retrospective encounter knowledge.",
        "- [Malaysian multimodal study, 2026](https://arxiv.org/abs/2607.16662) describes 11,102 triage records; a public patient-level release was not established from the available paper links. No records were acquired.",
        "- Full MIMIC-IV-ED remains a strong feature-matched candidate with credentialing, training and a data-use agreement. The open demo is too small for the requested larger-data experiment. No controlled-access mirror or synthetic substitute was used.", "",
        "## Files, checks and reproduction", "",
        "- `backend/ml/data/prepare_nhamcs_expanded.py`: eight-year official importer with five reasons and native target provenance; earlier four-year importer remains intact.",
        "- `backend/ml/training/nhamcs_expanded_models.py`: strict source schema, reason hashing/SVD, native-missing-value trees, neural models and probability fusion.",
        "- `backend/ml/training/nhamcs_expanded_benchmark.py`: matched temporal histories, pre-2022 selection, candidate/weighted scores, cluster intervals, persisted models and serving-hash checks.",
        "- `backend/ml/evaluation/report_nhamcs_expanded.py`: aggregate report, paired comparisons and plot.",
        "- `backend/tests/test_nhamcs_expanded.py`: 17 import, zero/missing, reason encoding, train-only preprocessing, temporal isolation, ablation and checkpoint checks.",
        "- `output/datasets/nhamcs_expanded/`: local original releases and normalized data; `output/datasets/nhamcs_expanded_models/`: local research models, predictions, protocols and results. Both remain ignored by git.", "",
        "From `backend/` using the optional `ml/training/requirements-boosting.txt` research environment:", "",
        "```powershell",
        "python -u -B -m ml.data.prepare_nhamcs_expanded",
        "python -u -B -m ml.training.nhamcs_expanded_benchmark --package-dir ../output/dataset_readers",
        "python -B -m ml.evaluation.report_nhamcs_expanded --results ../output/datasets/nhamcs_expanded_models/results.json --data ../output/datasets/nhamcs_expanded/native_intake.csv --docs-dir ../docs",
        "```", "",
        "Use a fresh benchmark output directory on repeat runs. `--package-dir` is only needed for the workspace-local optional libraries. "
        "Both selected checkpoints reproduced all evaluation probabilities after reload. All models have native research schemas and are excluded from the KTAS serving loader. "
        "RAKSHA's active model, clinical workflow rules and intake form were unchanged. Aggregate machine-readable results and audit: "
        "`NHAMCS_EXPANDED_RESULTS.json`, `NHAMCS_EXPANDED_IMPORT_PROFILE.json`, `NHAMCS_EXPANDED_VERIFICATION.json`.", ""]
    (docs / "NHAMCS_EXPANDED_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    (docs / "figures").mkdir(exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(15, 7), gridspec_kw={"width_ratios": [1.8, 1]})
    ordered = list(reversed(rows))
    yy = np.arange(len(ordered))
    axes[0].barh(yy-.17, [100*old_rows[a["policy"]["id"]]["test_metrics"]["accuracy_exact"] for a in ordered], .34,
                 label="27,620 recent-history training visits", color="#8ca6b9")
    axes[0].barh(yy+.17, [100*a["test_metrics"]["accuracy_exact"] for a in ordered], .34,
                 label="71,737 expanded-history training visits", color="#187c68")
    axes[0].set_yticks(yy, [NAMES[a["policy"]["id"]] for a in ordered], fontsize=9)
    axes[0].axvline(95, color="#ac3340", linestyle=":", label="95% target")
    axes[0].set(xlim=(0, 101), xlabel="Exact native-category accuracy (%)", title="Same 8,411 evaluation visits (2022)")
    axes[0].legend(loc="lower right", fontsize=8, framealpha=1.)
    xx = np.arange(2)
    axes[1].bar(xx-.17, [100*old["accuracy_exact"], 100*new["accuracy_exact"]], .34, label="Accuracy")
    axes[1].bar(xx+.17, [100*old["immediate_emergent_recall"], 100*new["immediate_emergent_recall"]], .34, label="Immediate/emergent recall")
    axes[1].set(xticks=xx, xticklabels=["Recent selected", "Expanded selected"], ylim=(0, 102), ylabel="Percent", title="Policies chosen on 2021")
    axes[1].axhline(95, color="#ac3340", linestyle=":")
    axes[1].legend(loc="upper center", bbox_to_anchor=(.5, .88), fontsize=8, framealpha=1.)
    fig.suptitle("Larger real dataset: NHAMCS 2015-2022", fontsize=16)
    fig.text(.5, .025, "Exploratory reuse of 2022. Native CDC urgency categories; these are not expert-KTAS performance scores.", ha="center", fontsize=10)
    fig.tight_layout(rect=(0, .06, 1, .94))
    fig.savefig(docs / "figures/nhamcs_expanded.png", dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--docs-dir", type=Path, required=True)
    args = parser.parse_args()
    render(args.results, args.data, args.docs_dir)


if __name__ == "__main__":
    main()
