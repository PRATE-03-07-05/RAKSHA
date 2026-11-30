"""Predeclared larger/cost-weighted neural experiments on native KTAS only."""
import argparse
import hashlib
import json
import platform
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import sklearn
from sklearn.model_selection import train_test_split

from ..data.ktas import load_dataset
from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import FEATURE_NAMES, TARGET_NAME
from .dataset_robustness import PolicySearch, fit, nested_policy_evaluation
from .experiments import artifact, purge_overlap, save_artifact
from .train import evaluate_pipeline

SPECS = [
    {"id": "small_reference", "family": "neural_network_mlp", "layers": [16, 8], "alpha": .01, "lr": .001,
     "balance": .5, "activation": "relu", "text_components": 16},
    {"id": "large_he_resampled", "family": "neural_network_mlp", "layers": [128, 64], "alpha": .1, "lr": .001,
     "balance": .5, "activation": "relu", "initialization": "he_normal", "text_components": 64},
    {"id": "large_he_sqrt_weights", "family": "neural_network_mlp", "layers": [128, 64], "alpha": .1, "lr": .001,
     "balance": 0., "activation": "relu", "initialization": "he_normal", "text_components": 64, "weight_power": .5, "weight_cap": 4.},
    {"id": "deep_he_urgent_weights", "family": "neural_network_mlp", "layers": [256, 128, 64], "alpha": .3, "lr": .0005,
     "balance": 0., "activation": "relu", "initialization": "he_normal", "text_components": 64,
     "weight_power": .5, "weight_cap": 4., "urgent_weight": 1.5},
    {"id": "large_tanh_clinical_weights", "family": "neural_network_mlp", "layers": [128, 64], "alpha": .1, "lr": .0005,
     "balance": 0., "activation": "tanh", "text_components": 64, "weight_power": .5, "weight_cap": 4., "clinical_signals": True},
    {"id": "deep_tanh_clinical_urgent", "family": "neural_network_mlp", "layers": [256, 128, 64], "alpha": .3, "lr": .0005,
     "balance": 0., "activation": "tanh", "text_components": 64, "weight_power": .5,
     "weight_cap": 4., "urgent_weight": 1.5, "clinical_signals": True},
]
for _spec in SPECS:
    _spec.update({"solver": "adam", "max_epochs": 250, "patience": 25})


def run(args):
    data = load_dataset(args.data)
    train_idx, dev_idx = train_test_split(np.arange(len(data)), test_size=.2,
        stratify=data[TARGET_NAME], random_state=args.seed)
    training, development = data.iloc[train_idx], data.iloc[dev_idx]
    training, purged = purge_overlap(training, development)
    search_args = SimpleNamespace(seed=args.seed, cv_folds=3, outer_folds=3, jobs=1)
    search = PolicySearch(search_args, SPECS)
    policy = {"id": "larger_cost_weighted", "features": FEATURE_NAMES, "missing_indicators": True}
    ranking = search.compare(training, policy, args.seed, "training-selection")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    trials, fitted = [], {}
    provenance = {"source": "Moon et al. (2019), original expert KTAS", "rows": len(data),
        "sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(), "external_labels_added": 0}
    for row in ranking:
        spec = row["spec"]
        print(f"[development] fitting {spec['id']}", flush=True)
        pipe = fit(spec, policy, training, args.seed)
        fitted[spec["id"]] = pipe
        art = artifact(pipe, spec, training, development, search_args, ranking, provenance)
        art.update({"model_version": "3.3.0-research", "input_policy": spec["id"], "research_only": True})
        save_artifact(art, args.output_dir / f"{spec['id']}.joblib", f"{spec['id']}_metrics.json")
        trials.append({"spec": spec, "training_cv_score": row["mean"],
            "development_metrics": art["test_metrics"], "neural_training": art["neural_training"]})
        print(f"[development] {spec['id']}: accuracy {art['test_metrics']['accuracy']:.4f}", flush=True)
    nested = nested_policy_evaluation(data, policy, search)
    sites = []
    for site in sorted(data["site"].unique()):
        source, target = data[data["site"] != site], data[data["site"] == site]
        source, count = purge_overlap(source, target)
        site_ranking = search.compare(source, policy, args.seed, f"site-{site}")
        pipe = fit(site_ranking[0]["spec"], policy, source, args.seed)
        sites.append({"held_out_site": str(site), "purged_source_rows": count,
            "selected_spec": site_ranking[0]["spec"],
            "metrics": evaluate_pipeline(pipe, target[FEATURE_NAMES], target[TARGET_NAME].to_numpy())})
    selected = ranking[0]["spec"]
    stability = []
    for seed in [args.seed, args.seed+31, args.seed+59]:
        pipe = fitted[selected["id"]] if seed == args.seed else fit(selected, policy, training, seed)
        stability.append({"model_seed": seed, "metrics": evaluate_pipeline(pipe,
            development[FEATURE_NAMES], development[TARGET_NAME].to_numpy())})
    report = {"reviewed_on": "2026-11-04", "experiment": "Larger neural networks, capped class loss weights and target-free clinical signals",
        "specs_fixed_before_run": SPECS, "seed": args.seed, "dataset": provenance,
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__},
        "split": {"training_rows": len(training), "development_rows": len(development), "purged_training_rows": purged},
        "selection_objective": "0.4 macro-F1 + 0.3 exact accuracy + 0.3 native KTAS 1/2 recall",
        "training_cv_ranking": ranking, "selected_spec": selected, "development_trials": trials,
        "nested_cv": nested, "site_transfer": sites, "selected_seed_sensitivity": stability,
        "active_artifact_replaced": False,
        "limitations": ["All KTAS holdouts have been used in prior experiments; these are exploratory comparisons.",
            "No patient IDs in public source; identical-intake grouping is only a partial safeguard.",
            "Loss weights use inner-training/full-training counts separately, mean one and cap four; no double weighting with resampling.",
            "Clinical signals do not force KTAS labels. Workflow guardrails remain independent of learned predictions.",
            "He-normal is a version-pinned sklearn initializer hook; softmax head keeps Glorot initialization.",
            "Weighted partial_fit requires sklearn >=1.7; this experiment is measured with 1.8.0.",
            "Source cases remain 1,267; greater network size does not add clinical information or new patients."]}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/ktas_larger_networks/research_models"))
    parser.add_argument("--report", type=Path, default=Path("../docs/LARGER_NETWORK_RESULTS.json"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
