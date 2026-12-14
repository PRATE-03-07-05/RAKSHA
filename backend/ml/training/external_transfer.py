"""Train source-grade MLP, discard its head, and audit frozen transfer to KTAS.

This is an exploratory, fixed comparison on reused KTAS data. Source grades are
never relabelled KTAS. No serving model is automatically replaced.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score, log_loss
from sklearn.model_selection import GroupShuffleSplit, train_test_split
from sklearn.neural_network import MLPClassifier
from threadpoolctl import threadpool_limits

from ..data.ktas import load_dataset
from ..data.prepare_iran_ed import ENCODER_FEATURES, SOURCE_TARGET
from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from ..preprocessing.pipeline import build_numeric_preprocessor
from ..preprocessing.transfer import FrozenTriageEncoder
from .dataset_robustness import CANDIDATES, PolicySearch, fit, nested_policy_evaluation
from .experiments import artifact, purge_overlap, save_artifact
from .train import evaluate_pipeline


def source_groups(data, feature_names=None):
    """Connected encounter/signature groups, using inputs only, never labels.

    Stable patient IDs are absent. A component keeps both repeated encounter
    keys and identical numeric intake signatures out of different partitions.
    """
    parent = np.arange(len(data))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        first, second = find(i), find(j)
        if first != second:
            parent[second] = first

    names = ENCODER_FEATURES if feature_names is None else feature_names
    signatures = pd.util.hash_pandas_object(data[names], index=False).to_numpy()
    seen_encounter, seen_signature = {}, {}
    for i, (encounter, signature) in enumerate(zip(data["encounter_group"], signatures)):
        if encounter in seen_encounter:
            union(i, seen_encounter[encounter])
        else:
            seen_encounter[encounter] = i
        if signature in seen_signature:
            union(i, seen_signature[signature])
        else:
            seen_signature[signature] = i
    return np.array([find(i) for i in range(len(data))])


def source_metrics(actual, predicted, probabilities, classes):
    return {"accuracy": float(accuracy_score(actual, predicted)),
        "macro_f1": float(f1_score(actual, predicted, labels=classes, average="macro", zero_division=0)),
        "log_loss": float(log_loss(actual, probabilities, labels=classes)),
        "per_class": classification_report(actual, predicted, labels=classes, output_dict=True, zero_division=0),
        "confusion_matrix": {"labels": classes, "matrix": confusion_matrix(actual, predicted, labels=classes).tolist()},
        "label_scale": "IRAN_SOURCE_TRIAGE_GRADE", "not_ktas_metrics": True}


def freeze_hidden(preprocessor, model, feature_names=ENCODER_FEATURES):
    return FrozenTriageEncoder(
        medians=preprocessor.named_steps["impute"].statistics_.copy(),
        means=preprocessor.named_steps["scale"].mean_.copy(),
        scales=preprocessor.named_steps["scale"].scale_.copy(),
        weights=tuple(w.copy() for w in model.coefs_[:-1]),
        biases=tuple(b.copy() for b in model.intercepts_[:-1]),
        feature_names=list(feature_names), activation=getattr(model, "activation", "relu"))


def random_control(encoder, seed):
    rng = np.random.RandomState(seed)
    weights, biases = [], []
    for matrix in encoder.weights:
        limit = np.sqrt(6 / sum(matrix.shape))
        weights.append(rng.uniform(-limit, limit, size=matrix.shape))
        biases.append(rng.uniform(-limit, limit, size=matrix.shape[1]))
    return FrozenTriageEncoder(encoder.medians.copy(), encoder.means.copy(), encoder.scales.copy(),
        tuple(weights), tuple(biases), list(encoder.feature_names), getattr(encoder, "activation", "relu"))


def train_source(data, output_dir, seed=42, max_epochs=50, patience=7):
    if "ktas_expert" in data or "esi_acuity" in data:
        raise ValueError("Only original Iranian source grades may train this source model")
    groups = source_groups(data)
    trainval_idx, test_idx = next(GroupShuffleSplit(n_splits=1, test_size=.2, random_state=seed).split(data, groups=groups))
    train_pos, val_pos = next(GroupShuffleSplit(n_splits=1, test_size=.2, random_state=seed+1).split(
        data.iloc[trainval_idx], groups=groups[trainval_idx]))
    train_idx, val_idx = trainval_idx[train_pos], trainval_idx[val_pos]
    partitions = [set(groups[idx]) for idx in [train_idx, val_idx, test_idx]]
    assert not partitions[0] & partitions[1] and not partitions[0] & partitions[2] and not partitions[1] & partitions[2]
    y = data[SOURCE_TARGET].astype(str).to_numpy()
    classes = sorted(np.unique(y).tolist())
    if classes != CLASS_NAMES or set(y[train_idx]) != set(classes):
        raise ValueError("Source training partition must contain all native grade values 1-5")
    preprocessor = build_numeric_preprocessor(add_indicator=False)
    train_X = preprocessor.fit_transform(data.iloc[train_idx][ENCODER_FEATURES])
    val_X = preprocessor.transform(data.iloc[val_idx][ENCODER_FEATURES])
    test_X = preprocessor.transform(data.iloc[test_idx][ENCODER_FEATURES])
    model = MLPClassifier(hidden_layer_sizes=(16, 8), alpha=.01, learning_rate_init=.001,
        batch_size=min(512, len(train_X)), max_iter=1, random_state=seed, shuffle=True,
        solver="adam", activation="relu")
    history, best, best_loss, stale, best_epoch = [], None, float("inf"), 0, 0
    with threadpool_limits(limits=1):
        for epoch in range(1, max_epochs+1):
            model.partial_fit(train_X, y[train_idx], classes=classes)
            loss = log_loss(y[val_idx], model.predict_proba(val_X), labels=classes)
            history.append({"epoch": epoch, "training_loss": float(model.loss_), "validation_loss": float(loss)})
            if loss < best_loss - .0001:
                best, best_loss, stale, best_epoch = copy.deepcopy(model), loss, 0, epoch
            else:
                stale += 1
            print(f"[source] epoch {epoch}: validation loss {loss:.4f}", flush=True)
            if stale >= patience:
                break
    encoder = freeze_hidden(preprocessor, best)
    control = random_control(encoder, seed)
    metrics = source_metrics(y[test_idx], best.predict(test_X), best.predict_proba(test_X), classes)
    # Real source network remains separate and explicitly incompatible with the
    # KTAS loader. Frozen encoders below contain no output head or source labels.
    output_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump({"preprocessor": preprocessor, "network": best, "target_name": SOURCE_TARGET,
        "schema_version": "iran-ed-source-v1", "feature_names": ENCODER_FEATURES,
        "sklearn_version": sklearn.__version__, "test_metrics": metrics}, output_dir / "source_grade_network.joblib")
    joblib.dump(encoder, output_dir / "frozen_encoder.joblib")
    joblib.dump(control, output_dir / "random_encoder.joblib")
    counts = lambda idx: {str(k): int(v) for k, v in pd.Series(y[idx]).value_counts().sort_index().items()}
    split_digest = lambda idx: hashlib.sha256(np.sort(data.iloc[idx]["source_row"].to_numpy()).tobytes()).hexdigest()
    report = {"architecture": [len(ENCODER_FEATURES), 16, 8, len(classes)],
        "encoder_architecture": [len(ENCODER_FEATURES), 16, 8], "feature_names": ENCODER_FEATURES,
        "max_epochs": max_epochs, "patience": patience, "selected_epoch": best_epoch,
        "training_rows": len(train_idx), "validation_rows": len(val_idx), "test_rows": len(test_idx),
        "training_class_counts": counts(train_idx), "validation_class_counts": counts(val_idx),
        "test_class_counts": counts(test_idx), "input_group_overlap": 0,
        "grouping": "Connected repeated encounter keys and identical encoder input signatures; no stable patient identifier",
        "source_row_partition_hashes": {"training": split_digest(train_idx), "validation": split_digest(val_idx), "test": split_digest(test_idx)},
        "source_test_metrics": metrics, "majority_test_accuracy": float((y[test_idx] == pd.Series(y[train_idx]).mode().iloc[0]).mean()),
        "history": history, "class_balancing": "None; original source training distribution, no synthetic rows",
        "source_output_head_transferred": False,
        "limitations": ["Source triage grades are not established expert KTAS labels.",
            "Severe missingness and only 12 adult grade-5 records in full imported data.",
            "Group split is not a patient-independent or prospective validation.",
            "No source output head or probability is used as a KTAS prediction."]}
    return encoder, control, report


def run(args):
    source = pd.read_csv(args.source_data, dtype={SOURCE_TARGET: str})
    encoder, control, source_report = train_source(source, args.output_dir, args.seed, args.source_epochs)
    data = load_dataset(args.ktas_data)
    train_idx, dev_idx = train_test_split(np.arange(len(data)), test_size=.2,
        stratify=data[TARGET_NAME], random_state=args.seed)
    training, development = data.iloc[train_idx], data.iloc[dev_idx]
    training, purged = purge_overlap(training, development)
    search_args = SimpleNamespace(seed=args.seed, cv_folds=3, outer_folds=3, jobs=1)
    search = PolicySearch(search_args)
    variants = [("baseline", None), ("random_hidden_features", control), ("pretrained_hidden_features", encoder)]
    results = []
    for variant_id, frozen in variants:
        policy = {"id": variant_id, "features": FEATURE_NAMES, "missing_indicators": True,
                  "frozen_encoder": frozen}
        ranking = search.compare(training, policy, args.seed, "development-selection")
        pipe = fit(ranking[0]["spec"], policy, training, args.seed)
        dev_metrics = evaluate_pipeline(pipe, development[FEATURE_NAMES], development[TARGET_NAME].to_numpy())
        # Also compare the same trained neural configuration directly, regardless
        # of whether it wins training-only model-family selection.
        neural_spec = next(s for s in CANDIDATES if s["family"] == "neural_network_mlp")
        neural_pipe = fit(neural_spec, policy, training, args.seed)
        neural_metrics = evaluate_pipeline(neural_pipe, development[FEATURE_NAMES], development[TARGET_NAME].to_numpy())
        nested = nested_policy_evaluation(data, policy, search)
        sites = []
        for site in sorted(data["site"].unique()):
            source_site, target_site = data[data["site"] != site], data[data["site"] == site]
            source_site, overlap_count = purge_overlap(source_site, target_site)
            site_ranking = search.compare(source_site, policy, args.seed, f"site-{site}")
            site_pipe = fit(site_ranking[0]["spec"], policy, source_site, args.seed)
            sites.append({"held_out_site": str(site), "purged_rows": overlap_count,
                "selected_spec": site_ranking[0]["spec"],
                "metrics": evaluate_pipeline(site_pipe, target_site[FEATURE_NAMES], target_site[TARGET_NAME].to_numpy())})
        provenance = {"supervised_ktas_rows": len(data), "ktas_source": "Moon et al. 2019",
            "ktas_sha256": hashlib.sha256(args.ktas_data.read_bytes()).hexdigest(),
            "external_source": "BaniHassan et al. 2024 / Mendeley vhzyyktrz5.1" if frozen is not None else None,
            "external_source_grade_labels_added_to_ktas": 0, "source_head_transferred": False,
            "external_source_data_sha256": hashlib.sha256(args.source_data.read_bytes()).hexdigest()}
        art = artifact(pipe, ranking[0]["spec"], training, development, search_args, ranking, provenance)
        art.update({"model_version": "3.1.0-research", "input_policy": variant_id,
                    "research_only": True, "external_encoder_frozen": frozen is not None})
        art["limitations"] += ["Exploratory transfer experiment; no independent new KTAS test cohort."]
        save_artifact(art, args.output_dir / f"ktas_{variant_id}.joblib", f"ktas_{variant_id}_metrics.json")
        # Preserve the separately trained KTAS neural model for review too.
        neural_art = artifact(neural_pipe, neural_spec, training, development, search_args, ranking, provenance)
        neural_art.update({"model_version": "3.1.0-research", "input_policy": variant_id, "research_only": True})
        save_artifact(neural_art, args.output_dir / f"ktas_neural_{variant_id}.joblib", f"ktas_neural_{variant_id}_metrics.json")
        results.append({"variant": variant_id, "training_cv_ranking": ranking,
            "selected_spec": ranking[0]["spec"], "development_metrics": dev_metrics,
            "neural_development_metrics": neural_metrics, "neural_training": neural_pipe.named_steps["clf"].training_details(),
            "nested_cv": nested, "site_transfer": sites})
        print(f"[{variant_id}] development {dev_metrics['accuracy']:.4f}, nested {nested['metrics']['accuracy']:.4f}", flush=True)
    report = {"reviewed_on": "2026-11-03", "experiment": "Frozen external hidden representations, separate native heads",
        "source_data_sha256": hashlib.sha256(args.source_data.read_bytes()).hexdigest(),
        "ktas_data_sha256": hashlib.sha256(args.ktas_data.read_bytes()).hexdigest(),
        "seed": args.seed, "source_training": source_report, "ktas_training_rows": len(training),
        "ktas_development_rows": len(development), "purged_training_rows": purged,
        "inner_folds": 3, "outer_folds": 3, "candidate_specs_fixed_before_run": CANDIDATES,
        "variants_fixed_before_run": [v[0] for v in variants],
        "selection_objective": "0.4 macro-F1 + 0.3 accuracy + 0.3 recall of native KTAS levels 1/2",
        "results": results, "active_artifact_replaced": False,
        "interpretation": ["Source has no verified expert KTAS labels; none were pooled or mapped.",
            "Both random and trained feature encoders use identical source-training-only numeric preprocessing.",
            "Only two hidden ReLU layers transfer; source output head discarded. KTAS classifier learns exclusively from KTAS labels.",
            "KTAS preprocessing, text vocabulary and feature scaling are fit within each KTAS training partition.",
            "Model-family selection uses training-only CV, with identical grouped outer folds across variants.",
            "Random-feature control distinguishes external supervised learning from merely adding nonlinear predictors.",
            "All KTAS evaluations reuse previously inspected data; no claim of independent clinical improvement.",
            "Saved candidate artifacts are separate research files; active model and workflow rules remain unchanged."]}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-data", type=Path, default=Path("../output/datasets/iran_ed_2024/source_intake.csv"))
    parser.add_argument("--ktas-data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/iran_ed_2024/research_models"))
    parser.add_argument("--report", type=Path, default=Path("../docs/EXTERNAL_TRANSFER_RESULTS.json"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--source-epochs", type=int, default=50)
    args = parser.parse_args()
    if args.source_epochs < 1:
        parser.error("source-epochs must be positive")
    run(args)


if __name__ == "__main__":
    main()
