"""Fit and evaluate adjacent-level corrections to the Lampang research model."""
import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np

from ..data.prepare_lampang import FEATURE_SETS, TARGET, digest
from .accuracy_optimization import active_hashes
from .lampang_benchmark import dump, metrics, read_partition
from .lampang_models import preprocessor, reviewed
from .lampang_prediction_stack import validation_inputs


PAIRS = [(2, 3), (3, 4)]
SPECS = [("xgb", fields, 3) for fields in FEATURE_SETS] + [
    ("xgb", "workflow", 5), ("cat", "clinical", 5), ("cat", "workflow", 5)]
MARGINS = [.05, .10, .20, .35, .55, 1.]
WEIGHTS = [.25, .5, .75, 1.]
SEED = 20261112


class BoundaryClassifier:
    def __init__(self, pair, spec):
        self.pair, self.spec = pair, spec

    def fit(self, train, validation=None, rounds=None):
        family, fields, depth = self.spec
        subset = train.loc[train[TARGET].isin(self.pair)]
        columns = FEATURE_SETS[fields]
        X = reviewed(subset[columns], fields)
        y = subset[TARGET].eq(self.pair[1]).astype(int).to_numpy()
        self.pre = preprocessor(X, "xgb").fit(X) if family == "xgb" else None
        if self.pre is not None:
            X = self.pre.transform(X)
        held = None
        if validation is not None:
            valid = validation.loc[validation[TARGET].isin(self.pair)]
            held = (self.transform(valid), valid[TARGET].eq(self.pair[1]).astype(int).to_numpy())
        if family == "xgb":
            from xgboost import XGBClassifier

            self.model = XGBClassifier(max_depth=depth, learning_rate=.045, n_estimators=rounds or 1200,
                reg_lambda=8, min_child_weight=8, subsample=.9, colsample_bytree=.9, n_jobs=2,
                tree_method="hist", eval_metric="logloss", random_state=SEED,
                early_stopping_rounds=70 if held is not None else None)
            self.model.fit(X, y, eval_set=[held] if held is not None else None, verbose=False)
            self.rounds = self.model.best_iteration + 1 if held is not None else rounds
        else:
            from catboost import CatBoostClassifier

            self.model = CatBoostClassifier(depth=depth, learning_rate=.055, iterations=rounds or 1200,
                l2_leaf_reg=8, random_seed=SEED, thread_count=2, allow_writing_files=False, verbose=False)
            self.model.fit(X, y, cat_features=list(X.select_dtypes(exclude="number").columns), eval_set=held,
                use_best_model=held is not None, early_stopping_rounds=70 if held is not None else None)
            self.rounds = self.model.tree_count_
        return self

    def transform(self, data):
        fields = self.spec[1]
        X = reviewed(data[FEATURE_SETS[fields]], fields)
        return self.pre.transform(X) if self.pre is not None else X

    def predict(self, data):
        return self.model.predict_proba(self.transform(data))[:, 1].astype(float)


def fit_candidate(pair, spec, train, validation, package_dir):
    if package_dir not in sys.path:
        sys.path.insert(0, package_dir)
    model = BoundaryClassifier(pair, spec).fit(train, validation=validation)
    return pair, spec, model.rounds, model.predict(validation)


def gate(base, pair, margin):
    a, b = np.asarray(pair) - 1
    top = np.sort(np.argsort(-base, axis=1, kind="stable")[:, :2], axis=1)
    mass = base[:, a] + base[:, b]
    separation = np.divide(abs(base[:, a]-base[:, b]), mass, out=np.ones(len(base)), where=mass > 0)
    return (top[:, 0] == a) & (top[:, 1] == b) & (separation <= margin)


def correction(base, pair, prediction, weight, margin):
    a, b = np.asarray(pair) - 1
    mask = gate(base, pair, margin)
    result = base.copy()
    mass = base[mask, a] + base[mask, b]
    result[mask, b] = (1-weight)*base[mask, b] + weight*mass*prediction[mask]
    result[mask, a] = mass - result[mask, b]
    return result, mask


def combine(base, policies, predictions):
    result = base.copy()
    for policy in policies:
        pair = tuple(policy["pair"])
        changed, mask = correction(base, pair, predictions[pair], policy["weight"], policy["margin"])
        result[mask] = changed[mask]
    return result


def confidence_gate(validation, val_y, test, test_y):
    confidence = validation.max(axis=1)
    order = np.argsort(-confidence, kind="stable")
    n = np.arange(1, len(order)+1)
    accuracy = np.cumsum((validation.argmax(1)+1 == val_y)[order])/n
    z = 1.95996398454
    lower = (accuracy + z*z/(2*n) - z*np.sqrt((accuracy*(1-accuracy)+z*z/(4*n))/n))/(1+z*z/n)
    last = np.r_[confidence[order][:-1] > confidence[order][1:], True]
    choices = np.flatnonzero(last & (lower >= .95))
    if not len(choices):
        return {"threshold": None, "test_accepted": 0}
    chosen = choices[-1]
    threshold = float(confidence[order][chosen])
    mask = test.max(axis=1) >= threshold
    pred = test.argmax(1)+1
    return {"threshold": threshold, "validation_accepted": int(n[chosen]),
        "test_accepted": int(mask.sum()), "test_coverage": float(mask.mean()),
        "test_deferred": int((~mask).sum()), "test_accepted_accuracy": float((pred[mask] == test_y[mask]).mean()) if mask.any() else None,
        "test_accepted_urgent_missed": int((mask & (test_y <= 2) & (pred > 2)).sum())}


def export_review(output, data, p):
    """Export validation cases only. Keep the answer key out of the reviewer file."""
    rng = np.random.default_rng(SEED)
    y = data[TARGET].to_numpy()
    pred = p.argmax(1)+1
    choices = []
    for a, b in PAIRS:
        for true, guessed in [(a, b), (b, a)]:
            pool = np.flatnonzero((y == true) & (pred == guessed))
            choices.extend(rng.choice(pool, min(20, len(pool)), replace=False).tolist())
    for level in [2, 3, 4]:
        pool = np.flatnonzero((y == level) & (pred == level))
        choices.extend(rng.choice(pool, min(12, len(pool)), replace=False).tolist())
    choices = rng.permutation(choices)
    ids = [f"R{i:03d}" for i in range(1, len(choices)+1)]
    records = data.iloc[choices][FEATURE_SETS["workflow"]].copy()
    records.insert(0, "review_id", ids)
    records.to_json(output / "blinded_cases.json", orient="records", indent=2)
    dump(output / "review_responses_template.json", [{"review_id": key, "esi": None,
         "insufficient_information": None, "reason": ""} for key in ids])
    dump(output / "coordinator_key.json", [{"review_id": key, "recorded_esi": int(y[i]),
         "model_esi": int(pred[i]), "encounter_id": str(data.iloc[i].encounter_id)} for key, i in zip(ids, choices)])
    (output / "REVIEW.md").write_text(
        "# Independent ESI review\n\n"
        f"This packet contains {len(ids)} de-identified validation encounters from Lampang. "
        "It oversamples model disagreements for error analysis. Use a separate copy of the response template for each of two independent clinicians. "
        "Use the supplied intake data to record ESI 1–5 when sufficient, or mark insufficient information and note what is missing. "
        "The coordinator holds the key until both reviews are complete. Reconcile disagreements with a separate reviewer. "
        "These sampled cases cannot estimate cohort-wide accuracy. Reserve a new cohort for evaluating any model trained on reviewed labels.\n\n"
        "Source and complaint-code definitions: https://www.preprints.org/manuscript/202408.0428/v1\n",
        encoding="utf-8")
    return len(ids)


def run(args):
    root = Path(__file__).resolve().parents[3] / "output/datasets"
    data, output = root / "lampang_native_v1", args.output_dir.resolve()
    if not output.is_relative_to(root) or output.exists():
        raise ValueError("Use a fresh research output directory")
    package_dir = str(args.package_dir.resolve())
    sys.path.insert(0, package_dir)
    profile = json.loads((data / "import_profile.json").read_text(encoding="utf-8"))
    train, validation = [read_partition(data, name, profile) for name in ("train", "validation")]
    folders = [root / name for name in ("lampang_models_v1", "lampang_refinement_v2", "lampang_tabicl_v3", "lampang_specialists_v4")]
    baseline = validation_inputs(*folders)[3]
    y = validation[TARGET].to_numpy()
    base_correct = int((baseline.argmax(1)+1 == y).sum())
    base_missed = int(((y <= 2) & (baseline.argmax(1)+1 > 2)).sum())
    active = active_hashes()
    output.mkdir(parents=True)
    dump(output / "protocol.json", {"partitions": profile["partitions"], "pairs": PAIRS, "specs": SPECS,
        "margins": MARGINS, "weights": WEIGHTS, "test_previously_reported": True,
        "selection": "Optimize validation exact accuracy per disjoint gate, then minimize urgent misses. Second policy caps urgent misses at baseline on validation."})
    review_rows = export_review(output, validation, baseline)
    print(f"[fit] {len(PAIRS)*len(SPECS)} boundary models, {review_rows} blinded review cases", flush=True)
    candidates = {pair: [] for pair in PAIRS}
    predictions = {}
    feature_best = {}
    with joblib.parallel_config(backend="loky", n_jobs=4, inner_max_num_threads=1):
        jobs = joblib.Parallel(return_as="generator_unordered")(
            joblib.delayed(fit_candidate)(pair, spec, train, validation, package_dir) for pair in PAIRS for spec in SPECS)
        for pair, spec, rounds, p in jobs:
            predictions[pair, spec] = p
            pair_rows = np.isin(y, pair)
            conditional_accuracy = float(np.mean(np.where(p[pair_rows] >= .5, pair[1], pair[0]) == y[pair_rows]))
            print(f"[validation] {pair} {spec}: {conditional_accuracy:.2%} conditional accuracy", flush=True)
            for margin in MARGINS:
                for weight in WEIGHTS:
                    changed, mask = correction(baseline, pair, p, weight, margin)
                    pred = changed.argmax(1)+1
                    row = {"pair": pair, "spec": spec, "rounds": rounds, "weight": weight, "margin": margin,
                        "correct_gain": int((pred == y).sum())-base_correct,
                        "urgent_misses_change": int(((y <= 2) & (pred > 2)).sum())-base_missed,
                        "conditional_validation_accuracy": conditional_accuracy,
                        "eligible": int(mask.sum())}
                    candidates[pair].append(row)

    def pick(rows):
        return max(rows, key=lambda r: (r["correct_gain"], -r["urgent_misses_change"], -r["eligible"], str(r["spec"])))

    policies = {"maximize_exact": [], "limit_urgent_misses": []}
    for pair, rows in candidates.items():
        for fields in FEATURE_SETS:
            feature_best[f"{pair[0]}_{pair[1]}_{fields}"] = pick([r for r in rows if r["spec"][:2] == ("xgb", fields) and r["spec"][2] == 3])
        best, cautious = pick(rows), pick([r for r in rows if r["urgent_misses_change"] <= 0] or [pick(rows)])
        for name, row in [("maximize_exact", best), ("limit_urgent_misses", cautious)]:
            if row["correct_gain"] > 0 and (name != "limit_urgent_misses" or row["urgent_misses_change"] <= 0):
                policies[name].append(row)
    selection = {"policies": policies, "matched_feature_comparison": feature_best,
        "validation_baseline": metrics(y, baseline), "validation_candidates": [row for rows in candidates.values() for row in rows]}
    frozen = output / "selection_before_test.json"
    dump(frozen, selection)
    print(f"[freeze] validation exact gains: {[(name, sum(r['correct_gain'] for r in rows)) for name, rows in policies.items()]}", flush=True)

    test = read_partition(data, "test", profile)
    with np.load(folders[2] / "test_probabilities.npz") as saved:
        reference = saved["candidate"]
    test_y = test[TARGET].to_numpy()
    models = {}
    output_p = {"baseline": reference}
    validation_p = {"baseline": baseline}
    # Keep the train-fitted heads used for validation gating, including their frozen rounds.
    for name, rows in policies.items():
        test_predictions, val_predictions = {}, {}
        for row in rows:
            pair, spec = row["pair"], row["spec"]
            key = pair, spec
            if key not in models:
                models[key] = BoundaryClassifier(pair, spec).fit(train, rounds=row["rounds"])
            test_predictions[pair] = models[key].predict(test)
            val_predictions[pair] = predictions[key]
        output_p[name] = combine(reference, rows, test_predictions)
        validation_p[name] = combine(baseline, rows, val_predictions)
    if active != active_hashes() or any(not np.isfinite(p).all() or (p < 0).any() or not np.allclose(p.sum(1), 1) for p in output_p.values()):
        raise AssertionError("Artifact or probability verification failed")
    report = {"test": {name: metrics(test_y, p) for name, p in output_p.items()},
        "confidence_review": {name: confidence_gate(validation_p[name], y, p, test_y) for name, p in output_p.items()},
        "selected": policies, "matched_feature_comparison": feature_best, "review_cases": review_rows,
        "test_previously_reported": True, "active_artifacts_verified": True}
    joblib.dump({"research_only": True, "target_name": TARGET, "models": models, "policies": policies,
                 "selection_sha256": digest(frozen), "base_recipe": str(folders[2] / "selection_before_test.json")},
                output / "candidate_recipe.joblib", compress=3)
    np.savez_compressed(output / "test_probabilities.npz", **output_p)
    dump(output / "results.json", report)
    for name, result in report["test"].items():
        print(f"[test] {name}: {result['accuracy']:.2%}, urgent misses {result['high_acuity_missed']}", flush=True)


if __name__ == "__main__":
    from .lampang_boundary import run

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--package-dir", type=Path, required=True)
    run(parser.parse_args())
