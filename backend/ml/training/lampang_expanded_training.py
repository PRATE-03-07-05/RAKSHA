"""Use additional labeled Lampang records to predict the frozen age-16+ cohort."""
import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold

from ..data.prepare_lampang import FEATURE_SETS, SOURCE_SHA256, TARGET, digest, normalize
from .accuracy_optimization import active_hashes
from .lampang_benchmark import dump, metrics, read_partition, scaled
from .lampang_models import apply_policy
from .lampang_refined_models import LampangRefinedBooster, specifications


FIELDS = FEATURE_SETS["workflow"]
SEED = 20261112
WEIGHTS = [.15, .35, .65, 1.]
STACK_PENALTIES = [.003, .03, .3]


def fit_model(trial, training, validation, package_dir, rounds=None):
    if package_dir not in sys.path:
        sys.path.insert(0, package_dir)
    model = LampangRefinedBooster(trial["spec"], SEED)
    weights = np.where(training.age.to_numpy() < 16, trial["younger_weight"], 1.)
    held = (validation[FIELDS], validation[TARGET]) if validation is not None else None
    return model.fit(training[FIELDS], training[TARGET], validation=held, fixed_iterations=rounds,
                     sample_weight=weights)


def fit_validation(trial, training, validation, package_dir):
    model = fit_model(trial, training, validation, package_dir)
    p = model.predict_proba(validation[FIELDS])
    return trial["id"], model.iterations_, p


def stack_features(probabilities):
    return np.concatenate([np.log(np.maximum(p, 1e-9)) for p in probabilities], axis=1)


def refit_predict(trial, development, test, package_dir, rounds):
    model = fit_model(trial, development, None, package_dir, rounds)
    return model, model.predict_proba(test[FIELDS])


def run(args):
    root = Path(__file__).resolve().parents[3]
    folder = root / "output/datasets"
    data = folder / "lampang_native_v1"
    v2, v3 = folder / "lampang_refinement_v2", folder / "lampang_tabicl_v3"
    output = args.output_dir.resolve()
    package_dir = str(args.package_dir.resolve())
    if not output.is_relative_to(folder) or output.exists():
        raise ValueError("Use a fresh research output directory")
    source = folder / "lampang_triage_2024/DatasetPredictTriage.xlsx"
    if digest(source) != SOURCE_SHA256:
        raise ValueError("Original Lampang workbook checksum changed")
    sys.path.insert(0, package_dir)
    profile = json.loads((data / "import_profile.json").read_text())
    train, validation = [read_partition(data, name, profile) for name in ("train", "validation")]
    intake, _ = normalize(pd.read_excel(source), minimum_age=0)
    younger = intake[intake.age.lt(16)]
    training = pd.concat([train, younger], ignore_index=True)
    if set(training.input_group) & set(validation.input_group) or training.encounter_id.duplicated().any():
        raise ValueError("Expanded training must be disjoint from validation")
    specs = {s["id"]: s for s in specifications()}
    trials = [{"id": f"{name}_younger_{w}", "spec": specs[name], "younger_weight": w}
              for name in ("xgb_leaves31", "cat_d6_onehot") for w in (.35, 1.)]
    artifacts = active_hashes()
    output.mkdir(parents=True)
    dump(output / "protocol.json", {"source_sha256": SOURCE_SHA256, "partitions": profile["partitions"],
         "younger_training_rows": len(younger), "trials": trials, "blend_weights": WEIGHTS,
         "stack_regularization_C": STACK_PENALTIES, "stack_folds": 5,
         "objective": "Validation exact accuracy, then macro-F1", "seed": SEED,
         "test_previously_reported": True, "active_artifacts": artifacts})

    print(f"[fit] {len(trials)} trials with {len(younger):,} additional training records", flush=True)
    base = json.loads((v2 / "selection_before_test.json").read_text())
    base_policy = base["selected_policy"]
    members = {}
    for name in base_policy["members"]:
        with np.load(v2 / "candidates" / f"{name}.npz") as saved:
            members[name] = saved["probabilities"]
    base_p = scaled(apply_policy(base_policy, members), base["temperature"])
    prior = json.loads((v3 / "selection_before_test.json").read_text())["candidate"]
    prior_weight = prior["tabicl_weight"]
    with np.load(v3 / f"validation_{prior['spec']['id']}.npz") as saved:
        previous_val = (1-prior_weight)*base_p + prior_weight*saved["probabilities"]

    y = validation[TARGET].to_numpy()
    rounds, val_predictions, ranking = {}, {}, []
    with joblib.parallel_config(backend="loky", n_jobs=4, inner_max_num_threads=1):
        jobs = joblib.Parallel(return_as="generator_unordered")(
            joblib.delayed(fit_validation)(trial, training, validation, package_dir) for trial in trials)
        for name, iterations, p in jobs:
            rounds[name], val_predictions[name] = iterations, p
            for w in WEIGHTS:
                ranking.append({"method": "blend", "trial": name, "weight": w,
                    "validation": metrics(y, w*p + (1-w)*previous_val)})
            print(f"[validation] {name}: {ranking[-1]['validation']['accuracy']:.2%}", flush=True)

    order = [trial["id"] for trial in trials]
    X = stack_features([previous_val, *(val_predictions[name] for name in order)])
    split = list(StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
                 .split(X, y, validation.input_group))
    for strength in STACK_PENALTIES:
        p = np.zeros((len(validation), 5))
        for fit, hold in split:
            model = LogisticRegression(C=strength, max_iter=600).fit(X[fit], y[fit])
            p[hold] = model.predict_proba(X[hold])
        ranking.append({"method": "stack", "C": strength, "validation": metrics(y, p)})
    ranking.sort(key=lambda row: (-row["validation"]["accuracy"], -row["validation"]["macro_f1"]))
    winner = ranking[0]
    selection = {"selected": winner, "iterations": rounds, "ranking": ranking,
                 "incumbent_validation": metrics(y, previous_val), "trial_order": order}
    dump(output / "selection_before_test.json", selection)
    print(f"[freeze] {winner['method']}: {winner['validation']['accuracy']:.2%} validation", flush=True)

    development = pd.concat([training, validation], ignore_index=True)
    test = read_partition(data, "test", profile)
    if set(development.input_group) & set(test.input_group) or set(development.encounter_id) & set(test.encounter_id):
        raise ValueError("Expanded development rows overlap the adult test set")
    with np.load(v3 / "test_probabilities.npz") as saved:
        previous_test = saved["candidate"]
    chosen_trials = [t for t in trials if winner["method"] == "stack" or t["id"] == winner["trial"]]
    print(f"[refit] {len(chosen_trials)} models on {len(development):,} records", flush=True)
    with joblib.parallel_config(backend="loky", n_jobs=len(chosen_trials), inner_max_num_threads=1):
        fitted = joblib.Parallel()(joblib.delayed(refit_predict)(trial, development, test, package_dir, rounds[trial["id"]])
                                   for trial in chosen_trials)
    meta = None
    if winner["method"] == "stack":
        meta = LogisticRegression(C=winner["C"], max_iter=600).fit(X, y)
        p = meta.predict_proba(stack_features([previous_test, *(pred for _, pred in fitted)]))
    else:
        w = winner["weight"]
        p = w*fitted[0][1] + (1-w)*previous_test
    if active_hashes() != artifacts or not np.isfinite(p).all() or not np.allclose(p.sum(1), 1):
        raise AssertionError("Model artifacts or prediction probabilities failed verification")
    joblib.dump({"target_name": TARGET, "research_only": True, "incumbent_recipe": str(v3 / "selection_before_test.json"),
                 "models": {t["id"]: model for t, (model, _) in zip(chosen_trials, fitted)},
                 "meta_model": meta, "selection": winner}, output / "candidate_recipe.joblib", compress=3)
    np.savez_compressed(output / "test_probabilities.npz", candidate=p, incumbent=previous_test)
    result = {"candidate": metrics(test[TARGET], p), "incumbent": metrics(test[TARGET], previous_test),
              "selection": selection, "younger_training_rows": len(younger), "test_previously_reported": True}
    dump(output / "results.json", result)
    print(f"[test] candidate {result['candidate']['accuracy']:.2%}, incumbent {result['incumbent']['accuracy']:.2%}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--package-dir", type=Path, required=True)
    run(parser.parse_args())
