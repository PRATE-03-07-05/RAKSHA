"""Compare new Lampang ESI models against the frozen first benchmark."""
import argparse
import json
import sys
from itertools import combinations
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from scipy.optimize import minimize_scalar
from scipy.stats import binomtest
from sklearn.metrics import log_loss
from threadpoolctl import threadpool_limits

from ..data.prepare_lampang import CLASSES, FEATURE_SETS, TARGET, digest
from .accuracy_optimization import active_hashes
from .lampang_benchmark import dump, metrics, rank_key, read_partition, scaled
from .lampang_models import LampangEnsemble, apply_policy
from .lampang_refined_models import LampangRefinedBooster, specifications


FIELDS = FEATURE_SETS["workflow"]
SEED = 20261112


def fit_candidate(spec, training, validation, output, package_dir):
    if package_dir and package_dir not in sys.path:
        sys.path.insert(0, package_dir)
    ident = spec["id"]
    summary = output / f"{ident}.json"
    prediction = output / f"{ident}.npz"
    if summary.exists() and prediction.exists():
        return json.loads(summary.read_text(encoding="utf-8"))
    with threadpool_limits(limits=1, user_api="blas"):
        model = LampangRefinedBooster(spec, SEED).fit(training[FIELDS], training[TARGET],
            validation=(validation[FIELDS], validation[TARGET]))
        p = model.predict_proba(validation[FIELDS])
    row = {"id": ident, "spec": spec, "iterations": model.iterations_,
           "validation_metrics": metrics(validation[TARGET], p)}
    np.savez_compressed(prediction, probabilities=p)
    dump(summary, row)
    return row


def select(y, probabilities, incumbent):
    def score(policy):
        return {"policy": policy, "validation_metrics": metrics(y, apply_policy(policy, probabilities))}

    def policy(ident, members, weights):
        return {"id": ident, "members": members, "weights": weights}

    singles = sorted([score(policy(key, [key], [1.])) for key in probabilities], key=rank_key)
    top = [row["policy"]["id"] for row in singles[:8]]
    candidates = [*singles, score(incumbent)]
    for a, b in combinations(top, 2):
        for w in [.25, .5, .75]:
            candidates.append(score(policy(f"{a}+{b}@{w}", [a, b], [w, 1-w])))
    for k in [3, 5, 8]:
        candidates.append(score(policy(f"top_{k}", top[:k], [1/k]*k)))
    # Include complementary ordered and categorical models even if their individual
    # accuracy puts them outside the top eight.
    ordered = next(row["policy"]["id"] for row in singles if row["policy"]["id"].startswith("ordered_"))
    cat = next(row["policy"]["id"] for row in singles if row["policy"]["id"].startswith("cat_"))
    for model in [ordered, cat]:
        for w in [.1, .2, .35, .5]:
            weights = [p * (1-w) for p in incumbent["weights"]]
            candidates.append(score(policy(f"v1_blend_{model}@{w}", [*incumbent["members"], model], [*weights, w])))

    for row in sorted(candidates, key=rank_key)[:8]:
        adjusted = dict(row["policy"])
        base = apply_policy(adjusted, probabilities)
        offsets = np.zeros(5)
        best_score = int((base.argmax(1) + 1 == y).sum())
        for _ in range(2):
            for j in range(5):
                best_value = offsets[j]
                for value in [-.4, -.2, 0., .2, .4, .6]:
                    trial = offsets.copy()
                    trial[j] = value
                    correct = int(((base*np.exp(trial)).argmax(1) + 1 == y).sum())
                    if correct > best_score:
                        best_value, best_score = value, correct
                offsets[j] = best_value
        multipliers = np.asarray(adjusted.get("class_multipliers", [1.]*5)) * np.exp(offsets)
        adjusted.update(id=adjusted["id"]+"_retuned", class_multipliers=multipliers.tolist())
        candidates.append(score(adjusted))
    return sorted(candidates, key=rank_key)


def run(args):
    folder, baseline, output = args.input_dir.resolve(), args.baseline_dir.resolve(), args.output_dir.resolve()
    root = Path(__file__).resolve().parents[3]
    if not output.is_relative_to(root / "output/datasets") or output in {folder, baseline} or not 1 <= args.jobs <= 4:
        raise ValueError("Use a separate research output directory and one to four workers")
    if (output / "results.json").exists():
        raise ValueError("The completed run is preserved")
    package_dir = str(args.package_dir.resolve()) if args.package_dir else None
    if package_dir:
        sys.path.insert(0, package_dir)
    import catboost
    import xgboost

    profile = json.loads((folder / "import_profile.json").read_text(encoding="utf-8"))
    incumbent = joblib.load(baseline / "selected_esi_research.joblib")
    if incumbent["data_sha256"] != profile["native_csv_sha256"] or incumbent["target_name"] != TARGET:
        raise ValueError("First benchmark uses a different source or target")
    specs = specifications()
    selection_dir = output / "candidates"
    selection_dir.mkdir(parents=True, exist_ok=True)
    protocol_path = output / "protocol.json"
    protocol = {"seed": SEED, "specifications": specs, "partitions": profile["partitions"],
                "baseline_artifact_sha256": digest(baseline / "selected_esi_research.joblib"),
                "objective": "Validation exact accuracy, then macro-F1, then high-acuity recall",
                "search": "Singles, incumbent, top-eight pair blends, equal-weight top-k, incumbent plus CatBoost or ordered model, bounded class offsets",
                "test_previously_reported": True, "test_used_for_this_run_selection": False,
                "active_artifacts": active_hashes(), "versions": {"catboost": catboost.__version__,
                "xgboost": xgboost.__version__, "sklearn": sklearn.__version__}}
    if protocol_path.exists():
        if json.loads(protocol_path.read_text(encoding="utf-8")) != protocol:
            raise ValueError("Experiment protocol changed; use a new directory")
    else:
        dump(protocol_path, protocol)
    training = read_partition(folder, "train", profile)
    validation = read_partition(folder, "validation", profile)
    if set(training.input_group) & set(validation.input_group):
        raise ValueError("Training and validation groups overlap")
    print(f"[fit] {len(specs)} additional models on {len(training):,} rows", flush=True)
    rows = {}
    with joblib.parallel_config(backend="loky", n_jobs=args.jobs, inner_max_num_threads=1):
        tasks = joblib.Parallel(return_as="generator_unordered")(
            joblib.delayed(fit_candidate)(spec, training, validation, selection_dir, package_dir) for spec in specs)
        for row in tasks:
            rows[row["id"]] = row
            m = row["validation_metrics"]
            print(f"[validation] {row['id']}: {m['accuracy']:.2%}, macro-F1 {m['macro_f1']:.4f}, "
                  f"ESI-5 recall {m['per_class']['5']['recall']:.2%}", flush=True)

    old_policy = incumbent["selected_policy"]
    probabilities = {}
    for model in old_policy["members"]:
        with np.load(baseline / "selection_models" / f"{model}.npz") as saved:
            probabilities[model] = saved["probabilities"]
    for spec in specs:
        with np.load(selection_dir / f"{spec['id']}.npz") as saved:
            probabilities[spec["id"]] = saved["probabilities"]
    y = validation[TARGET].to_numpy()
    selection_path = output / "selection_before_test.json"
    if selection_path.exists():
        selection = json.loads(selection_path.read_text(encoding="utf-8"))
        if selection["candidates"] != rows:
            raise ValueError("Validation candidates changed after selection")
    else:
        ranking = select(y, probabilities, old_policy)
        p = apply_policy(ranking[0]["policy"], probabilities)
        temperature = float(minimize_scalar(lambda t: log_loss(y, scaled(p, t), labels=CLASSES),
            bounds=(.5, 3.), method="bounded").x)
        selection = {"selected_policy": ranking[0]["policy"], "temperature": temperature,
                     "ranked_policies": ranking, "baseline_validation": metrics(y, apply_policy(old_policy, probabilities)),
                     "candidates": rows}
        dump(selection_path, selection)
    best, temperature = selection["selected_policy"], selection["temperature"]
    ranking, old_val = selection["ranked_policies"], selection["baseline_validation"]
    print(f"[freeze] {best['id']}: {ranking[0]['validation_metrics']['accuracy']:.2%} validation; "
          f"incumbent {old_val['accuracy']:.2%}", flush=True)

    development = pd.concat([training, validation], ignore_index=True)
    checkpoint = output / "selected_esi_research.joblib"
    selection_sha = digest(selection_path)
    if checkpoint.exists():
        artifact = joblib.load(checkpoint)
        if artifact["selection_sha256"] != selection_sha:
            raise ValueError("Saved checkpoint does not match the frozen selection")
        ensemble = artifact["pipeline"]
    else:
        models = {}
        for name in best["members"]:
            if name in rows:
                row = rows[name]
                print(f"[refit] {name} on {len(development):,} rows", flush=True)
                models[name] = LampangRefinedBooster(row["spec"], SEED).fit(development[FIELDS], development[TARGET],
                    fixed_iterations=row["iterations"])
            else:
                models[name] = incumbent["pipeline"].models[name]
        ensemble = LampangEnsemble(models, best, temperature)
        artifact = {**incumbent, "pipeline": ensemble, "temperature": temperature, "selected_policy": best,
                    "selection_sha256": selection_sha}
        pending = checkpoint.with_suffix(".tmp")
        joblib.dump(artifact, pending, compress=3)
        pending.replace(checkpoint)

    test = read_partition(folder, "test", profile)
    if set(development.input_group) & set(test.input_group):
        raise ValueError("Development and test groups overlap")
    original_p = incumbent["pipeline"].predict_proba(test[FIELDS])
    refined_p = ensemble.predict_proba(test[FIELDS])
    reloaded_p = joblib.load(checkpoint)["pipeline"].predict_proba(test[FIELDS])
    if not np.array_equal(reloaded_p, refined_p) or active_hashes() != protocol["active_artifacts"]:
        raise AssertionError("Reload prediction mismatch or active artifacts changed")
    original_ok = original_p.argmax(1) + 1 == test[TARGET].to_numpy()
    refined_ok = refined_p.argmax(1) + 1 == test[TARGET].to_numpy()
    gained = int((~original_ok & refined_ok).sum())
    lost = int((original_ok & ~refined_ok).sum())
    results = {"selected_policy": best, "temperature": temperature, "validation_policies": len(ranking),
               "validation_original": old_val, "validation_refined": ranking[0]["validation_metrics"],
               "test_original": metrics(test[TARGET], original_p), "test_refined": metrics(test[TARGET], refined_p),
               "paired_changes": {"gained": gained, "lost": lost,
                   "mcnemar_exact_p_descriptive": binomtest(gained, gained + lost).pvalue if gained + lost else 1.},
               "test_previously_reported": True, "research_only": True, "active_artifacts_verified": True,
               "checkpoint_sha256": digest(checkpoint)}
    np.savez_compressed(output / "test_probabilities.npz", original=original_p, refined=refined_p)
    dump(output / "results.json", results)
    print(f"[test] {results['test_original']['accuracy']:.2%} -> {results['test_refined']['accuracy']:.2%}; "
          f"{gained} gains / {lost} losses", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("../output/datasets/lampang_native_v1"))
    parser.add_argument("--baseline-dir", type=Path, default=Path("../output/datasets/lampang_models_v1"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--package-dir", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
