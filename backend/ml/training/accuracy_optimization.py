"""Bounded neural optimization; original expert KTAS, grouped selection, no deployment.

All existing KTAS splits have been inspected in earlier work. This is exploratory
research, including nested CV, and cannot establish independent 95% performance.
"""
import argparse
import hashlib
import json
from math import ceil
from pathlib import Path
import platform

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.model_selection import train_test_split
from threadpoolctl import threadpool_limits

from ..data.ktas import load_dataset
from ..evaluation.metrics import accuracy_aware_score, build_metrics
from ..paths import ARTIFACT_PATH, DEFAULT_KTAS_CSV, MODELS_DIR, NEURAL_ARTIFACT_NAME
from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from .experiments import grouped_splits, purge_overlap, row_groups
from .optimized_neural import candidate_model

CONTROL = {"kind": "adam", "layers": [128, 64], "activation": "tanh", "alpha": .1,
           "lr": .0005, "balance": 0., "weight_power": .5, "text_components": 64, "clinical_signals": True}
LBFGS_BASE = {"kind": "lbfgs", "layers": [32], "activation": "tanh", "alpha": 1.,
              "weight_power": 0., "text_components": 64, "clinical_signals": True}
SPECS = [
    {"id": "previous_tanh_grouped_stopping", **CONTROL},
    {"id": "adam_tanh_regularized_unweighted", **CONTROL, "layers": [64, 32], "alpha": 1., "weight_power": 0.},
    {"id": "adam_tanh_richer_text_mild_weights", **CONTROL, "layers": [64, 32], "alpha": 1.,
     "weight_power": .25, "text_components": 128, "text_max_features": 2048},
    {"id": "adam_relu_regularized_mild_weights", **CONTROL, "activation": "relu", "initialization": "he_normal",
     "alpha": 1., "weight_power": .25},
    {"id": "lbfgs_tanh_small", **LBFGS_BASE},
    {"id": "lbfgs_tanh_stronger_l2", **LBFGS_BASE, "layers": [64], "alpha": 10., "weight_power": .25},
    {"id": "lbfgs_relu_two_layers", **LBFGS_BASE, "layers": [32, 16], "activation": "relu", "weight_power": .25},
    {"id": "adam_three_seed_probability_mean", "kind": "ensemble", "base_spec": CONTROL, "seeds": [42, 73, 101]},
    {"id": "lbfgs_three_seed_probability_mean", "kind": "ensemble", "base_spec": LBFGS_BASE, "seeds": [42, 73, 101]},
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def active_hashes():
    return {str(path.name): digest(path) for path in [ARTIFACT_PATH, MODELS_DIR / NEURAL_ARTIFACT_NAME] if path.exists()}


def fit(spec, frame, seed):
    model = candidate_model(spec, seed)
    with threadpool_limits(limits=1):
        model.fit(frame[FEATURE_NAMES], frame[TARGET_NAME].to_numpy())
    return model


def probabilities(model, frame):
    with threadpool_limits(limits=1):
        raw = model.predict_proba(frame[FEATURE_NAMES])
    result = np.zeros((len(frame), len(CLASS_NAMES)))
    for index, label in enumerate(model.classes_):
        result[:, CLASS_NAMES.index(str(label))] = raw[:, index]
    if not np.isfinite(result).all() or not np.allclose(result.sum(axis=1), 1.):
        raise ValueError("Invalid neural probabilities")
    return result


def evaluate(model, frame):
    proba = probabilities(model, frame)
    predicted = np.asarray(CLASS_NAMES)[proba.argmax(axis=1)]
    return build_metrics(frame[TARGET_NAME].to_numpy(), predicted, CLASS_NAMES, proba), predicted, proba


class OptimizationSearch:
    def __init__(self, specs, folds=3, seed=42):
        self.specs, self.folds, self.seed = specs, folds, seed

    def compare(self, data, split_seed, label):
        splits = grouped_splits(data, self.folds, split_seed)
        ranking = []
        for spec in self.specs:
            proba = np.zeros((len(data), 5))
            folds = []
            for number, (train_idx, val_idx) in enumerate(splits, 1):
                train, validation = data.iloc[train_idx], data.iloc[val_idx]
                if set(row_groups(train)) & set(row_groups(validation)):
                    raise ValueError("Grouped optimization split overlaps")
                model = fit(spec, train, self.seed)
                metrics, _, fold_proba = evaluate(model, validation)
                proba[val_idx] = fold_proba
                folds.append({"fold": number, "metrics": metrics, "group_overlap": 0,
                              "neural_training": model.training_details()})
            predicted = np.asarray(CLASS_NAMES)[proba.argmax(axis=1)]
            metrics = build_metrics(data[TARGET_NAME].to_numpy(), predicted, CLASS_NAMES, proba)
            score = float(accuracy_aware_score(data[TARGET_NAME].to_numpy(), predicted))
            ranking.append({"spec": spec, "selection_score": score, "cv_metrics": metrics, "folds": folds})
            print(f"[{label}] {spec['id']}: grouped CV accuracy={metrics['accuracy']:.4f}, objective={score:.4f}", flush=True)
        return sorted(ranking, key=lambda row: (-row["selection_score"], row["spec"]["id"]))


def nested_evaluation(data, search):
    proba = np.zeros((len(data), 5))
    reports = []
    for number, (train_idx, val_idx) in enumerate(grouped_splits(data, 3, search.seed + 100), 1):
        training, validation = data.iloc[train_idx], data.iloc[val_idx]
        ranking = search.compare(training, search.seed + number, f"outer-{number}/inner")
        spec = ranking[0]["spec"]
        model = fit(spec, training, search.seed)
        metrics, _, fold_proba = evaluate(model, validation)
        proba[val_idx] = fold_proba
        overlap = len(set(row_groups(training)) & set(row_groups(validation)))
        assert overlap == 0
        reports.append({"fold": number, "selected_spec": spec, "training_rows": len(training),
            "validation_rows": len(validation), "group_overlap": overlap, "metrics": metrics})
        print(f"[outer-{number}] selected={spec['id']}, accuracy={metrics['accuracy']:.4f}", flush=True)
    predicted = np.asarray(CLASS_NAMES)[proba.argmax(axis=1)]
    return {"metrics": build_metrics(data[TARGET_NAME].to_numpy(), predicted, CLASS_NAMES, proba),
            "folds": reports, "source_rows": data["source_row"].astype(int).tolist(),
            "actual": data[TARGET_NAME].tolist(), "predicted": predicted.tolist()}


def run(args):
    before = active_hashes()
    data = load_dataset(args.data)
    train_idx, dev_idx = train_test_split(np.arange(len(data)), test_size=.2,
        stratify=data[TARGET_NAME], random_state=args.seed)
    training, development = data.iloc[train_idx], data.iloc[dev_idx]
    training, purged = purge_overlap(training, development)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "protocol_before_run.json").write_text(json.dumps({
        "reviewed_on": "2026-11-09", "specs": SPECS, "seed": args.seed,
        "development_source_rows": development["source_row"].astype(int).tolist(),
        "selection_objective": "0.4 macro-F1 + 0.3 accuracy + 0.3 urgent levels 1/2 recall",
        "target": TARGET_NAME, "required_full_population_accuracy": .95,
        "existing_holdouts_reused": True}, indent=2), encoding="utf-8")
    search = OptimizationSearch(SPECS, seed=args.seed)
    ranking = search.compare(training, args.seed, "training-selection")
    selected = ranking[0]["spec"]
    accuracy_leader = max(ranking, key=lambda row: row["cv_metrics"]["accuracy"])["spec"]
    (args.output_dir / "selection_before_development.json").write_text(json.dumps({
        "selected_spec": selected, "training_cv_accuracy_leader": accuracy_leader,
        "ranking": ranking, "development_used_for_selection": False}, indent=2), encoding="utf-8")
    trials = []
    for row in ranking:
        spec = row["spec"]
        model = fit(spec, training, args.seed)
        metrics, _, _ = evaluate(model, development)
        train_metrics, _, _ = evaluate(model, training)
        details = model.training_details()
        trials.append({"spec": spec, "selected_by_training_cv": spec["id"] == selected["id"],
            "training_metrics": train_metrics, "development_metrics": metrics, "neural_training": details})
        if spec["id"] == selected["id"]:
            art = {"pipeline": model, "schema_version": "ktas-optimization-research-v1", "target_name": TARGET_NAME,
                "classes": CLASS_NAMES, "feature_names": FEATURE_NAMES, "model_family": "NEURAL_NETWORK",
                "model_version": "3.4.0-research", "sklearn_version": sklearn.__version__, "research_only": True,
                "model_configuration": spec, "neural_training": details, "test_metrics": metrics,
                "dataset_sha256": digest(args.data), "existing_holdouts_reused": True}
            checkpoint = args.output_dir / "selected_neural_research.joblib"
            joblib.dump(art, checkpoint)
            reloaded = joblib.load(checkpoint)
            np.testing.assert_allclose(probabilities(model, development), probabilities(reloaded["pipeline"], development))
        print(f"[development] {spec['id']}: accuracy={metrics['accuracy']:.4f}, train={train_metrics['accuracy']:.4f}", flush=True)
    nested = nested_evaluation(data, search)
    sites = []
    for site in sorted(data["site"].unique()):
        source, target = data[data["site"] != site], data[data["site"] == site]
        source, count = purge_overlap(source, target)
        site_ranking = search.compare(source, args.seed, f"site-{site}/source-only")
        spec = site_ranking[0]["spec"]
        model = fit(spec, source, args.seed)
        metrics, _, _ = evaluate(model, target)
        sites.append({"held_out_site": str(site), "source_rows": len(source), "target_rows": len(target),
            "purged_source_rows": count, "selected_spec": spec, "metrics": metrics})
    selected_trial = next(t for t in trials if t["selected_by_training_cv"])
    target = {"required_accuracy": .95, "development_rows": len(development),
        "development_correct_needed": ceil(.95 * len(development)),
        "development_correct_achieved": int(np.trace(selected_trial["development_metrics"]["confusion_matrix"]["matrix"])),
        "nested_correct_needed": ceil(.95 * len(data)),
        "nested_correct_achieved": int(np.trace(nested["metrics"]["confusion_matrix"]["matrix"])),
        "achieved_on_development_and_nested": selected_trial["development_metrics"]["accuracy"] >= .95 and nested["metrics"]["accuracy"] >= .95,
        "independent_95_percent_claim_established": False}
    after = active_hashes()
    if before != after:
        raise RuntimeError("Active model artifacts changed during research")
    report = {"reviewed_on": "2026-11-09", "target": TARGET_NAME, "dataset_rows": len(data),
        "dataset_sha256": digest(args.data), "class_counts": data[TARGET_NAME].value_counts().sort_index().to_dict(),
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__},
        "split": {"training_rows": len(training), "development_rows": len(development), "purged_training_rows": purged},
        "specs_fixed_before_run": SPECS, "training_cv_ranking": ranking, "selected_spec": selected,
        "training_cv_accuracy_leader": accuracy_leader, "development_trials": trials,
        "nested_cv": nested, "site_transfer": sites, "target_assessment": target,
        "active_artifacts_before": before, "active_artifacts_after": after, "active_artifact_replaced": False,
        "research_artifact_sha256": digest(checkpoint), "artifact_roundtrip_predictions_match": True,
        "limitations": ["Original expert KTAS only; source hospital/site/outcomes/other triage targets are excluded from predictors.",
            "All holdouts and source cases have been inspected previously; this entire optimization is exploratory.",
            "Signature grouping cannot establish patient independence because source patient IDs are unavailable.",
            "No case filtering by prediction confidence, label changes, synthetic test cases, or test-based model selection.",
            "Training accuracy is not generalization accuracy; high training fit cannot establish the requested 95%.",
            "Selected model uses the established accuracy/macro-F1/urgent-recall composite; highest dev score is descriptive.",
            "Probability averaging is not probability calibration; workflow clinical rules remain separate.",
            "This versioned research checkpoint cannot replace the serving schema without explicit reviewed integration."]}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {args.report}; target achieved={target['achieved_on_development_and_nested']}", flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/ktas_accuracy_optimization"))
    parser.add_argument("--report", type=Path, default=Path("../docs/NEURAL_OPTIMIZATION_RESULTS.json"))
    parser.add_argument("--seed", type=int, default=42)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
