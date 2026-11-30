"""Exploratory hospital/missingness audit; writes research results, never deploys.

Compare three predeclared input policies on identical grouped outer folds. Each
policy selects among the same three estimators using its training folds only.
All labels/holdouts have been used in prior research: this is not fresh validation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from sklearn.metrics import make_scorer
from sklearn.model_selection import cross_validate, train_test_split
from threadpoolctl import threadpool_limits

from ..data.ktas import load_dataset
from ..evaluation.metrics import accuracy_aware_score, build_metrics
from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from ..preprocessing.pipeline import build_pipeline
from .experiments import SPECS, classifier, grouped_splits, purge_overlap, row_groups
from .train import evaluate_pipeline

POLICIES = [
    {"id": "all_inputs", "features": FEATURE_NAMES, "missing_indicators": True},
    {"id": "without_spo2", "features": [n for n in FEATURE_NAMES if n != "spo2"],
     "missing_indicators": True},
    {"id": "without_numeric_missing_indicators", "features": FEATURE_NAMES,
     "missing_indicators": False},
]
CANDIDATES = [s for s in SPECS if s["id"] in
              {"lr_c10_original", "lr_c1_balanced", "mlp_partial"}]


def policy_pipeline(spec, policy, seed):
    return build_pipeline(classifier(spec, seed), policy["features"],
                          missing_indicators=policy["missing_indicators"],
                          frozen_encoder=policy.get("frozen_encoder"))


def missingness_profile(df):
    sites = {}
    for site, rows in df.groupby("site"):
        sites[str(site)] = {
            "rows": len(rows), "urgent_fraction": float(rows[TARGET_NAME].isin(["1", "2"]).mean()),
            "missing_fraction": {name: float(rows[name].isna().mean())
                                 for name in FEATURE_NAMES if name not in
                                 {"chief_complaint", "mental_status", "injury"}},
        }
    return sites


class PolicySearch:
    def __init__(self, args, candidates=None):
        self.args, self.cache = args, {}
        self.candidates = CANDIDATES if candidates is None else candidates

    def compare(self, data, policy, seed, label):
        key = (tuple(data.index), policy["id"], seed)
        if key in self.cache:
            return self.cache[key]
        splits = grouped_splits(data, self.args.cv_folds, seed)
        ranking = []
        for spec in self.candidates:
            with threadpool_limits(limits=1):
                scores = cross_validate(policy_pipeline(spec, policy, self.args.seed),
                    data[policy["features"]], data[TARGET_NAME].to_numpy(), cv=splits,
                    scoring={"objective": make_scorer(accuracy_aware_score),
                             "accuracy": "accuracy", "macro_f1": "f1_macro"},
                    n_jobs=1, error_score="raise")
            result = {"spec": spec, "mean": float(scores["test_objective"].mean()),
                      "cv_accuracy": float(scores["test_accuracy"].mean()),
                      "cv_macro_f1": float(scores["test_macro_f1"].mean()),
                      "fold_scores": scores["test_objective"].tolist()}
            ranking.append(result)
            print(f"[{label}/{policy['id']}] {spec['id']}: {result['mean']:.4f}", flush=True)
        ranking.sort(key=lambda row: (-row["mean"], row["spec"]["id"]))
        self.cache[key] = ranking
        return ranking


def fit(spec, policy, training, seed):
    pipe = policy_pipeline(spec, policy, seed)
    with threadpool_limits(limits=1):
        pipe.fit(training[policy["features"]], training[TARGET_NAME].to_numpy())
    return pipe


def nested_policy_evaluation(data, policy, search):
    probabilities = np.zeros((len(data), len(CLASS_NAMES)))
    predicted = np.empty(len(data), dtype=object)
    folds = []
    for number, (train_idx, val_idx) in enumerate(grouped_splits(
            data, search.args.outer_folds, search.args.seed + 100), 1):
        training, validation = data.iloc[train_idx], data.iloc[val_idx]
        ranking = search.compare(training, policy, search.args.seed + number, f"outer-{number}")
        spec = ranking[0]["spec"]
        pipe = fit(spec, policy, training, search.args.seed)
        raw = pipe.predict_proba(validation[policy["features"]])
        for col, cls in enumerate(pipe.named_steps["clf"].classes_):
            probabilities[val_idx, CLASS_NAMES.index(cls)] = raw[:, col]
        predicted[val_idx] = pipe.predict(validation[policy["features"]])
        assert not set(row_groups(training)) & set(row_groups(validation))
        folds.append({"fold": number, "train_rows": len(training), "validation_rows": len(validation),
                      "selected_spec": spec, "group_overlap": 0,
                      "metrics": evaluate_pipeline(pipe, validation[policy["features"]],
                                                   validation[TARGET_NAME].to_numpy())})
    return {"metrics": build_metrics(data[TARGET_NAME].to_numpy(), predicted, CLASS_NAMES, probabilities),
            "folds": folds, "source_rows": data["source_row"].astype(int).tolist(),
            "actual": data[TARGET_NAME].tolist(), "predicted": predicted.tolist()}


def run(args):
    data = load_dataset(args.data)
    train_idx, dev_idx = train_test_split(np.arange(len(data)), test_size=.2,
        stratify=data[TARGET_NAME], random_state=args.seed)
    training, development = data.iloc[train_idx], data.iloc[dev_idx]
    training, purged = purge_overlap(training, development)
    search = PolicySearch(args)
    results = []
    for policy in POLICIES:
        ranking = search.compare(training, policy, args.seed, "development-selection")
        pipe = fit(ranking[0]["spec"], policy, training, args.seed)
        development_metrics = evaluate_pipeline(pipe, development[policy["features"]],
                                                development[TARGET_NAME].to_numpy())
        nested = nested_policy_evaluation(data, policy, search)
        sites = []
        for site in sorted(data["site"].unique()):
            source, target = data[data["site"] != site], data[data["site"] == site]
            source, count = purge_overlap(source, target)
            site_ranking = search.compare(source, policy, args.seed, f"site-{site}")
            site_pipe = fit(site_ranking[0]["spec"], policy, source, args.seed)
            sites.append({"held_out_site": str(site), "source_rows": len(source),
                          "purged_source_rows": count, "selected_spec": site_ranking[0]["spec"],
                          "metrics": evaluate_pipeline(site_pipe, target[policy["features"]],
                                                       target[TARGET_NAME].to_numpy())})
        results.append({"policy": policy, "training_cv_ranking": ranking,
                        "development_metrics": development_metrics, "nested_cv": nested,
                        "site_transfer": sites})
        print(f"[{policy['id']}] nested={nested['metrics']['accuracy']}; "
              f"site accuracy={[s['metrics']['accuracy'] for s in sites]}", flush=True)
    report = {"audit_version": "1.0", "seed": args.seed,
        "dataset_sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
        "rows": len(data), "training_rows": len(training), "development_rows": len(development),
        "purged_training_rows": purged, "inner_folds": args.cv_folds, "outer_folds": args.outer_folds,
        "candidates_fixed_before_run": CANDIDATES, "policies_fixed_before_run": POLICIES,
        "selection_objective": "0.4 macro-F1 + 0.3 accuracy + 0.3 urgent (1/2) recall",
        "missingness_by_site": missingness_profile(data), "results": results,
        "active_model_changed": False,
        "interpretation": ["Exploratory audit on previously inspected data, not an independent test.",
            "Same full-intake signature grouping and folds for all policies; no patient IDs released.",
            "Removing indicators cannot remove all missingness information from median-imputed values.",
            "No active artifact is replaced by this audit. No ESI labels enter KTAS training.",
            "SpO2 remains an intake field and an input to independent clinical workflow rules."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {args.output}", flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output", type=Path, default=Path("../docs/DATASET_ROBUSTNESS_RESULTS.json"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--cv-folds", type=int, default=3)
    parser.add_argument("--outer-folds", type=int, default=3)
    args = parser.parse_args()
    if min(args.cv_folds, args.outer_folds) < 2:
        parser.error("At least two folds required")
    run(args)


if __name__ == "__main__":
    main()
