"""Native KTAS heterogeneous fusion with fully nested, group-disjoint selection."""
import argparse
import json
from math import ceil
from pathlib import Path
import platform

import joblib
import numpy as np
import sklearn
from sklearn.model_selection import train_test_split

from ..data.ktas import load_dataset
from ..evaluation.metrics import build_metrics
from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from .accuracy_optimization import active_hashes, digest
from .experiments import grouped_splits, purge_overlap, row_groups
from .hybrid_fusion import BASE_SPECS, POLICIES, FittedHybridPredictor, HybridTrainer


def serializable_trials(rows):
    return [{key: value for key, value in row.items() if key != "probabilities"} for row in rows]


def nested_evaluation(data, trainer):
    selected_proba = np.zeros((len(data), 5))
    fixed_proba = {s["id"]: np.zeros((len(data), 5)) for s in POLICIES}
    folds = []
    for number, (train_idx, val_idx) in enumerate(grouped_splits(data, 3, trainer.seed + 100), 1):
        source, held = data.iloc[train_idx], data.iloc[val_idx]
        ranking, selection_audit = trainer.compare(source, trainer.seed + number, f"outer-{number}/selection")
        policy = ranking[0]["spec"]
        # Every learned blend/stacker is refit on source-only OOF scores.
        rows, _, audit, _ = trainer.evaluate_policies(source, held, trainer.seed + 2000 + number)
        for row in rows:
            fixed_proba[row["spec"]["id"]][val_idx] = row["probabilities"]
            if row["spec"]["id"] == policy["id"]:
                selected_proba[val_idx] = row["probabilities"]
                chosen_metrics = row["metrics"]
        overlap = len(set(row_groups(source)) & set(row_groups(held)))
        if overlap:
            raise ValueError("Nested outer groups overlap")
        folds.append({"fold": number, "train_rows": len(source), "validation_rows": len(held),
            "selected_policy": policy, "group_overlap": overlap, "metrics": chosen_metrics,
            "selection_folds": selection_audit, "fitted_fusion": audit["fusion"],
            "meta_training_folds": audit["expert_oof_folds"]})
        print(f"[outer-{number}] {policy['id']}: accuracy {chosen_metrics['accuracy']:.4f}", flush=True)
    actual = data[TARGET_NAME].to_numpy()
    predicted = np.asarray(CLASS_NAMES)[selected_proba.argmax(axis=1)]
    fixed = []
    for policy in POLICIES:
        proba = fixed_proba[policy["id"]]
        pred = np.asarray(CLASS_NAMES)[proba.argmax(axis=1)]
        fixed.append({"policy": policy, "metrics": build_metrics(actual, pred, CLASS_NAMES, proba)})
    return {"metrics": build_metrics(actual, predicted, CLASS_NAMES, selected_proba), "folds": folds,
        "fixed_policy_metrics": fixed, "source_rows": data["source_row"].astype(int).tolist(),
        "actual": actual.tolist(), "predicted": predicted.tolist()}


def run(args):
    before = active_hashes()
    data = load_dataset(args.data)
    train_idx, dev_idx = train_test_split(np.arange(len(data)), test_size=.2,
        stratify=data[TARGET_NAME], random_state=args.seed)
    training, development = data.iloc[train_idx], data.iloc[dev_idx]
    training, purged = purge_overlap(training, development)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    protocol = {"reviewed_on": "2026-11-09", "seed": args.seed, "base_specs_fixed_before_run": BASE_SPECS,
        "policies_fixed_before_run": POLICIES, "training_rows": len(training), "development_rows": len(development),
        "selection": "0.4 macro-F1 + 0.3 exact accuracy + 0.3 native KTAS 1/2 recall",
        "folds": {"outer_selection_audit": 3, "policy_selection": 3, "meta_expert_crossfit": 3},
        "target_accuracy": .95, "existing_holdouts_reused": True, "active_artifacts_before": before}
    (args.output_dir / "protocol_before_training.json").write_text(json.dumps(protocol, indent=2), encoding="utf-8")
    trainer = HybridTrainer(args.seed)
    ranking, selection_audit = trainer.compare(training, args.seed, "training-selection")
    selected = ranking[0]["spec"]
    accuracy_leader = max(ranking, key=lambda row: row["metrics"]["accuracy"])["spec"]
    (args.output_dir / "selection_before_development.json").write_text(json.dumps({
        "selected_policy": selected, "accuracy_leader": accuracy_leader, "ranking": ranking,
        "selection_audit": selection_audit, "development_used_for_selection": False}, indent=2), encoding="utf-8")
    dev_rows, state, dev_audit, models = trainer.evaluate_policies(training, development, args.seed + 3000, retain_models=True)
    chosen = next(row for row in dev_rows if row["spec"]["id"] == selected["id"])
    for row in dev_rows:
        print(f"[development] {row['spec']['id']}: accuracy {row['metrics']['accuracy']:.4f}", flush=True)
    artifact = {"pipeline": FittedHybridPredictor(models, state, selected),
        "schema_version": "ktas-hybrid-research-v1", "target_name": TARGET_NAME,
        "classes": CLASS_NAMES, "feature_names": FEATURE_NAMES, "model_version": "3.5.0-research",
        "model_family": "HYBRID_ENSEMBLE", "research_only": True, "sklearn_version": sklearn.__version__,
        "selected_policy": selected, "base_specs": BASE_SPECS, "fitted_training": dev_audit,
        "dataset_sha256": digest(args.data), "development_metrics": chosen["metrics"], "existing_holdouts_reused": True}
    checkpoint = args.output_dir / "selected_hybrid_research.joblib"
    joblib.dump(artifact, checkpoint)
    restored = joblib.load(checkpoint)["pipeline"]
    np.testing.assert_allclose(restored.predict_proba(development[FEATURE_NAMES]), chosen["probabilities"])
    (args.output_dir / "development_results.json").write_text(json.dumps({
        "selected_policy": selected, "trials": serializable_trials(dev_rows), "fitted_training": dev_audit}, indent=2), encoding="utf-8")
    nested = nested_evaluation(data, trainer)
    sites = []
    for site in sorted(data["site"].unique()):
        source, held = data[data["site"] != site], data[data["site"] == site]
        source, count = purge_overlap(source, held)
        ranking_site, audit_site = trainer.compare(source, args.seed, f"site-{site}/selection")
        policy = ranking_site[0]["spec"]
        rows, _, fitted, _ = trainer.evaluate_policies(source, held, args.seed + 4000)
        selected_row = next(row for row in rows if row["spec"]["id"] == policy["id"])
        sites.append({"held_out_site": str(site), "source_rows": len(source), "target_rows": len(held),
            "purged_source_rows": count, "selected_policy": policy, "metrics": selected_row["metrics"],
            "all_fixed_policy_metrics": [{"policy": row["spec"], "metrics": row["metrics"]} for row in rows],
            "selection_folds": audit_site, "fitted_fusion": fitted["fusion"], "meta_training_folds": fitted["expert_oof_folds"]})
        print(f"[site-{site}] {policy['id']}: accuracy {selected_row['metrics']['accuracy']:.4f}", flush=True)
    after = active_hashes()
    if before != after:
        raise RuntimeError("Active model artifacts changed during the hybrid experiment")
    target = {"required_accuracy": .95, "development_correct_needed": ceil(.95 * len(development)),
        "development_correct_achieved": int(np.trace(chosen["metrics"]["confusion_matrix"]["matrix"])),
        "nested_correct_needed": ceil(.95 * len(data)),
        "nested_correct_achieved": int(np.trace(nested["metrics"]["confusion_matrix"]["matrix"])),
        "numerical_target_met_on_development_and_nested": chosen["metrics"]["accuracy"] >= .95 and nested["metrics"]["accuracy"] >= .95,
        "independent_95_percent_claim_established": False}
    report = {"reviewed_on": "2026-11-09", "experiment": "Complementary experts, ordinal neural heads, voting, OOF blend and nested stacking",
        "target": TARGET_NAME, "dataset_rows": len(data), "dataset_sha256": digest(args.data),
        "class_counts": data[TARGET_NAME].value_counts().sort_index().to_dict(), "protocol": protocol,
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__},
        "split": {"training_rows": len(training), "development_rows": len(development), "purged_training_rows": purged},
        "training_cv_ranking": ranking, "selected_policy": selected, "training_cv_accuracy_leader": accuracy_leader,
        "development_trials": serializable_trials(dev_rows), "selected_development_metrics": chosen["metrics"],
        "development_training_audit": dev_audit, "training_selection_audit": selection_audit,
        "nested_cv": nested, "site_transfer": sites, "target_assessment": target,
        "research_artifact_sha256": digest(checkpoint), "artifact_roundtrip_predictions_match": True,
        "active_artifacts_before": before, "active_artifacts_after": after, "active_artifact_replaced": False,
        "limitations": ["All source cases/holdouts have been inspected previously; this remains exploratory research.",
            "No new patients, clinician labels, label-scale mappings, confidence-filtered evaluations or synthetic test cases.",
            "Signatures group identical inputs but cannot establish patient independence without source patient IDs.",
            "Learned blend weights and stackers use grouped training-only OOF predictions, recreated inside every selection/outer/site context.",
            "Normalized SVM margins are uncalibrated score surrogates; neither voting nor stacking establishes probability calibration.",
            "Arithmetic features and monotone ordinal projection do not implement a validated clinical risk score or override workflow rules.",
            "Hospital-specific missingness and poor transfer remain essential limits alongside pooled accuracy.",
            "Saved checkpoint has a separate research schema and does not replace either active artifact."]}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {args.report}; 95% target={target['numerical_target_met_on_development_and_nested']}", flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/ktas_hybrid_combinations"))
    parser.add_argument("--report", type=Path, default=Path("../docs/HYBRID_COMBINATION_RESULTS.json"))
    parser.add_argument("--seed", type=int, default=42)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
