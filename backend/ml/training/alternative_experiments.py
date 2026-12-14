"""Fixed alternative-learning comparison with grouped nested KTAS evaluation."""
import argparse
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
import platform
import warnings

import joblib
import numpy as np
import sklearn
from sklearn.model_selection import train_test_split
from threadpoolctl import threadpool_limits

from ..data.ktas import load_dataset
from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from .accuracy_optimization import active_hashes, digest
from .alternative_models import SPECS, POLICIES, FittedAlternativeFusion, make_model
from .boosted_intake import aligned_probabilities, fuse
from .boosting_experiments import BoostingTrainer, metrics, nested_evaluation
from .experiments import purge_overlap, row_groups


def fit_predict_alternative(spec, training, held, seed, retain_model):
    model = make_model(spec, seed)
    with warnings.catch_warnings(record=True) as caught, threadpool_limits(limits=1):
        warnings.simplefilter("always")
        model.fit(training[FEATURE_NAMES], training[TARGET_NAME].to_numpy())
        probabilities = aligned_probabilities(model, held)
    return {"id": spec["id"], "probabilities": probabilities,
        "warnings": list(dict.fromkeys(f"{w.category.__name__}: {w.message}" for w in caught)),
        "training": model.training_details() if retain_model else None, "model": model if retain_model else None}


class AlternativeTrainer(BoostingTrainer):
    def __init__(self, seed=42, jobs=3):
        super().__init__(seed, jobs, SPECS, POLICIES)

    def fits(self, training, held, retain_model):
        with joblib.parallel_config(backend="loky", n_jobs=self.jobs, inner_max_num_threads=1):
            return joblib.Parallel()(joblib.delayed(fit_predict_alternative)(s, training, held, self.seed, retain_model) for s in self.specs)


def run(args):
    root = Path(__file__).resolve().parents[3]
    output = args.output_dir.resolve()
    if not output.is_relative_to(root / "output/datasets") or output == root / "output/datasets":
        raise ValueError("Research output must be a subdirectory of repository output/datasets")
    if not 1 <= args.jobs <= 3:
        raise ValueError("Use one to three workers")
    output.mkdir(parents=True, exist_ok=True)
    if (output / "protocol_before_training.json").exists():
        raise ValueError("Use a fresh output directory; previous protocols/results must be retained")
    before = active_hashes()
    data = load_dataset(args.data)
    tr, dv = train_test_split(np.arange(len(data)), test_size=.2, stratify=data[TARGET_NAME], random_state=args.seed)
    training, development = data.iloc[tr], data.iloc[dv]
    training, removed = purge_overlap(training, development)
    protocol = {"created_utc": datetime.now(timezone.utc).isoformat(), "seed": args.seed, "workers": args.jobs,
        "data_sha256": digest(args.data), "base_specs": SPECS, "policies": POLICIES, "target": TARGET_NAME,
        "selection": "Training-only grouped OOF accuracy; macro-F1 and urgent recall break ties",
        "nested": "Three outer grouped folds, each with three inner grouped selection folds",
        "training_rows": len(training), "development_rows": len(development), "purged": removed,
        "existing_holdouts_reused": True, "requested_full_population_accuracy": .95,
        "active_artifacts_before": before,
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__, "numpy": np.__version__}}
    (output / "protocol_before_training.json").write_text(json.dumps(protocol, indent=2), encoding="utf-8")
    trainer = AlternativeTrainer(args.seed, args.jobs)
    ranking, selection_audit = trainer.compare(training, args.seed, "training-selection")
    selected = ranking[0]["policy"]
    (output / "selection_before_development.json").write_text(json.dumps({"selected_policy": selected,
        "ranking": ranking, "audit": selection_audit, "development_used_for_selection": False}, indent=2), encoding="utf-8")
    rows, probabilities, models, audit = trainer.evaluate(training, development, "development-refit")
    for row in rows:
        print(f"[development] {row['policy']['id']}: accuracy={row['metrics']['accuracy_exact']:.4f}, urgent={row['metrics']['urgent_recall_levels_1_2']:.4f}", flush=True)
    predictor = FittedAlternativeFusion({name: models[name] for name in selected["members"]}, selected)
    expected = fuse(selected, probabilities)
    artifact = {"pipeline": predictor, "schema_version": "ktas-alternatives-research-v1", "target_name": TARGET_NAME,
        "feature_names": FEATURE_NAMES, "classes": CLASS_NAMES, "research_only": True, "model_version": "3.7.0-research",
        "sklearn_version": sklearn.__version__, "selected_policy": selected, "data_sha256": protocol["data_sha256"],
        "training": audit, "protocol": protocol}
    artifact_path = output / "selected_alternative_research.joblib"
    joblib.dump(artifact, artifact_path)
    all_models_path = output / "all_fitted_bases.joblib"
    joblib.dump({"models": models, "protocol": protocol, "research_only": True}, all_models_path)
    reloaded = joblib.load(artifact_path)["pipeline"].predict_proba(development[FEATURE_NAMES])
    if not np.array_equal(expected, reloaded):
        raise AssertionError("Alternative checkpoint changed predictions after reload")
    np.savez_compressed(output / "development_predictions.npz", actual=development[TARGET_NAME].to_numpy(dtype=str),
        probabilities=expected, source_rows=development["source_row"].to_numpy(), class_order=np.asarray(CLASS_NAMES))
    # Store every fixed policy's scores locally to permit independent recomputation.
    np.savez_compressed(output / "all_development_probabilities.npz",
        **{p["id"]: fuse(p, probabilities) for p in POLICIES})
    preliminary = {"protocol": protocol, "selected_policy": selected, "training_ranking": ranking,
        "development_results": rows, "fit_audit": audit,
        "selected_training_metrics": metrics(training[TARGET_NAME].to_numpy(), predictor.predict_proba(training[FEATURE_NAMES])),
        "artifact_sha256": digest(artifact_path), "all_fitted_bases_sha256": digest(all_models_path),
        "selected_checkpoint_probabilities_bitwise_equal": True}
    (output / "development_results.json").write_text(json.dumps(preliminary, indent=2), encoding="utf-8")
    del models, predictor, artifact
    nested = nested_evaluation(data, trainer, output)
    sites = []
    for site in sorted(data.site.unique()):
        source, held = data[data.site.ne(site)], data[data.site.eq(site)]
        source, removed = purge_overlap(source, held)
        ranking, selection_audit = trainer.compare(source, args.seed + int(site), f"site-{site}/selection")
        policy = ranking[0]["policy"]
        _, proba, _, audit = trainer.evaluate(source, held, f"site-{site}/refit")
        overlap = len(set(row_groups(source)) & set(row_groups(held)))
        if overlap:
            raise ValueError("Hospital evaluation groups overlap")
        scores = metrics(held[TARGET_NAME].to_numpy(), fuse(policy, proba))
        sites.append({"held_site": int(site), "selected_policy": policy, "training_rows": len(source), "held_rows": len(held),
            "metrics": scores, "group_overlap": overlap, "purged": removed, "selection_ranking": ranking,
            "selection_audit": selection_audit, "refit_audit": audit})
        print(f"[site-{site}] {policy['id']}: accuracy={scores['accuracy_exact']:.4f}", flush=True)
    after = active_hashes()
    if before != after:
        raise AssertionError("Serving artifact changed during research")
    selected_scores = next(row["metrics"] for row in rows if row["policy"] == selected)
    result = {**preliminary, "nested_evaluation": nested, "hospital_evaluation": sites,
        "active_artifacts_after": after, "serving_artifacts_unchanged": True,
        "95_percent_target": {"development_required_correct": ceil(.95*len(development)),
            "nested_required_correct": ceil(.95*len(data)), "selected_development_reached": selected_scores["accuracy_exact"] >= .95,
            "nested_reached": nested["metrics"]["accuracy_exact"] >= .95},
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "limitations": ["Repeated exploratory use of the same 1267 rows", "No released stable patient IDs",
            "Signature grouping is a partial safeguard only", "Missing/context fields and hospital/population shifts remain"]}
    (output / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parents[3] / "output/datasets/ktas_alternatives")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--jobs", type=int, default=3)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
