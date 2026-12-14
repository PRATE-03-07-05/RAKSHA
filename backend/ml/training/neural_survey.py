"""Fixed activation/optimizer comparison and Yale-to-KTAS frozen transfer.

Native ESI labels select source networks; native KTAS labels train KTAS heads.
All candidates and evaluation policies are fixed before inspecting this run.
Research outputs are separate and never replace the serving model automatically.
"""
import argparse
import copy
import hashlib
import json
import platform
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import log_loss
from sklearn.model_selection import GroupShuffleSplit, train_test_split
from sklearn.neural_network import MLPClassifier
from threadpoolctl import threadpool_limits

from ..data.ktas import load_dataset
from ..data.prepare_yale_ed import ENCODER_FEATURES, SOURCE_URL, PAPER_URL
from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from ..preprocessing.pipeline import build_numeric_preprocessor
from .dataset_robustness import PolicySearch, fit, nested_policy_evaluation
from .experiments import artifact, purge_overlap, save_artifact
from .external_transfer import freeze_hidden, random_control, source_groups, source_metrics
from .train import evaluate_pipeline

NEURAL_SPECS = [
    {"id": f"{activation}_{solver}", "family": "neural_network_mlp", "layers": [16, 8],
     "alpha": .01, "lr": .001 if solver == "adam" else .01, "balance": .5,
     "activation": activation, "solver": solver, "momentum": .9, "nesterovs_momentum": True}
    for activation in ["relu", "tanh", "logistic"] for solver in ["adam", "sgd"]
]


def group_limited_training(indices, groups, limit, seed):
    """Input-only group sampling; retain whole groups, never pick by labels."""
    if len(indices) <= limit:
        return np.asarray(indices)
    unique, inverse, counts = np.unique(groups[indices], return_inverse=True, return_counts=True)
    order = np.random.default_rng(seed).permutation(len(unique))
    chosen, total = [], 0
    for group in order:
        if total + counts[group] <= limit:
            chosen.append(group)
            total += counts[group]
    if not chosen:
        raise ValueError("Training cap is too small for any source intake group")
    return np.asarray(indices)[np.isin(inverse, chosen)]


def train_yale_source(data, args):
    if TARGET_NAME in data or "iran_triage_grade" in data:
        raise ValueError("Yale source training requires native ESI labels only")
    y = pd.to_numeric(data["esi_acuity"], errors="raise").astype(int).astype(str).to_numpy()
    if set(y) != set(CLASS_NAMES):
        raise ValueError("The source dataset must contain all five native ESI labels")
    groups = source_groups(data, ENCODER_FEATURES)
    trainval_idx, test_idx = next(GroupShuffleSplit(n_splits=1, test_size=.2, random_state=args.seed).split(data, groups=groups))
    train_pos, val_pos = next(GroupShuffleSplit(n_splits=1, test_size=.2, random_state=args.seed+1).split(
        data.iloc[trainval_idx], groups=groups[trainval_idx]))
    train_pool, val_idx = trainval_idx[train_pos], trainval_idx[val_pos]
    train_idx = group_limited_training(train_pool, groups, args.source_training_cap, args.seed+2)
    if set(y[train_idx]) != set(CLASS_NAMES):
        raise ValueError("The input-only source training sample lacks a class; increase the predeclared cap")
    group_sets = [set(groups[idx]) for idx in [train_idx, val_idx, test_idx]]
    assert not group_sets[0] & group_sets[1] and not group_sets[0] & group_sets[2] and not group_sets[1] & group_sets[2]
    pre = build_numeric_preprocessor(add_indicator=False)
    X = pre.fit_transform(data.iloc[train_idx][ENCODER_FEATURES])
    val_X = pre.transform(data.iloc[val_idx][ENCODER_FEATURES])
    rankings, networks = [], {}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for spec in NEURAL_SPECS:
        model = MLPClassifier(hidden_layer_sizes=(16, 8), activation=spec["activation"], solver=spec["solver"],
            alpha=spec["alpha"], learning_rate_init=spec["lr"], batch_size=min(512, len(X)),
            max_iter=1, early_stopping=False, shuffle=True, random_state=args.seed,
            momentum=spec["momentum"], nesterovs_momentum=spec["nesterovs_momentum"])
        history, best, best_loss, best_epoch, stale = [], None, float("inf"), 0, 0
        with threadpool_limits(limits=1):
            for epoch in range(1, args.source_epochs+1):
                model.partial_fit(X, y[train_idx], classes=CLASS_NAMES)
                validation_loss = float(log_loss(y[val_idx], model.predict_proba(val_X), labels=CLASS_NAMES))
                if not np.isfinite(validation_loss) or not np.isfinite(model.loss_):
                    raise ValueError("Non-finite source loss; no candidate may silently fail")
                history.append({"epoch": epoch, "training_loss": float(model.loss_), "validation_loss": validation_loss})
                if validation_loss < best_loss - .0001:
                    best, best_loss, best_epoch, stale = copy.deepcopy(model), validation_loss, epoch, 0
                else:
                    stale += 1
                if epoch % 5 == 0 or epoch == 1:
                    print(f"[Yale/{spec['id']}] epoch {epoch}: validation loss {validation_loss:.4f}", flush=True)
                if stale >= 7:
                    break
        networks[spec["id"]] = best
        source_spec = {key: value for key, value in spec.items() if key != "balance"}
        source_spec.update({"resampling_strength": 0., "batch_size": min(512, len(X))})
        metrics = source_metrics(y[val_idx], best.predict(val_X), best.predict_proba(val_X), CLASS_NAMES)
        metrics.update({"label_scale": "ESI", "not_ktas_metrics": True})
        rankings.append({"spec": source_spec, "selected_epoch": best_epoch, "validation_metrics": metrics,
                         "history": history})
        joblib.dump({"preprocessor": pre, "network": best, "feature_names": ENCODER_FEATURES,
            "target_name": "esi_acuity", "schema_version": "yale-esi-source-v1", "spec": source_spec,
            "sklearn_version": sklearn.__version__, "source_url": SOURCE_URL,
            "research_only": True}, args.output_dir / f"yale_{spec['id']}.joblib")
    # Test labels never select activation, optimizer, epoch or representation.
    rankings.sort(key=lambda r: (r["validation_metrics"]["log_loss"], r["spec"]["id"]))
    selected = rankings[0]
    winner = networks[selected["spec"]["id"]]
    test_X = pre.transform(data.iloc[test_idx][ENCODER_FEATURES])
    test_metrics = source_metrics(y[test_idx], winner.predict(test_X), winner.predict_proba(test_X), CLASS_NAMES)
    test_metrics.update({"label_scale": "ESI", "not_ktas_metrics": True})
    encoder = freeze_hidden(pre, winner, ENCODER_FEATURES)
    control = random_control(encoder, args.seed)
    joblib.dump(encoder, args.output_dir / "yale_frozen_encoder.joblib")
    joblib.dump(control, args.output_dir / "yale_random_encoder.joblib")
    counts = lambda rows: {str(k): int(v) for k, v in pd.Series(y[rows]).value_counts().sort_index().items()}
    row_hash = lambda rows: hashlib.sha256(np.sort(data.iloc[rows]["source_row"].to_numpy()).tobytes()).hexdigest()
    report = {"source_url": SOURCE_URL, "paper_url": PAPER_URL, "label_scale": "ESI",
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__,
                    "numpy": np.__version__, "pandas": pd.__version__},
        "feature_names": ENCODER_FEATURES, "architecture": [7, 16, 8, 5],
        "training_pool_rows": len(train_pool), "training_rows": len(train_idx), "training_cap": args.source_training_cap,
        "validation_rows": len(val_idx), "test_rows": len(test_idx),
        "training_class_counts": counts(train_idx), "validation_class_counts": counts(val_idx), "test_class_counts": counts(test_idx),
        "partition_source_row_hashes": {"training": row_hash(train_idx), "validation": row_hash(val_idx), "test": row_hash(test_idx)},
        "group_overlap": 0, "patient_independence_established": False,
        "selection": "Lowest source ESI validation log-loss; no test-driven choices",
        "training_balance": "Original source distribution; no resampling or synthetic data",
        "selected_spec": selected["spec"], "selected_epoch": selected["selected_epoch"],
        "validation_ranking": rankings, "selected_test_metrics": test_metrics,
        "majority_test_accuracy": float((y[test_idx] == pd.Series(y[train_idx]).mode().iloc[0]).mean()),
        "source_output_head_transferred": False}
    print(f"[Yale] selected {selected['spec']['id']}; native ESI test accuracy {test_metrics['accuracy']:.4f}", flush=True)
    return encoder, control, report


def run(args):
    source = pd.read_csv(args.source_data)
    encoder, control, source_report = train_yale_source(source, args)
    # Save the completed source stage before beginning the independent KTAS run.
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.with_name("YALE_SOURCE_NEURAL_RESULTS.json").write_text(json.dumps(source_report, indent=2), encoding="utf-8")
    data = load_dataset(args.ktas_data)
    train_idx, dev_idx = train_test_split(np.arange(len(data)), test_size=.2,
        stratify=data[TARGET_NAME], random_state=args.seed)
    training, development = data.iloc[train_idx], data.iloc[dev_idx]
    training, purged = purge_overlap(training, development)
    search_args = SimpleNamespace(seed=args.seed, cv_folds=3, outer_folds=3, jobs=1)
    search = PolicySearch(search_args, NEURAL_SPECS)
    variants = [("no_transfer", None), ("yale_random_features", control), ("yale_trained_features", encoder)]
    results = []
    for name, frozen in variants:
        policy = {"id": name, "features": FEATURE_NAMES, "missing_indicators": True, "frozen_encoder": frozen}
        ranking = search.compare(training, policy, args.seed, "KTAS-selection")
        pipe = fit(ranking[0]["spec"], policy, training, args.seed)
        development_metrics = evaluate_pipeline(pipe, development[FEATURE_NAMES], development[TARGET_NAME].to_numpy())
        nested = nested_policy_evaluation(data, policy, search)
        sites = []
        for site in sorted(data["site"].unique()):
            source_site, target_site = data[data["site"] != site], data[data["site"] == site]
            source_site, count = purge_overlap(source_site, target_site)
            site_ranking = search.compare(source_site, policy, args.seed, f"KTAS-site-{site}")
            site_pipe = fit(site_ranking[0]["spec"], policy, source_site, args.seed)
            sites.append({"held_out_site": str(site), "purged_rows": count,
                "selected_spec": site_ranking[0]["spec"],
                "metrics": evaluate_pipeline(site_pipe, target_site[FEATURE_NAMES], target_site[TARGET_NAME].to_numpy())})
        provenance = {"ktas_source": "Moon et al. 2019", "supervised_ktas_rows": len(data),
            "ktas_sha256": hashlib.sha256(args.ktas_data.read_bytes()).hexdigest(),
            "external_source": "Hong, Haimovich and Taylor, Yale 2018" if frozen is not None else None,
            "external_source_url": SOURCE_URL if frozen is not None else None,
            "external_encoder_activation": encoder.activation if frozen is not None else None,
            "source_esi_labels_added_to_ktas": 0, "source_head_transferred": False}
        art = artifact(pipe, ranking[0]["spec"], training, development, search_args, ranking, provenance)
        art.update({"model_version": "3.2.0-research", "input_policy": name, "research_only": True})
        art["limitations"] += ["Exploratory activation/optimizer survey on reused KTAS data; no independent new KTAS cohort."]
        save_artifact(art, args.output_dir / f"ktas_neural_{name}.joblib", f"ktas_neural_{name}_metrics.json")
        results.append({"variant": name, "training_cv_ranking": ranking, "selected_spec": ranking[0]["spec"],
            "development_metrics": development_metrics, "neural_training": pipe.named_steps["clf"].training_details(),
            "nested_cv": nested, "site_transfer": sites})
        print(f"[KTAS/{name}] development {development_metrics['accuracy']:.4f}; nested {nested['metrics']['accuracy']:.4f}", flush=True)
    report = {"reviewed_on": "2026-11-04", "experiment": "Three activations x two optimizers, Yale ESI source, native KTAS heads",
        "runtime": source_report["runtime"],
        "seed": args.seed, "specs_fixed_before_run": NEURAL_SPECS, "variants_fixed_before_run": [v[0] for v in variants],
        "source_data_sha256": hashlib.sha256(args.source_data.read_bytes()).hexdigest(),
        "ktas_data_sha256": hashlib.sha256(args.ktas_data.read_bytes()).hexdigest(),
        "source_training": source_report, "ktas_training_rows": len(training), "ktas_development_rows": len(development),
        "purged_training_rows": purged, "inner_folds": 3, "outer_folds": 3, "results": results,
        "selection_objective": "0.4 macro-F1 + 0.3 exact accuracy + 0.3 native KTAS 1/2 recall",
        "active_artifact_replaced": False,
        "limitations": ["Source vitals aggregate through rooming, not a guaranteed initial-triage instant.",
            "No stable patient IDs in either public release; signature grouping is only a partial safeguard.",
            "ESI is not KTAS: only hidden features transfer, never the ESI output head or labels.",
            "Random and trained hidden encoders use the same source-trained scaler and hidden activation.",
            "KTAS outer labels do not select activation/optimizer; inner CV and inner neural early stopping are isolated.",
            "All KTAS evaluations reuse previously inspected data, with many cumulative comparisons; external validation remains necessary.",
            "Saved models are separate research candidates; current serving artifacts and workflow rules unchanged."]}
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-data", type=Path, default=Path("../output/datasets/yale_ed_2018/source_intake.csv"))
    parser.add_argument("--ktas-data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/yale_ed_2018/research_models"))
    parser.add_argument("--report", type=Path, default=Path("../docs/NEURAL_SURVEY_RESULTS.json"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--source-epochs", type=int, default=50)
    parser.add_argument("--source-training-cap", type=int, default=100000)
    args = parser.parse_args()
    if min(args.source_epochs, args.source_training_cap) < 1:
        parser.error("Epoch and training cap must be positive")
    run(args)


if __name__ == "__main__":
    main()
