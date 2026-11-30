"""Bounded KTAS boosting/fusion experiment; grouped nested selection, no serving.

All existing KTAS holdouts have been inspected before. This is exploratory reuse,
including the nested folds, and cannot certify independent 95% performance.
"""
import argparse
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
import platform
import subprocess
import sys
import warnings

import joblib
import numpy as np
import sklearn
from sklearn.model_selection import train_test_split
from threadpoolctl import threadpool_limits

from ..data.ktas import load_dataset
from ..evaluation.metrics import build_metrics
from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from .accuracy_optimization import active_hashes, digest
from .experiments import grouped_splits, purge_overlap, row_groups
from .boosted_intake import SPECS, POLICIES, FittedBoostedFusion, aligned_probabilities, fuse, make_model


def metrics(actual, probabilities):
    predicted = np.asarray(CLASS_NAMES)[probabilities.argmax(axis=1)]
    # XGBoost returns float32 scores. Normalize roundoff in float64 for sklearn
    # probability diagnostics, preserving the same predicted classes.
    diagnostic_probabilities = np.asarray(probabilities, dtype=float)
    diagnostic_probabilities = diagnostic_probabilities / diagnostic_probabilities.sum(axis=1, keepdims=True)
    scores = build_metrics(actual, predicted, CLASS_NAMES, diagnostic_probabilities)
    scores["correct"] = int((np.asarray(actual) == predicted).sum())
    scores["rows"] = len(actual)
    scores["accuracy_exact"] = scores["correct"] / len(actual)
    return scores


def ranked(probabilities, actual, policies=POLICIES):
    rows = [{"policy": policy, "metrics": metrics(actual, fuse(policy, probabilities))} for policy in policies]
    return sorted(rows, key=lambda r: (-r["metrics"]["accuracy_exact"], -r["metrics"]["macro_f1"],
        -r["metrics"]["urgent_recall_levels_1_2"], r["policy"]["id"]))


def fit(spec, training, seed):
    model = make_model(spec, seed)
    with warnings.catch_warnings(record=True) as caught, threadpool_limits(limits=1):
        warnings.simplefilter("always")
        model.fit(training[FEATURE_NAMES], training[TARGET_NAME].to_numpy())
    messages = list(dict.fromkeys(f"{w.category.__name__}: {w.message}" for w in caught))
    return model, messages


def fit_predict(spec, training, held, seed, retain_model):
    model, messages = fit(spec, training, seed)
    return {"id": spec["id"], "probabilities": aligned_probabilities(model, held),
            "warnings": messages, "training": model.training_details() if retain_model else None,
            "model": model if retain_model else None}


class BoostingTrainer:
    def __init__(self, seed=42, jobs=3, specs=SPECS, policies=POLICIES):
        self.seed, self.jobs, self.specs, self.policies = seed, jobs, specs, policies

    def fits(self, training, held, retain_model):
        with joblib.parallel_config(backend="loky", n_jobs=self.jobs, inner_max_num_threads=1):
            return joblib.Parallel()(joblib.delayed(fit_predict)(s, training, held, self.seed, retain_model) for s in self.specs)

    def compare(self, data, split_seed, label):
        oof = {spec["id"]: np.zeros((len(data), 5)) for spec in self.specs}
        fold_audit = []
        for number, (tr, va) in enumerate(grouped_splits(data, 3, split_seed), 1):
            train, validation = data.iloc[tr], data.iloc[va]
            overlap = len(set(row_groups(train)) & set(row_groups(validation)))
            if overlap:
                raise ValueError("Input/patient groups overlap in boosting selection")
            print(f"[{label} {number}/3] fitting {len(self.specs)} models with {self.jobs} workers", flush=True)
            fitted = self.fits(train, validation, False)
            details = []
            for row in fitted:
                oof[row["id"]][va] = row["probabilities"]
                details.append({"id": row["id"], "fit_warnings": row["warnings"]})
            fold_audit.append({"fold": number, "training_rows": len(train), "validation_rows": len(validation),
                               "group_overlap": overlap, "models": details})
        ranking = ranked(oof, data[TARGET_NAME].to_numpy(), self.policies)
        for row in ranking:
            print(f"[{label}] {row['policy']['id']}: accuracy={row['metrics']['accuracy_exact']:.4f}", flush=True)
        return ranking, fold_audit

    def evaluate(self, training, held, label):
        probabilities, models, audit = {}, {}, []
        print(f"[{label}] fitting {len(self.specs)} models with {self.jobs} workers", flush=True)
        for row in self.fits(training, held, True):
            models[row["id"]] = row["model"]
            probabilities[row["id"]] = row["probabilities"]
            audit.append({"id": row["id"], "fit_warnings": row["warnings"], "training": row["training"]})
        return ranked(probabilities, held[TARGET_NAME].to_numpy(), self.policies), probabilities, models, audit


def nested_evaluation(data, trainer, output):
    selected_probabilities = np.zeros((len(data), 5))
    fixed = {policy["id"]: np.zeros((len(data), 5)) for policy in trainer.policies}
    folds = []
    for number, (tr, va) in enumerate(grouped_splits(data, 3, trainer.seed + 100), 1):
        train, held = data.iloc[tr], data.iloc[va]
        ranking, selection_audit = trainer.compare(train, trainer.seed + number, f"outer-{number}/selection")
        selected = ranking[0]["policy"]
        _, probabilities, _, fit_audit = trainer.evaluate(train, held, f"outer-{number}/refit")
        selected_probabilities[va] = fuse(selected, probabilities)
        for policy in trainer.policies:
            fixed[policy["id"]][va] = fuse(policy, probabilities)
        overlap = len(set(row_groups(train)) & set(row_groups(held)))
        if overlap:
            raise ValueError("Outer groups overlap")
        scores = metrics(held[TARGET_NAME].to_numpy(), selected_probabilities[va])
        folds.append({"fold": number, "selected_policy": selected, "metrics": scores, "group_overlap": overlap,
            "training_rows": len(train), "held_rows": len(held), "selection_audit": selection_audit,
            "selection_ranking": ranking, "refit_audit": fit_audit})
        (output / f"outer_{number}.json").write_text(json.dumps(folds[-1], indent=2), encoding="utf-8")
        print(f"[outer-{number}] selected {selected['id']}: accuracy={scores['accuracy_exact']:.4f}", flush=True)
    actual = data[TARGET_NAME].to_numpy(dtype=str)
    np.savez_compressed(output / "nested_predictions.npz", actual=actual, probabilities=selected_probabilities,
                        source_rows=data["source_row"].to_numpy(), class_order=np.asarray(CLASS_NAMES))
    return {"metrics": metrics(actual, selected_probabilities), "folds": folds,
            "fixed_policy_metrics": [{"policy": p, "metrics": metrics(actual, fixed[p["id"]])} for p in trainer.policies]}


def run(args):
    if args.package_dir:
        sys.path.insert(0, str(args.package_dir.resolve()))
    import xgboost
    catboost_version = None
    if not args.xgboost_only:
        import catboost
        catboost_version = catboost.__version__
    specs, policies = SPECS, POLICIES
    if args.xgboost_only:
        specs = [s for s in SPECS if s["family"] != "catboost"]
        eligible = {s["id"] for s in specs}
        policies = [p for p in POLICIES if set(p["members"]) <= eligible] + [
            {"id": "three_xgboost_mean", "members": ["xgb_shallow_d2", "xgb_regularized_d4", "xgb_weighted_d3"]},
            {"id": "three_xgboost_neural_mean", "members": ["xgb_shallow_d2", "xgb_regularized_d4", "xgb_weighted_d3", "neural_control"]},
            {"id": "regularized_xgb_neural_mean", "members": ["xgb_regularized_d4", "neural_control"]}]
    out = args.output_dir.resolve()
    root = Path(__file__).resolve().parents[3]
    if not out.is_relative_to(root / "output" / "datasets") or out == root / "output" / "datasets":
        raise ValueError("Research output must be inside repository output/datasets")
    out.mkdir(parents=True, exist_ok=True)
    if (out / "protocol_before_training.json").exists() and not args.resume_selection:
        raise ValueError("Use a fresh research output directory to preserve previous results")
    if not 1 <= args.jobs <= 3:
        raise ValueError("Use one to three isolated research workers")
    before = active_hashes()
    data = load_dataset(args.data)
    tr, dev = train_test_split(np.arange(len(data)), test_size=.2, stratify=data[TARGET_NAME], random_state=args.seed)
    training, development = data.iloc[tr], data.iloc[dev]
    training, purged = purge_overlap(training, development)
    protocol = {"created_utc": datetime.now(timezone.utc).isoformat(), "target": TARGET_NAME,
        "data_sha256": digest(args.data), "seed": args.seed, "workers": args.jobs, "base_specs": specs, "policies": policies,
        "catboost_excluded_for_native_checkpoint_failure": args.xgboost_only,
        "selection": "Highest training-fold exact accuracy; macro-F1 then urgent recall break ties",
        "nested_selection": "Three outer grouped folds; three training-only inner grouped folds",
        "training_rows": len(training), "development_rows": len(development), "training_rows_purged": purged,
        "requested_accuracy": .95, "existing_holdouts_reused": True,
        "metadata_and_targets_excluded_from_inputs": True, "active_artifacts_before": before,
        "runtime": {"python": platform.python_version(), "sklearn": sklearn.__version__,
                    "catboost": catboost_version, "xgboost": xgboost.__version__, "numpy": np.__version__}}
    trainer = BoostingTrainer(args.seed, args.jobs, specs, policies)
    if args.resume_selection:
        prior = json.loads((out / "protocol_before_training.json").read_text(encoding="utf-8"))
        for key in ["data_sha256", "seed", "base_specs", "policies", "active_artifacts_before"]:
            if prior[key] != protocol[key]:
                raise ValueError("Resume cannot change data, model configurations, seed or serving artifacts")
        if (out / "results.json").exists():
            raise ValueError("Completed experiments cannot be resumed/overwritten")
        protocol = prior
        selection = json.loads((out / "selection_before_development.json").read_text(encoding="utf-8"))
        ranking, selection_audit, selected = selection["ranking"], selection["audit"], selection["selected_policy"]
        (out / "resume_note.json").write_text(json.dumps({"resumed_utc": datetime.now(timezone.utc).isoformat(),
            "selection_preserved": True, "changes": ["Explicit single-thread CatBoost inference", "Fresh-process checkpoint verification",
            "Float64 normalization of probability diagnostic roundoff; no label/prediction changes"]}, indent=2), encoding="utf-8")
    else:
        (out / "protocol_before_training.json").write_text(json.dumps(protocol, indent=2), encoding="utf-8")
        ranking, selection_audit = trainer.compare(training, args.seed, "training-selection")
        selected = ranking[0]["policy"]
        (out / "selection_before_development.json").write_text(json.dumps({"selected_policy": selected,
            "ranking": ranking, "audit": selection_audit, "development_used_for_selection": False}, indent=2), encoding="utf-8")
    dev_rows, dev_probabilities, models, fit_audit = trainer.evaluate(training, development, "development-refit")
    (out / "development_score_snapshot.json").write_text(json.dumps({"results": dev_rows, "fit_audit": fit_audit}, indent=2), encoding="utf-8")
    for row in dev_rows:
        print(f"[development] {row['policy']['id']}: accuracy={row['metrics']['accuracy_exact']:.4f}", flush=True)
    predictor = FittedBoostedFusion({name: models[name] for name in selected["members"]}, selected)
    artifact = {"pipeline": predictor, "schema_version": "ktas-boosting-research-v1", "target_name": TARGET_NAME,
        "feature_names": FEATURE_NAMES, "classes": CLASS_NAMES, "research_only": True,
        "model_version": "3.6.0-research", "selected_policy": selected, "runtime": protocol["runtime"],
        "sklearn_version": sklearn.__version__, "data_sha256": protocol["data_sha256"], "training": fit_audit}
    artifact_path = out / "selected_boosting_research.joblib"
    joblib.dump(artifact, artifact_path)
    expected = fuse(selected, dev_probabilities)
    np.savez_compressed(out / "development_predictions.npz", actual=development[TARGET_NAME].to_numpy(dtype=str),
        probabilities=expected, source_rows=development["source_row"].to_numpy(), class_order=np.asarray(CLASS_NAMES))
    command = [sys.executable, "-B", "-m", "ml.evaluation.verify_boosting", "--artifact", str(artifact_path),
               "--expected", str(out / "development_predictions.npz"), "--data", str(args.data),
               "--output", str(out / "checkpoint_verification.json")]
    if args.package_dir:
        command += ["--package-dir", str(args.package_dir.resolve())]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=90)
    if completed.returncode:
        raise RuntimeError(f"Checkpoint verification failed: {completed.stdout} {completed.stderr}")
    print("[artifact] fresh-process reload reproduced all development probabilities", flush=True)
    train_probabilities = predictor.predict_proba(training[FEATURE_NAMES])
    preliminary = {"protocol": protocol, "selected_policy": selected, "training_ranking": ranking,
        "development_results": dev_rows, "selected_training_metrics": metrics(training[TARGET_NAME].to_numpy(), train_probabilities),
        "artifact_sha256": digest(artifact_path), "artifact_probabilities_bitwise_reproduced": True}
    (out / "development_results.json").write_text(json.dumps(preliminary, indent=2), encoding="utf-8")
    # Release full-data fits before the nested and hospital experiments.
    del models, predictor, artifact
    nested = nested_evaluation(data, trainer, out)
    sites = []
    for site in sorted(data["site"].unique()):
        source, held = data[data.site.ne(site)], data[data.site.eq(site)]
        source, removed = purge_overlap(source, held)
        site_ranking, site_selection_audit = trainer.compare(source, args.seed + int(site), f"site-{site}/selection")
        policy = site_ranking[0]["policy"]
        _, probabilities, _, site_fit_audit = trainer.evaluate(source, held, f"site-{site}/refit")
        scores = metrics(held[TARGET_NAME].to_numpy(), fuse(policy, probabilities))
        sites.append({"held_site": int(site), "training_rows": len(source), "held_rows": len(held), "purged": removed,
            "selected_policy": policy, "metrics": scores, "selection_ranking": site_ranking,
            "selection_audit": site_selection_audit, "fit_audit": site_fit_audit,
            "group_overlap": len(set(row_groups(source)) & set(row_groups(held)))})
        print(f"[site-{site}] {policy['id']}: accuracy={scores['accuracy_exact']:.4f}", flush=True)
    after = active_hashes()
    if after != before:
        raise AssertionError("Serving artifact changed during research")
    report = {**preliminary, "nested_evaluation": nested, "hospital_evaluation": sites,
        "active_artifacts_after": after, "serving_artifacts_unchanged": True,
        "95_percent_target": {"development_required_correct": ceil(.95*len(development)),
            "nested_required_correct": ceil(.95*len(data)),
            "development_reached_by_selected": next(r for r in dev_rows if r["policy"] == selected)["metrics"]["accuracy_exact"] >= .95,
            "nested_selection_reached": nested["metrics"]["accuracy_exact"] >= .95},
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "limitations": ["Exploratory repeated use of the same 1267 expert-labelled rows", "No released stable patient IDs",
            "Hospital-dependent missingness", "English chief complaints", "Source does not establish intended Indian deployment population performance"]}
    (out / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parents[3] / "output/datasets/ktas_boosting")
    parser.add_argument("--package-dir", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--resume-selection", action="store_true")
    parser.set_defaults(xgboost_only=True)
    parser.add_argument("--xgboost-only", action="store_true", help="Default: exclude CatBoost after its Windows native checkpoint failure")
    parser.add_argument("--include-catboost", dest="xgboost_only", action="store_false", help="Experimental: original CatBoost comparison has an unresolved Windows checkpoint crash")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
