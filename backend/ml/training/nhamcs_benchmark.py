"""Native NHAMCS temporal benchmark: 2019-20 train, 2021 select, 2022 test.

All fixed candidates are refit using 2019-2021 after selection is frozen. 2022
outcomes never choose models or hyperparameters. Outputs are research artifacts.
"""
import argparse
import hashlib
import json
import platform
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import accuracy_score, average_precision_score, f1_score, roc_auc_score
from threadpoolctl import threadpool_limits

from ..data.prepare_nhamcs import FEATURES, LABELS, SOURCE_URL, TARGET
from ..evaluation.metrics import accuracy_aware_score, build_metrics
from .nhamcs_models import SPECS, build_model


def temporal_partitions(data):
    if not set(data["year"]) <= {2019, 2020, 2021, 2022}:
        raise ValueError("Only the predeclared source years are supported")
    training = data[data["year"].isin([2019, 2020])].copy()
    validation = data[data["year"].eq(2021)].copy()
    test = data[data["year"].eq(2022)].copy()
    if any(frame.empty or set(frame[TARGET].astype(str)) != set(LABELS) for frame in [training, validation, test]):
        raise ValueError("All three temporal partitions must contain each native class")
    if data["encounter_id"].isna().any() or data["encounter_id"].duplicated().any():
        raise ValueError("Source encounter keys must be complete and unique")
    return training, validation, test


def evaluate(pipe, data):
    classes = [str(c) for c in pipe.named_steps["clf"].classes_]
    raw = pipe.predict_proba(data[FEATURES])
    probabilities = np.zeros((len(data), len(LABELS)))
    for column, cls in enumerate(classes):
        probabilities[:, list(LABELS).index(cls)] = raw[:, column]
    predicted = np.asarray(pipe.predict(data[FEATURES])).astype(str)
    metrics = native_metrics(data[TARGET].astype(str).to_numpy(), predicted, probabilities)
    return metrics, predicted, probabilities


def native_metrics(actual, predicted, probabilities=None):
    result = build_metrics(actual, predicted, list(LABELS), probabilities)
    result["immediate_emergent_recall"] = result.pop("urgent_recall_levels_1_2")
    result["immediate_emergent_precision"] = result.pop("urgent_precision_levels_1_2")
    result["less_urgent_prediction_rate"] = result.pop("undertriage_rate")
    for row in result["per_class"].values():
        # Per-visit Wilson intervals would ignore the hospital sampling clusters.
        row.pop("recall_95_ci", None)
    if probabilities is not None:
        high_acuity = np.isin(actual, ["1", "2"])
        high_probability = np.asarray(probabilities)[:, :2].sum(axis=1)
        result["immediate_emergent_roc_auc"] = (float(roc_auc_score(high_acuity, high_probability))
            if len(np.unique(high_acuity)) == 2 else None)
        result["immediate_emergent_average_precision"] = (float(average_precision_score(high_acuity, high_probability))
            if high_acuity.any() else None)
    result.update({"label_scale": "NHAMCS_IMMEDR", "target": TARGET})
    return result


def cluster_intervals(actual, predicted, groups, seed=42, draws=1000):
    values = pd.DataFrame({"group": groups, "rows": 1, "correct": actual == predicted,
        "high_acuity": np.isin(actual, ["1", "2"]),
        "caught": np.isin(actual, ["1", "2"]) & np.isin(predicted, ["1", "2"])})
    totals = values.groupby("group")[["rows", "correct", "high_acuity", "caught"]].sum().to_numpy(dtype=float)
    rng = np.random.default_rng(seed)
    sampled = totals[rng.integers(0, len(totals), size=(draws, len(totals)))].sum(axis=1)
    accuracy = sampled[:, 1] / sampled[:, 0]
    recall = sampled[:, 3] / np.maximum(1, sampled[:, 2])
    return {"accuracy_95_interval": np.quantile(accuracy, [.025, .975]).tolist(),
        "immediate_emergent_recall_95_interval": np.quantile(recall, [.025, .975]).tolist(),
        "method": f"{draws} masked-hospital-code bootstrap draws, unweighted observed visits; not design-based national intervals",
        "hospital_codes": len(totals)}


def run(args, specs=None, exploratory_repeat=False):
    specs = SPECS if specs is None else specs
    data = pd.read_csv(args.data, dtype={TARGET: str, **{n: str for n in FEATURES if n.startswith("reason_")}})
    training, validation, test = temporal_partitions(data)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    rankings = []
    for spec in specs:
        print(f"[select] training {spec['id']} on 2019-2020", flush=True)
        model = build_model(spec, args.seed)
        with threadpool_limits(limits=1):
            model.fit(training[FEATURES], training[TARGET].to_numpy())
        metrics, predicted, _ = evaluate(model, validation)
        score = float(accuracy_aware_score(validation[TARGET].to_numpy(), predicted))
        rankings.append({"spec": spec, "selection_score": score, "validation_metrics": metrics})
        print(f"[select] {spec['id']}: 2021 accuracy {metrics['accuracy']:.4f}, macro-F1 {metrics['macro_f1']:.4f}", flush=True)
    rankings.sort(key=lambda row: (-row["selection_score"], row["spec"]["id"]))
    selected_id = rankings[0]["spec"]["id"]
    selection = {"selected_id": selected_id,
        "objective": "0.4 macro-F1 + 0.3 exact accuracy + 0.3 recall of immediate/emergent levels 1/2",
        "selection_year": 2021, "rankings": rankings, "test_year_used_for_selection": False}
    # Persist the decision before evaluating even one 2022 test prediction.
    (args.output_dir / "selection_before_test.json").write_text(json.dumps(selection, indent=2), encoding="utf-8")
    past = pd.concat([training, validation], ignore_index=True)
    actual = test[TARGET].to_numpy()
    majority_class = past[TARGET].mode().iloc[0]
    majority = np.full(len(test), majority_class)
    majority_metrics = native_metrics(actual, majority)
    majority_metrics["predicted_class"] = majority_class
    results = []
    prediction_data = test[["encounter_id", "year", "hospital_group", "source_row", TARGET]].copy()
    for row in rankings:
        spec = row["spec"]
        print(f"[refit] {spec['id']}: 2019-2021 only, selected={spec['id']==selected_id}", flush=True)
        model = build_model(spec, args.seed)
        with threadpool_limits(limits=1):
            model.fit(past[FEATURES], past[TARGET].to_numpy())
        metrics, predicted, probabilities = evaluate(model, test)
        # These are visit-weighted descriptive summaries only. Full NHAMCS
        # population variance estimation requires the survey design.
        weighted = {"accuracy": float(accuracy_score(actual, predicted, sample_weight=test["survey_weight"])),
                    "macro_f1": float(f1_score(actual, predicted, labels=list(LABELS), average="macro",
                        sample_weight=test["survey_weight"], zero_division=0)),
                    "interpretation": "PATWT-weighted descriptive test scores, not a national performance claim"}
        intervals = cluster_intervals(actual, predicted, test["hospital_group"].to_numpy(), args.seed)
        prediction_data[spec["id"]] = predicted
        neural = spec["family"] == "neural_network"
        details = model.named_steps["clf"].training_details() if neural else None
        art = {"pipeline": model, "schema_version": "nhamcs-native-v1", "target_name": TARGET,
            "label_scale": "NHAMCS_IMMEDR", "classes": list(LABELS), "label_names": LABELS,
            "feature_names": FEATURES, "model_configuration": spec, "model_version": "nhamcs-research-1.0",
            "sklearn_version": sklearn.__version__, "source_url": SOURCE_URL, "research_only": True,
            "selected_on_2021": spec["id"] == selected_id, "test_metrics": metrics, "neural_training": details}
        joblib.dump(art, args.output_dir / f"{spec['id']}.joblib")
        results.append({"spec": spec, "selected_on_validation": spec["id"] == selected_id,
            "test_metrics": metrics, "test_cluster_intervals": intervals,
            "survey_weighted_test_summary": weighted, "neural_training": details})
        print(f"[test 2022] {spec['id']}: accuracy {metrics['accuracy']:.4f}, macro-F1 {metrics['macro_f1']:.4f}, immediate/emergent recall {metrics['immediate_emergent_recall']:.4f}", flush=True)
    prediction_path = args.output_dir / "test_predictions.csv"
    prediction_data.to_csv(prediction_path, index=False)
    # Audit identical observed inputs without treating ordinary matching clinical
    # values as evidence of a repeat patient. All 2022 visits remain in the test.
    signature = lambda df: pd.util.hash_pandas_object(df[FEATURES].fillna("__MISSING__").astype(str), index=False).to_numpy()
    shared = np.isin(signature(test), signature(past))
    report = {"reviewed_on": "2026-11-04", "dataset": "CDC/NCHS NHAMCS ED public-use files, 2019-2022",
        "source_url": SOURCE_URL, "data_sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
        "target": TARGET, "label_scale": "NHAMCS_IMMEDR", "label_names": LABELS, "feature_names": FEATURES,
        "specs_fixed_before_run": specs, "seed": args.seed,
        "exploratory_repeat_of_previous_test_year": exploratory_repeat,
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__,
                    "numpy": np.__version__, "pandas": pd.__version__},
        "split": {"initial_training_years": [2019, 2020], "initial_training_rows": len(training),
            "validation_year": 2021, "validation_rows": len(validation), "final_refit_years": [2019, 2020, 2021],
            "final_refit_rows": len(past), "test_year": 2022, "test_rows": len(test),
            "test_class_counts": test[TARGET].value_counts().sort_index().to_dict(),
            "test_hospital_codes": int(test["hospital_group"].nunique()),
            "test_rows_with_exact_past_intake_signature": int(shared.sum()), "encounter_id_overlap": 0,
            "stable_patient_or_crossyear_hospital_independence_established": False},
        "selection_before_test": selection, "majority_test_baseline": majority_metrics,
        "results": results, "test_predictions_sha256": hashlib.sha256(prediction_path.read_bytes()).hexdigest(),
        "active_artifact_replaced": False,
        "limitations": ["Native NHAMCS immediacy is not KTAS or ESI; accuracy numbers cannot be compared as the same task.",
            "Predictive scores concern retained observed US visits aged >=16 with recorded labels and non-imputed age.",
            "Substantial unknown/no-triage labels are excluded; no labels are fabricated or imputed.",
            "Year-separated evaluation does not establish separate patients or hospitals; public hospital codes are masked.",
            "Unweighted primary scores; PATWT summaries and hospital bootstrap are descriptive, not full national survey estimates.",
            "Coded patient reasons require source coding; no code-to-English-complaint or immediacy-to-KTAS mapping is invented.",
            "2022 test outcomes never select models. All fixed models' test scores are shown descriptively after selection.",
            "Source-only research artifacts; no current RAKSHA model, workflow rule or database is replaced."]}
    if exploratory_repeat:
        report["limitations"].append("2022 was examined in the preceding benchmark. This follow-up is exploratory, not an untouched test.")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("../output/datasets/nhamcs_2019_2022/native_intake.csv"))
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/nhamcs_2019_2022/research_models"))
    parser.add_argument("--report", type=Path, default=Path("../docs/NHAMCS_BENCHMARK_RESULTS.json"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
