"""Fixed staged comparisons and group-aware nested model selection.

The original 254-row development holdout is retained for historical comparison.
Only training-fold scores choose models. Nested evaluation uses outer predictions
whose complete feature processing and hyperparameter choice exclude their labels.
"""
import hashlib
import json
import platform
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, make_scorer
from sklearn.model_selection import StratifiedGroupKFold, cross_validate, train_test_split
from threadpoolctl import threadpool_limits

from ..data.ktas import load_dataset
from ..evaluation.metrics import accuracy_aware_score, build_metrics
from ..paths import ARTIFACT_PATH, BACKEND_DIR, NEURAL_ARTIFACT_NAME
from ..preprocessing.features import (BASE_FEATURE_NAMES, CLASS_NAMES, FEATURE_NAMES,
                                      SCHEMA_VERSION, STAGE_ONE_FEATURES, TARGET_NAME)
from ..preprocessing.pipeline import build_pipeline
from .neural_network import BalancedMLPClassifier
from .train import MODEL_VERSION, evaluate_pipeline

# Fixed before this run; no holdout-driven search expansion.
SPECS = [
    {"id": "lr_c01_original", "family": "logistic_regression", "C": .1, "class_weight": None},
    {"id": "lr_c1_original", "family": "logistic_regression", "C": 1., "class_weight": None},
    {"id": "lr_c10_original", "family": "logistic_regression", "C": 10., "class_weight": None},
    {"id": "lr_c1_balanced", "family": "logistic_regression", "C": 1., "class_weight": "balanced"},
    {"id": "rf_balanced", "family": "random_forest"},
    {"id": "hgb_balanced", "family": "hist_gradient_boosting"},
    {"id": "mlp_full", "family": "neural_network_mlp", "layers": [16, 8], "alpha": .01, "lr": .001, "balance": 1.},
    {"id": "mlp_partial", "family": "neural_network_mlp", "layers": [16, 8], "alpha": .01, "lr": .001, "balance": .5},
    {"id": "mlp_original", "family": "neural_network_mlp", "layers": [16, 8], "alpha": .01, "lr": .001, "balance": 0.},
    {"id": "mlp_wider_regularized", "family": "neural_network_mlp", "layers": [32, 16], "alpha": .1, "lr": .003, "balance": .5},
    {"id": "mlp_small_regularized", "family": "neural_network_mlp", "layers": [16], "alpha": .1, "lr": .003, "balance": 0.},
]


def classifier(spec, seed):
    family = spec["family"]
    if family == "logistic_regression":
        return LogisticRegression(C=spec["C"], class_weight=spec["class_weight"],
                                  max_iter=3000, random_state=seed)
    if family == "random_forest":
        return RandomForestClassifier(n_estimators=200, min_samples_leaf=3,
            max_depth=12, class_weight="balanced", n_jobs=1, random_state=seed)
    if family == "hist_gradient_boosting":
        return HistGradientBoostingClassifier(max_iter=100, max_leaf_nodes=15,
            l2_regularization=.1, class_weight="balanced", random_state=seed)
    return BalancedMLPClassifier(hidden_layer_sizes=tuple(spec["layers"]), alpha=spec["alpha"],
        learning_rate_init=spec["lr"], balance_strength=spec["balance"],
        max_epochs=spec.get("max_epochs", 250), patience=spec.get("patience", 20), random_state=seed,
        activation=spec.get("activation", "relu"), solver=spec.get("solver", "adam"),
        momentum=spec.get("momentum", .9), nesterovs_momentum=spec.get("nesterovs_momentum", True),
        text_components=spec.get("text_components", 16), weight_power=spec.get("weight_power", 0.),
        weight_cap=spec.get("weight_cap", 4.), urgent_weight=spec.get("urgent_weight", 1.),
        initialization=spec.get("initialization", "glorot"), clinical_signals=spec.get("clinical_signals", False))


def row_groups(df):
    if "patient_group" in df and df["patient_group"].notna().all():
        return df["patient_group"].astype(str).to_numpy()
    # No patient IDs in the public release. Keep identical intake signatures
    # together, without claiming that this proves patient independence.
    return pd.util.hash_pandas_object(df[FEATURE_NAMES].fillna("__MISSING__").astype(str),
                                     index=False).astype(str).to_numpy()


def grouped_splits(df, folds, seed):
    if df[TARGET_NAME].value_counts().min() < folds:
        raise ValueError("Not enough examples of every class for grouped CV")
    splitter = StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=seed)
    splits = list(splitter.split(df, df[TARGET_NAME], groups=row_groups(df)))
    for train, validation in splits:
        if df.iloc[train][TARGET_NAME].value_counts().min() < 2:
            raise ValueError("Insufficient class support for inner neural validation")
    return splits


def purge_overlap(training, validation):
    """Remove shared patient/signature groups using inputs only, never labels."""
    keep = ~np.isin(row_groups(training), row_groups(validation))
    return training.iloc[np.flatnonzero(keep)], int((~keep).sum())


class Search:
    def __init__(self, args):
        self.args, self.cache = args, {}

    def compare(self, df, names, specs, seed, label):
        key_rows = tuple(df.index.tolist())
        splits = grouped_splits(df, self.args.cv_folds, seed)
        results = []
        scoring = {"objective": make_scorer(accuracy_aware_score),
                   "accuracy": "accuracy", "macro_f1": "f1_macro"}
        for spec in specs:
            key = (key_rows, tuple(names), spec["id"], seed)
            if key not in self.cache:
                with threadpool_limits(limits=1):
                    cv = cross_validate(build_pipeline(classifier(spec, self.args.seed), names),
                        df[names], df[TARGET_NAME].to_numpy(), cv=splits, scoring=scoring,
                        n_jobs=self.args.jobs, error_score="raise")
                self.cache[key] = {
                    "spec": spec, "mean": float(cv["test_objective"].mean()),
                    "std": float(cv["test_objective"].std()),
                    "cv_accuracy": float(cv["test_accuracy"].mean()),
                    "cv_macro_f1": float(cv["test_macro_f1"].mean()),
                    "fold_scores": cv["test_objective"].tolist(),
                }
            result = self.cache[key]
            results.append(result)
            print(f"[{label}] {spec['id']}: score={result['mean']:.4f}, "
                  f"accuracy={result['cv_accuracy']:.4f}, macro-F1={result['cv_macro_f1']:.4f}", flush=True)
        return sorted(results, key=lambda row: (-row["mean"], row["spec"]["id"]))


def fit_model(spec, train, names, seed):
    pipe = build_pipeline(classifier(spec, seed), names)
    with threadpool_limits(limits=1):
        pipe.fit(train[names], train[TARGET_NAME].to_numpy())
    return pipe


def nested_evaluation(df, search):
    probabilities = np.zeros((len(df), len(CLASS_NAMES)))
    predicted = np.empty(len(df), dtype=object)
    fold_reports = []
    for number, (train_idx, val_idx) in enumerate(grouped_splits(
            df, search.args.outer_folds, search.args.seed + 100), 1):
        train, validation = df.iloc[train_idx], df.iloc[val_idx]
        ranking = search.compare(train, FEATURE_NAMES, SPECS,
                                 search.args.seed + number, f"nested-{number}")
        best = ranking[0]["spec"]
        pipe = fit_model(best, train, FEATURE_NAMES, search.args.seed)
        proba = pipe.predict_proba(validation[FEATURE_NAMES])
        classes = list(pipe.named_steps["clf"].classes_)
        for column, cls in enumerate(classes):
            probabilities[val_idx, CLASS_NAMES.index(cls)] = proba[:, column]
        predicted[val_idx] = pipe.predict(validation[FEATURE_NAMES])
        train_groups, val_groups = set(row_groups(train)), set(row_groups(validation))
        assert not train_groups & val_groups
        metrics = evaluate_pipeline(pipe, validation[FEATURE_NAMES],
                                    validation[TARGET_NAME].to_numpy())
        fold_reports.append({"fold": number, "train_rows": len(train), "validation_rows": len(validation),
                             "selected_spec": best, "metrics": metrics,
                             "group_overlap": 0})
        print(f"[nested-{number}] outer accuracy={metrics['accuracy']:.4f}; macro-F1={metrics['macro_f1']:.4f}", flush=True)
    return {"outer_folds": search.args.outer_folds, "inner_folds": search.args.cv_folds,
            "grouping": "Patient group when supplied; otherwise identical full intake signatures",
            "metrics": build_metrics(df[TARGET_NAME].to_numpy(), predicted, CLASS_NAMES, probabilities),
            "folds": fold_reports,
            "source_rows": df["source_row"].astype(int).tolist(),
            "actual": df[TARGET_NAME].tolist(), "predicted": predicted.tolist()}


def artifact(pipe, spec, train, dev, args, ranking, provenance, feature_names=None):
    names = FEATURE_NAMES if feature_names is None else feature_names
    with threadpool_limits(limits=1):
        weights = permutation_importance(pipe, train[names], train[TARGET_NAME].to_numpy(),
            scoring=make_scorer(accuracy_aware_score), n_repeats=3,
            random_state=args.seed, n_jobs=args.jobs)
    neural = isinstance(pipe.named_steps["clf"], BalancedMLPClassifier)
    return {
        "pipeline": pipe, "schema_version": SCHEMA_VERSION, "target_name": TARGET_NAME,
        "classes": CLASS_NAMES, "feature_names": names, "model_name": spec["family"],
        "model_family": "NEURAL_NETWORK" if neural else "CLASSICAL_ML",
        "model_configuration": spec, "model_version": MODEL_VERSION,
        "trained_at": datetime.now(timezone.utc).isoformat(), "sklearn_version": sklearn.__version__,
        "python_version": platform.python_version(), "dataset": provenance,
        "test_metrics": evaluate_pipeline(pipe, dev[names], dev[TARGET_NAME].to_numpy()),
        "cv_results": ranking, "neural_training": pipe.named_steps["clf"].training_details() if neural else None,
        "global_feature_weights": {name: max(0., float(weight))
                                  for name, weight in zip(names, weights.importances_mean)},
        "split": {"train_rows": len(train), "test_rows": len(dev),
                  "test_source_rows": dev["source_row"].astype(int).tolist()},
        "limitations": ["Research only; independent Indian community-care validation outstanding.",
                        "Historical development holdout has been inspected before.",
                        "No stable patient identifier in public data; signature grouping is only a partial safeguard.",
                        "Pain=0 is undocumented; pain presence stays context only, with unknown preserved.",
                        "English complaint text; uncalibrated probabilities; no pediatric/pregnancy validation."],
    }


def save_artifact(art, path, metrics_name):
    joblib.dump(art, path)
    summary = {key:value for key,value in art.items() if key != "pipeline"}
    (path.parent / metrics_name).write_text(json.dumps(summary, indent=2), encoding="utf-8")


def run(args):
    df = load_dataset(args.data)
    if "source_row" not in df:
        df["source_row"] = np.arange(len(df)) + 2
    if "site" not in df:
        df["site"] = "UNSPECIFIED"
    args.output_dir.mkdir(parents=True, exist_ok=True)
    train_idx, dev_idx = train_test_split(np.arange(len(df)), test_size=args.test_size,
                                        stratify=df[TARGET_NAME], random_state=args.seed)
    train, dev = df.iloc[train_idx], df.iloc[dev_idx]
    train, purged_training_rows = purge_overlap(train, dev)
    print(f"[split] Purged {purged_training_rows} training rows sharing holdout intake signatures; "
          f"{len(train)} train / {len(dev)} development", flush=True)
    search = Search(args)
    fixed_specs = [s for s in SPECS if s["id"] in {"lr_c1_original", "lr_c1_balanced", "mlp_full"}]
    stages = {}
    for label, names in [("1_complaint_and_bp", STAGE_ONE_FEATURES),
                         ("2_pain_mental_injury", FEATURE_NAMES)]:
        ranking = search.compare(train, names, fixed_specs, args.seed, label)
        pipe = fit_model(ranking[0]["spec"], train, names, args.seed)
        stages[label] = {"features": names, "cv_ranking": ranking,
                         "selected_spec": ranking[0]["spec"],
                         "development_metrics": evaluate_pipeline(pipe, dev[names], dev[TARGET_NAME].to_numpy())}
        print(f"[{label}] complete", flush=True)
    balancing = search.compare(train, FEATURE_NAMES,
        [s for s in SPECS if s["id"] in {"mlp_full", "mlp_partial", "mlp_original"}],
        args.seed, "3_balancing")
    ranking = search.compare(train, FEATURE_NAMES, SPECS, args.seed, "4_tuning")
    # Nested outer predictions assess the entire predeclared selection procedure.
    nested = nested_evaluation(df, search)
    # True site-transfer selection: choose each site's model using only the OTHER site.
    sites = []
    if df["site"].nunique() == 2:
        for site in sorted(df["site"].unique()):
            source, target = df[df["site"] != site], df[df["site"] == site]
            source, purged_site_rows = purge_overlap(source, target)
            site_ranking = search.compare(source, FEATURE_NAMES, SPECS, args.seed,
                                          f"site-{site}")
            pipe = fit_model(site_ranking[0]["spec"], source, FEATURE_NAMES, args.seed)
            sites.append({"held_out_site": str(site), "selected_spec": site_ranking[0]["spec"],
                          "purged_source_rows": purged_site_rows,
                          "metrics": evaluate_pipeline(pipe, target[FEATURE_NAMES], target[TARGET_NAME].to_numpy())})
    provenance = {"source": "Moon et al. (2019), doi:10.1371/journal.pone.0216972",
        "url": "https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0216972",
        "license": "CC BY 4.0", "rows": len(df), "seed": args.seed,
        "sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
        "class_counts": df[TARGET_NAME].value_counts().sort_index().to_dict()}
    fitted = {}
    selected_spec = ranking[0]["spec"]
    neural_spec = next(row["spec"] for row in ranking if row["spec"]["family"] == "neural_network_mlp")
    for spec, name, metrics_name in [
        (selected_spec, ARTIFACT_PATH.name, "model_metrics.json"),
        (neural_spec, NEURAL_ARTIFACT_NAME, "neural_network_metrics.json")]:
        if spec["id"] not in fitted:
            pipe = fit_model(spec, train, FEATURE_NAMES, args.seed)
            fitted[spec["id"]] = artifact(pipe, spec, train, dev, args, ranking, provenance)
        save_artifact(fitted[spec["id"]], args.output_dir / name, metrics_name)
    selected, neural = fitted[selected_spec["id"]], fitted[neural_spec["id"]]
    report = {"model_version": MODEL_VERSION, "schema_version": SCHEMA_VERSION,
        "dataset": provenance, "sklearn_version": sklearn.__version__, "python_version": platform.python_version(),
        "selection_objective": "0.4 macro-F1 + 0.3 accuracy + 0.3 recall of levels 1-2 together",
        "candidate_specs_fixed_before_evaluation": SPECS,
        "stages": stages, "balancing_comparison": balancing, "tuning_ranking": ranking,
        "nested_cv": nested, "site_transfer": sites,
        "selected_spec": selected_spec, "best_neural_spec": neural_spec,
        "selected_development_metrics": selected["test_metrics"],
        "neural_development_metrics": neural["test_metrics"],
        "neural_training": neural["neural_training"],
        "split": selected["split"],
        "development_purged_training_rows": purged_training_rows,
        "development_input_signature_overlap": len(set(row_groups(train)) & set(row_groups(dev))),
        "limitations": selected["limitations"]}
    (args.output_dir / "improvement_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.output_dir / "classification_report.txt").write_text(
        classification_report(dev[TARGET_NAME], selected["pipeline"].predict(dev[FEATURE_NAMES]),
                              labels=CLASS_NAMES, zero_division=0), encoding="utf-8")
    (args.output_dir / "confusion_matrix.json").write_text(
        json.dumps(selected["test_metrics"]["confusion_matrix"], indent=2), encoding="utf-8")
    print(json.dumps({"selected": selected_spec, "development": selected["test_metrics"],
                      "nested": nested["metrics"]}, indent=2), flush=True)
