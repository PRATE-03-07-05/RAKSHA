"""Select on earlier Danish admissions; evaluate later DEPT colours once.

No target pooling, colour-to-KTAS conversion or clinical deployment. The later
cohort includes blue, which earlier HAPT training cannot learn. Headline scores
retain those records; a four-colour subset is separately labelled.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import warnings

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import (accuracy_score, average_precision_score, classification_report,
                             confusion_matrix, f1_score, roc_auc_score)
from sklearn.model_selection import StratifiedGroupKFold
from threadpoolctl import threadpool_limits

from ..data.prepare_danish_ed import FEATURES, LABELS, TRAIN_LABELS, TARGET, SOURCE_URL, RELEASES, sha256
from ..paths import ARTIFACT_PATH, MODELS_DIR, NEURAL_ARTIFACT_NAME
from .danish_models import SPECS, build_model


def signatures(data):
    frame = data[FEATURES].astype(float).astype("string").fillna("__MISSING__")
    return pd.util.hash_pandas_object(frame, index=False).astype(str).to_numpy()


def temporal_partitions(data):
    required = [*FEATURES, TARGET, "cohort", "label_scale", "release_row_id"]
    if not set(required) <= set(data) or data.empty:
        raise ValueError("Missing Danish cohort metadata or features")
    if data["release_row_id"].isna().any() or data["release_row_id"].duplicated().any():
        raise ValueError("Release row IDs must be unique and complete; these are not patient IDs")
    if set(data["cohort"]) != set(RELEASES):
        raise ValueError("Expected the two reviewed Danish cohorts")
    training = data[data.cohort.eq("primary_2009_2010")].copy()
    test = data[data.cohort.eq("later_2013")].copy()
    if (set(training.label_scale) != {"HAPT"} or set(test.label_scale) != {"DEPT"}
            or set(training[TARGET]) != set(TRAIN_LABELS) or not set(test[TARGET]) <= set(LABELS)):
        raise ValueError("Unexpected native Danish scale or class support")
    # Use only future INPUT signatures for overlap purging, never future labels.
    # Matching rounded measurements do not prove matching patient identities.
    overlap = np.isin(signatures(training), signatures(test))
    train_count = len(training)
    training = training.loc[~overlap].reset_index(drop=True)
    test = test.reset_index(drop=True)
    if set(training[TARGET]) != set(TRAIN_LABELS):
        raise ValueError("Signature purging removed an entire training class")
    audit = {"earlier_rows_before_purge": train_count, "earlier_rows_purged": int(overlap.sum()),
             "earlier_training_rows": len(training), "later_test_rows": len(test),
             "exact_input_signature_overlap_after_purge": int(np.intersect1d(signatures(training), signatures(test)).size),
             "patient_independence_established": False}
    return training, test, audit


def native_metrics(actual, predicted, probabilities=None, labels=LABELS):
    actual, predicted = np.asarray(actual).astype(str), np.asarray(predicted).astype(str)
    if len(actual) == 0 or actual.shape != predicted.shape or not set(actual) <= set(labels) or not set(predicted) <= set(labels):
        raise ValueError("Invalid native Danish evaluation labels")
    high, predicted_high = np.isin(actual, ["red", "orange"]), np.isin(predicted, ["red", "orange"])
    rank = {label: i for i, label in enumerate(LABELS)}
    report = classification_report(actual, predicted, labels=labels, output_dict=True, zero_division=0)
    result = {"rows": len(actual), "correct": int((actual == predicted).sum()),
        "accuracy": float(accuracy_score(actual, predicted)),
        "macro_f1": float(f1_score(actual, predicted, labels=labels, average="macro", zero_division=0)),
        "balanced_accuracy_fixed_labels": float(np.mean([report[label]["recall"] for label in labels])),
        "red_or_orange_recall": float((high & predicted_high).sum() / high.sum()) if high.any() else None,
        "red_or_orange_precision": float((high & predicted_high).sum() / predicted_high.sum()) if predicted_high.any() else 0.,
        "less_urgent_prediction_rate": float(np.mean([rank[p] > rank[a] for a, p in zip(actual, predicted)])),
        "mean_absolute_colour_distance": float(np.mean([abs(rank[p]-rank[a]) for a, p in zip(actual, predicted)])),
        "label_order": list(labels), "per_class": {label: report[label] for label in labels},
        "confusion_matrix": confusion_matrix(actual, predicted, labels=labels).tolist()}
    if probabilities is not None:
        probs = np.asarray(probabilities, dtype=float)
        if probs.shape != (len(actual), len(LABELS)) or not np.isfinite(probs).all() or (probs < 0).any() or not np.allclose(probs.sum(axis=1), 1.):
            raise ValueError("Invalid colour probability matrix")
        result["log_loss"] = float(-np.log(np.clip(probs[np.arange(len(actual)), [rank[a] for a in actual]], np.finfo(float).eps, 1.)).mean())
        result["red_or_orange_roc_auc"] = float(roc_auc_score(high, probs[:, :2].sum(axis=1))) if len(np.unique(high)) == 2 else None
        result["red_or_orange_average_precision"] = float(average_precision_score(high, probs[:, :2].sum(axis=1))) if high.any() else None
    return result


def aligned_probabilities(model, frame):
    raw = model.predict_proba(frame[FEATURES])
    result = np.zeros((len(frame), len(LABELS)))
    for column, label in enumerate(model.named_steps["clf"].classes_):
        result[:, LABELS.index(str(label))] = raw[:, column]
    return result


def select_score(metrics):
    return .4 * metrics["macro_f1"] + .3 * metrics["accuracy"] + .3 * metrics["red_or_orange_recall"]


def grouped_folds(training, seed):
    y, groups = training[TARGET].to_numpy(), signatures(training)
    splits = list(StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=seed).split(training, y, groups))
    for train_idx, val_idx in splits:
        if np.intersect1d(groups[train_idx], groups[val_idx]).size or set(y[train_idx]) != set(TRAIN_LABELS) or set(y[val_idx]) != set(TRAIN_LABELS):
            raise ValueError("Cannot form valid earlier-cohort grouped folds")
    return splits


def fit_with_warnings(model, X, y):
    with warnings.catch_warnings(record=True) as captured, threadpool_limits(limits=1):
        warnings.simplefilter("always")
        model.fit(X, y)
    counts = {}
    for warning in captured:
        key = f"{warning.category.__name__}: {warning.message}"
        counts[key] = counts.get(key, 0) + 1
    return counts


def signature_bootstrap(actual, predicted, groups, seed=42, draws=1000):
    values = pd.DataFrame({"group": groups, "rows": 1, "correct": np.asarray(actual) == np.asarray(predicted)})
    totals = values.groupby("group")[["rows", "correct"]].sum().to_numpy(float)
    rng = np.random.default_rng(seed)
    samples = np.empty(draws)
    for i in range(draws):
        counts = totals[rng.integers(0, len(totals), len(totals))].sum(axis=0)
        samples[i] = counts[1] / counts[0]
    return {"accuracy_95_interval": np.quantile(samples, [.025, .975]).tolist(), "groups": len(totals),
            "method": f"{draws} exact-intake-signature cluster bootstrap draws; approximate, not patient/site validation"}


def active_hashes():
    return {p.name: sha256(p) if p.exists() else None for p in [ARTIFACT_PATH, MODELS_DIR / NEURAL_ARTIFACT_NAME]}


def run(args):
    out = args.output_dir.resolve()
    research_root = Path(__file__).resolve().parents[3] / "output" / "datasets"
    if not out.is_relative_to(research_root.resolve()) or out == research_root.resolve():
        raise ValueError("Danish research output must be a subdirectory of repository output/datasets")
    out.mkdir(parents=True, exist_ok=True)
    if (out / "protocol_before_fitting.json").exists():
        raise ValueError("Use a fresh output directory; repeats of the later cohort are exploratory")
    data = pd.read_csv(args.data, dtype={TARGET: str, "release_row_id": str})
    profile = json.loads(args.data.with_suffix(".profile.json").read_text(encoding="utf-8"))
    if profile["derived_sha256"] != sha256(args.data) or profile["target"] != TARGET:
        raise ValueError("Prepared Danish data failed provenance validation")
    for cohort, release in RELEASES.items():
        if profile["cohorts"][cohort]["sha256"] != release["sha256"]:
            raise ValueError("Unexpected Danish source provenance")
    before = active_hashes()
    training, test, audit = temporal_partitions(data)
    splits = grouped_folds(training, args.seed)
    protocol = {"created_utc": datetime.now(timezone.utc).isoformat(), "source": SOURCE_URL,
        "data_sha256": sha256(args.data), "seed": args.seed, "feature_names": FEATURES,
        "specs_fixed_before_fitting": SPECS,
        "selection": "3-fold grouped earlier-cohort OOF; 0.4 macro-F1 + 0.3 accuracy + 0.3 red/orange recall",
        "test": "All eligible 2013 rows, including unseen blue; no future-label model selection or stopping",
        "overlap_policy": "Purge earlier rows matching a later input signature; keep every eligible later row",
        "zero_policy": "Preserve all observed zeros; also report performance excluding all-four-zero rows descriptively",
        "caveats": ["HAPT changed to DEPT", "No stable patient IDs across periods", "Selected admissions, not all ED arrivals",
                    "Four observed training classes; five observed later classes", "No independently adjudicated KTAS labels"],
        "active_model_hashes_before": before}
    (out / "protocol_before_fitting.json").write_text(json.dumps(protocol, indent=2), encoding="utf-8")
    fold_audit = [{"fold": i+1, "train_rows": len(tr), "validation_rows": len(va),
                   "input_group_overlap": 0} for i, (tr, va) in enumerate(splits)]
    rankings = []
    for spec in SPECS:
        predicted = np.empty(len(training), dtype=object)
        fold_scores, fit_warnings = [], []
        for fold, (tr, va) in enumerate(splits):
            print(f"[select] {spec['id']} fold {fold+1}/3", flush=True)
            model = build_model(spec, args.seed)
            fit_warnings.append(fit_with_warnings(model, training.iloc[tr][FEATURES], training.iloc[tr][TARGET].to_numpy()))
            pred = model.predict(training.iloc[va][FEATURES])
            predicted[va] = pred
            fold_scores.append(native_metrics(training.iloc[va][TARGET], pred, labels=TRAIN_LABELS))
        metrics = native_metrics(training[TARGET], predicted, labels=TRAIN_LABELS)
        rankings.append({"spec": spec, "selection_score": select_score(metrics), "earlier_oof_metrics": metrics,
                         "fold_metrics": fold_scores, "fit_warnings": fit_warnings})
        print(f"[select] {spec['id']}: accuracy={metrics['accuracy']:.4f} macro_f1={metrics['macro_f1']:.4f}", flush=True)
    rankings.sort(key=lambda r: (-r["selection_score"], r["spec"]["id"]))
    selected_id = rankings[0]["spec"]["id"]
    selection = {"selected_id": selected_id, "rankings": rankings, "fold_audit": fold_audit,
                 "selected_utc": datetime.now(timezone.utc).isoformat(), "test_metrics_seen": False}
    selection_path = out / "selection_before_test.json"
    selection_path.write_text(json.dumps(selection, indent=2), encoding="utf-8")
    actual = test[TARGET].to_numpy(dtype=str)
    majority_class = training[TARGET].mode().iloc[0]
    baseline = native_metrics(actual, np.full(len(test), majority_class))
    baseline["predicted_class"] = majority_class
    predictions = test[["release_row_id", TARGET]].copy()
    results = []
    for row in rankings:
        spec = row["spec"]
        print(f"[refit] {spec['id']}, selected={spec['id'] == selected_id}", flush=True)
        model = build_model(spec, args.seed)
        fit_warnings = fit_with_warnings(model, training[FEATURES], training[TARGET].to_numpy())
        probabilities = aligned_probabilities(model, test)
        # predict preserves the estimator's tie-breaking, independently of report label order.
        predicted = np.asarray(model.predict(test[FEATURES])).astype(str)
        metrics = native_metrics(actual, predicted, probabilities)
        known = np.isin(actual, TRAIN_LABELS)
        nonzero = ~test[FEATURES[1:]].eq(0).all(axis=1).to_numpy()
        details = model.named_steps["clf"].training_details() if spec["family"] == "neural" else None
        artifact = {"pipeline": model, "schema_version": "danish-colour-research-v1", "target_name": TARGET,
            "label_scale": "HAPT_TRAIN_DEPT_EVALUATION", "classes": model.named_steps["clf"].classes_.tolist(),
            "feature_names": FEATURES, "model_configuration": spec, "model_version": "danish-research-1.0",
            "sklearn_version": sklearn.__version__, "research_only": True, "source_url": SOURCE_URL,
            "data_sha256": protocol["data_sha256"], "selection_sha256": sha256(selection_path),
            "selected_on_earlier_cohort": spec["id"] == selected_id, "neural_training": details}
        artifact_path = out / f"{spec['id']}.joblib"
        joblib.dump(artifact, artifact_path)
        loaded = joblib.load(artifact_path)
        loaded_probs = aligned_probabilities(loaded["pipeline"], test)
        if not np.array_equal(loaded_probs, probabilities):
            raise AssertionError("Saved Danish model did not reproduce predictions")
        predictions[spec["id"]] = predicted
        np.savez_compressed(out / f"{spec['id']}_probabilities.npz", actual=actual,
                            predicted=predicted, probabilities=probabilities, class_order=np.asarray(LABELS))
        results.append({"spec": spec, "selected_on_earlier_cohort": spec["id"] == selected_id,
            "later_all_labels_metrics": metrics,
            "later_four_colour_subset_metrics": native_metrics(actual[known], predicted[known], probabilities[known], labels=TRAIN_LABELS),
            "later_excluding_all_four_zero_metrics": native_metrics(actual[nonzero], predicted[nonzero], probabilities[nonzero]),
            "accuracy_interval": signature_bootstrap(actual, predicted, signatures(test), args.seed),
            "neural_training": details, "refit_warnings": fit_warnings,
            "artifact_sha256": sha256(artifact_path), "reload_probabilities_bitwise_equal": True})
        print(f"[later] {spec['id']}: accuracy={metrics['accuracy']:.4f} macro_f1={metrics['macro_f1']:.4f} red_orange_recall={metrics['red_or_orange_recall']:.4f}", flush=True)
    predictions.to_csv(out / "later_predictions.csv", index=False)
    after = active_hashes()
    if before != after:
        raise AssertionError("An active serving artifact changed during research")
    report = {"dataset": "Danish ED Dryad m2bq5", "source_url": SOURCE_URL, "protocol": protocol,
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__, "numpy": np.__version__, "pandas": pd.__version__},
        "import_profile": profile, "partitions": {**audit,
            "earlier_class_counts": training[TARGET].value_counts().to_dict(),
            "later_class_counts": test[TARGET].value_counts().to_dict(),
            "all_later_eligible_rows_retained": True},
        "selection_before_test": selection, "selection_file_sha256": sha256(selection_path),
        "majority_baseline": baseline, "results": results, "active_model_hashes_after": after,
        "serving_artifacts_unchanged": True, "completed_utc": datetime.now(timezone.utc).isoformat(),
        "interpretation": "Temporal and protocol-shift source benchmark, not KTAS accuracy or proof of clinical readiness. Other candidates' test scores are descriptive; do not reselect using them."}
    (out / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
