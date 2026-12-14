"""Compare recent vs expanded NHAMCS history with new intake representations.

Both regimes select on 2021 before scoring 2022. The latter has been inspected in
prior experiments, so this is exploratory temporal reuse, not fresh validation.
"""
import argparse
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
import platform
import sys
import warnings

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import accuracy_score, f1_score
from threadpoolctl import threadpool_limits

from ..data.prepare_nhamcs_expanded import FEATURES, REASONS, TARGET, YEARS, digest
from .accuracy_optimization import active_hashes
from .nhamcs_benchmark import native_metrics, cluster_intervals
from .nhamcs_expanded_models import CLASSES, SPECS, POLICIES, ExpandedNHAMCSModel, ExpandedNHAMCSFusion

REGIMES = {"recent_2019_2021": list(range(2019, 2022)), "expanded_2015_2021": list(range(2015, 2022))}


def partition(data, years):
    if set(data.year) != set(YEARS) or data.encounter_id.isna().any() or data.encounter_id.duplicated().any():
        raise ValueError("Expected eight reviewed source years and unique release encounter keys")
    training = data[data.year.isin([y for y in years if y < 2021])].copy()
    validation = data[data.year.eq(2021)].copy()
    final = data[data.year.isin(years)].copy()
    test = data[data.year.eq(2022)].copy()
    for frame in [training, validation, final, test]:
        if frame.empty or set(frame[TARGET]) != set(CLASSES):
            raise ValueError("Every temporal partition requires all five native classes")
    if set(training.encounter_id) & set(validation.encounter_id) or set(final.encounter_id) & set(test.encounter_id):
        raise ValueError("Temporal encounter overlap")
    return training, validation, final, test


def score(actual, probabilities):
    probabilities = np.asarray(probabilities, dtype=float)
    probabilities = probabilities/probabilities.sum(axis=1, keepdims=True)
    predicted = np.asarray(CLASSES)[probabilities.argmax(axis=1)]
    result = native_metrics(actual, predicted, probabilities)
    result.update({"correct": int((np.asarray(actual) == predicted).sum()), "rows": len(actual),
                   "accuracy_exact": float(np.mean(np.asarray(actual) == predicted))})
    return result, predicted


def blend(policy, probabilities):
    return np.mean([probabilities[name] for name in policy["members"]], axis=0)


def rank(actual, probabilities):
    rows = [{"policy": p, "metrics": score(actual, blend(p, probabilities))[0]} for p in POLICIES]
    return sorted(rows, key=lambda r: (-r["metrics"]["accuracy_exact"], -r["metrics"]["macro_f1"],
        -r["metrics"]["immediate_emergent_recall"], r["policy"]["id"]))


def fit_predict(spec, training, held, seed):
    with warnings.catch_warnings(record=True) as caught, threadpool_limits(limits=1):
        warnings.simplefilter("always")
        model = ExpandedNHAMCSModel(spec, seed).fit(training[FEATURES], training[TARGET].to_numpy())
        probabilities = model.predict_proba(held[FEATURES])
    return {"id": spec["id"], "model": model, "probabilities": probabilities,
        "training": model.training_details(),
        "warnings": list(dict.fromkeys(f"{w.category.__name__}: {w.message}" for w in caught))}


def fits(training, held, seed, jobs):
    with joblib.parallel_config(backend="loky", n_jobs=jobs, inner_max_num_threads=1):
        return joblib.Parallel()(joblib.delayed(fit_predict)(spec, training, held, seed) for spec in SPECS)


def input_signatures(frame):
    return pd.util.hash_pandas_object(frame[FEATURES].fillna("__MISSING__").astype(str), index=False).astype(str).to_numpy()


def run(args):
    if args.package_dir:
        sys.path.insert(0, str(args.package_dir.resolve()))
    import xgboost
    output = args.output_dir.resolve()
    root = Path(__file__).resolve().parents[3]
    if not output.is_relative_to(root / "output/datasets") or output == root / "output/datasets" or not 1 <= args.jobs <= 3:
        raise ValueError("Use a research output subdirectory and one to three workers")
    output.mkdir(parents=True, exist_ok=True)
    if (output / "protocol_before_training.json").exists():
        raise ValueError("Use a fresh output directory to preserve existing results")
    before = active_hashes()
    data = pd.read_csv(args.data, dtype={TARGET: str, **{name: str for name in REASONS}})
    profile = json.loads(args.data.with_suffix(".provenance.json").read_text(encoding="utf-8"))
    if profile["sha256"] != digest(args.data) or profile["target"] != TARGET:
        raise ValueError("Expanded intake data failed provenance checks")
    partitions = {name: partition(data, years) for name, years in REGIMES.items()}
    protocol = {"created_utc": datetime.now(timezone.utc).isoformat(), "reviewed_on": "2026-11-10",
        "dataset": "CDC/NCHS NHAMCS ED 2015-2022", "data_sha256": digest(args.data),
        "target": TARGET, "label_scale": "NHAMCS_IMMEDR", "features": FEATURES, "specs": SPECS, "policies": POLICIES,
        "regimes": REGIMES, "validation_year": 2021, "test_year": 2022, "test_year_previously_inspected": True,
        "selection": "Highest 2021 exact accuracy, then macro-F1 and immediate/emergent recall",
        "training_sampling": "All eligible observations, unweighted by survey design; training loss weights only where declared",
        "evaluated_cases": "Every eligible 2022 encounter, including missing vitals; no confidence-based filtering",
        "raw_rows": profile["raw_rows"], "eligible_rows": profile["eligible_rows"],
        "active_artifacts_before": before, "seed": args.seed,
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__,
            "xgboost": xgboost.__version__, "numpy": np.__version__, "pandas": pd.__version__}}
    (output / "protocol_before_training.json").write_text(json.dumps(protocol, indent=2), encoding="utf-8")
    selections = {}
    for name, (training, validation, _, _) in partitions.items():
        print(f"[select {name}] {len(training)} training / {len(validation)} 2021 validation; six models", flush=True)
        fitted = fits(training, validation, args.seed, args.jobs)
        probabilities = {row["id"]: row["probabilities"] for row in fitted}
        ranking = rank(validation[TARGET].to_numpy(), probabilities)
        selections[name] = {"selected_policy": ranking[0]["policy"], "ranking": ranking,
            "training_rows": len(training), "validation_rows": len(validation),
            "fit_audit": [{k: row[k] for k in ["id", "training", "warnings"]} for row in fitted]}
        for row in ranking:
            print(f"[2021 {name}] {row['policy']['id']}: accuracy={row['metrics']['accuracy_exact']:.4f}", flush=True)
        (output / f"selection_{name}.json").write_text(json.dumps(selections[name], indent=2), encoding="utf-8")
        del fitted
    selection_path = output / "all_selections_before_2022.json"
    selection_path.write_text(json.dumps(selections, indent=2), encoding="utf-8")
    regimes = []
    for name, (_, _, final, test) in partitions.items():
        print(f"[refit {name}] {len(final)} past / {len(test)} 2022 test", flush=True)
        fitted = fits(final, test, args.seed, args.jobs)
        probabilities = {row["id"]: row["probabilities"] for row in fitted}
        models = {row["id"]: row["model"] for row in fitted}
        actual = test[TARGET].to_numpy(dtype=str)
        selected = selections[name]["selected_policy"]
        results = []
        for policy in POLICIES:
            proba = blend(policy, probabilities)
            metrics, predicted = score(actual, proba)
            weighted = {"accuracy": float(accuracy_score(actual, predicted, sample_weight=test.survey_weight)),
                "macro_f1": float(f1_score(actual, predicted, labels=CLASSES, average="macro", zero_division=0, sample_weight=test.survey_weight)),
                "interpretation": "Descriptive PATWT-weighted score; not national clinical validation"}
            results.append({"policy": policy, "selected_on_2021": policy == selected, "test_metrics": metrics,
                            "survey_weighted_summary": weighted})
            print(f"[2022 {name}] {policy['id']}: accuracy={metrics['accuracy_exact']:.4f}, high_acuity_recall={metrics['immediate_emergent_recall']:.4f}", flush=True)
        selected_probs = blend(selected, probabilities)
        selected_metrics, predicted = score(actual, selected_probs)
        artifact_path = output / f"{name}_selected.joblib"
        artifact = {"pipeline": ExpandedNHAMCSFusion({key: models[key] for key in selected["members"]}, selected),
            "target_name": TARGET, "label_scale": "NHAMCS_IMMEDR", "schema_version": "nhamcs-expanded-research-v1",
            "feature_names": FEATURES, "classes": CLASSES, "selected_policy": selected, "research_only": True,
            "sklearn_version": sklearn.__version__, "xgboost_version": xgboost.__version__, "regime": name,
            "selection_sha256": digest(selection_path), "data_sha256": digest(args.data)}
        joblib.dump(artifact, artifact_path)
        reloaded = joblib.load(artifact_path)["pipeline"].predict_proba(test[FEATURES])
        if not np.array_equal(selected_probs, reloaded):
            raise AssertionError("Expanded NHAMCS checkpoint did not reproduce predictions")
        joblib.dump({"models": models, "regime": name, "research_only": True}, output / f"{name}_all_bases.joblib")
        np.savez_compressed(output / f"{name}_probabilities.npz", actual=actual, encounter_ids=test.encounter_id.to_numpy(dtype=str),
                            **{p["id"]: blend(p, probabilities) for p in POLICIES})
        majority_class = final[TARGET].mode().iloc[0]
        majority = native_metrics(actual, np.full(len(test), majority_class))
        majority["predicted_class"] = majority_class
        regimes.append({"name": name, "final_years": REGIMES[name], "final_training_rows": len(final), "test_rows": len(test),
            "test_class_counts": test[TARGET].value_counts().sort_index().to_dict(), "selected_policy": selected,
            "results": results, "selected_test_metrics": selected_metrics,
            "selected_cluster_interval": cluster_intervals(actual, predicted, test.hospital_group.to_numpy(), args.seed),
            "majority_baseline": majority, "fit_audit": [{k: row[k] for k in ["id", "training", "warnings"]} for row in fitted],
            "artifact_sha256": digest(artifact_path), "checkpoint_probabilities_bitwise_equal": True,
            "test_rows_with_exact_past_input_signature": int(np.isin(input_signatures(test), input_signatures(final)).sum())})
        (output / f"result_{name}.json").write_text(json.dumps(regimes[-1], indent=2), encoding="utf-8")
        del fitted, models, artifact
    after = active_hashes()
    if after != before:
        raise AssertionError("Serving artifact changed during source research")
    result = {"protocol": protocol, "data_profile": profile, "selection_before_test": selections,
        "regime_results": regimes, "target_95_required_correct": ceil(.95*len(partitions[next(iter(partitions))][3])),
        "selected_expanded_reached_95": regimes[-1]["selected_test_metrics"]["accuracy_exact"] >= .95,
        "active_artifacts_after": after, "serving_artifacts_unchanged": True, "completed_utc": datetime.now(timezone.utc).isoformat(),
        "interpretation": "Native NHAMCS exploratory temporal comparison. Not KTAS accuracy, independent hospital/patient validation, or a deployed RAKSHA model."}
    (output / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("../output/datasets/nhamcs_expanded/native_intake.csv"))
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/nhamcs_expanded_models"))
    parser.add_argument("--package-dir", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--jobs", type=int, default=3)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
