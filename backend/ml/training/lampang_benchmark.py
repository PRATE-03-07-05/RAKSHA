"""Frozen Lampang ESI search, validation-only policy selection, one final test."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from math import ceil, sqrt
from pathlib import Path
import platform
import sys
import time
import warnings

import joblib
import numpy as np
import pandas as pd
import sklearn
from scipy.optimize import minimize_scalar
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score, log_loss, precision_recall_fscore_support
from threadpoolctl import threadpool_limits

from ..data.prepare_lampang import CLASSES, CORE, FEATURE_SETS, TARGET, digest
from .accuracy_optimization import active_hashes
from .lampang_models import LampangModel, LampangEnsemble, apply_policy, specifications


def dump(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")


def read_partition(folder, name, profile):
    path = folder / f"{name}.csv"
    if digest(path) != profile["partitions"][name]["sha256"]:
        raise ValueError("Partition checksum changed")
    data = pd.read_csv(path, dtype={"complaint_code": str, "input_group": str})
    if len(data) != profile["partitions"][name]["rows"] or set(data[TARGET]) != set(CLASSES):
        raise ValueError("Invalid frozen partition")
    return data


def metrics(y, p):
    y, p = np.asarray(y, dtype=int), np.asarray(p, dtype=float)
    p = p / p.sum(axis=1, keepdims=True)
    pred = np.asarray(CLASSES)[p.argmax(axis=1)]
    n, correct = len(y), int((y == pred).sum())
    acc = correct / n
    z = 1.959963984540054
    den = 1 + z*z/n
    center = (acc + z*z/(2*n)) / den
    spread = z * sqrt(acc*(1-acc)/n + z*z/(4*n*n)) / den
    precision, recall, fscore, support = precision_recall_fscore_support(y, pred, labels=CLASSES, zero_division=0)
    urgent = y <= 2
    confidence = p.max(axis=1)
    calibration = 0.
    for lo, hi in zip(np.linspace(0, 1, 11)[:-1], np.linspace(0, 1, 11)[1:]):
        mask = (confidence >= lo) & (confidence < hi if hi < 1 else confidence <= hi)
        if mask.any():
            calibration += mask.mean() * abs((pred[mask] == y[mask]).mean() - confidence[mask].mean())
    return {"rows": n, "correct": correct, "accuracy": acc, "accuracy_wilson_95": [center-spread, center+spread],
        "interval_caution": "Encounter-level descriptive interval; no patient identifiers for cluster adjustment",
        "macro_f1": float(f1_score(y, pred, labels=CLASSES, average="macro", zero_division=0)),
        "balanced_accuracy": float(balanced_accuracy_score(y, pred)),
        "high_acuity_recall": float(np.mean(pred[urgent] <= 2)),
        "high_acuity_missed": int(np.sum(pred[urgent] > 2)), "high_acuity_cases": int(urgent.sum()),
        "undertriage_rate": float(np.mean(pred > y)), "overtriage_rate": float(np.mean(pred < y)),
        "within_one_level_accuracy": float(np.mean(abs(pred-y) <= 1)),
        "log_loss": float(log_loss(y, p, labels=CLASSES)),
        "brier_multiclass": float(np.mean(np.sum((p-np.eye(5)[y-1])**2, axis=1))),
        "ece_10_bins": float(calibration), "confusion_matrix": confusion_matrix(y, pred, labels=CLASSES).tolist(),
        "per_class": {str(c): {"precision": float(precision[i]), "recall": float(recall[i]),
            "f1": float(fscore[i]), "support": int(support[i])} for i, c in enumerate(CLASSES)}}


def worker(spec, input_dir, output_dir, package_dir, seed):
    if package_dir:
        sys.path.insert(0, package_dir)
    folder, output = Path(input_dir), Path(output_dir)
    result_path = output / f"{spec['id']}.json"
    model_path = output / f"{spec['id']}.joblib"
    pred_path = output / f"{spec['id']}.npz"
    if result_path.exists() and model_path.exists() and pred_path.exists():
        return json.loads(result_path.read_text(encoding="utf-8"))
    profile = json.loads((folder / "import_profile.json").read_text(encoding="utf-8"))
    training = read_partition(folder, "train", profile)
    validation = read_partition(folder, "validation", profile)
    names = FEATURE_SETS[spec["fields"]]
    try:
        with warnings.catch_warnings(record=True) as caught, threadpool_limits(limits=1):
            warnings.simplefilter("always")
            model = LampangModel(spec, seed).fit(training[names], training[TARGET],
                validation=(validation[names], validation[TARGET]))
            p = model.predict_proba(validation[names])
        result = {"id": spec["id"], "spec": spec, "validation_metrics": metrics(validation[TARGET], p),
            "training": model.details_, "warnings": sorted(set(str(w.message) for w in caught)), "status": "success"}
        joblib.dump(model, model_path, compress=3)
        np.savez_compressed(pred_path, probabilities=p)
        dump(result_path, result)
    except Exception as exc:
        result = {"id": spec["id"], "spec": spec, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        dump(result_path, result)
    return result


def rank_key(row):
    m = row["validation_metrics"]
    return (-m["accuracy"], -m["macro_f1"], -m["high_acuity_recall"], row["policy"]["id"])


def policies(base_results, probabilities, y):
    successful = [row for row in base_results if row["status"] == "success"]
    candidates = [{"id": row["id"], "members": [row["id"]], "weights": [1.]} for row in successful]
    ordered = sorted(successful, key=lambda r: (-r["validation_metrics"]["accuracy"], -r["validation_metrics"]["macro_f1"], r["id"]))
    tree = [r["id"] for r in ordered if r["spec"]["family"] in {"xgb", "lgb", "extra", "forest"}]
    neural = [r["id"] for r in ordered if r["spec"]["family"] == "neural"]
    # Membership is selected on validation; deterministic grids were declared before training.
    for number in [2, 3, 5]:
        members = tree[:number]
        if len(members) == number:
            candidates.append({"id": f"top_{number}_trees", "members": members, "weights": [1/number]*number})
    if len(tree) >= 2:
        for w in [.25, .5, .75]:
            candidates.append({"id": f"tree_pair_{w}", "members": tree[:2], "weights": [w, 1-w]})
    if tree and neural:
        for w in [.1, .2, .35, .5]:
            candidates.append({"id": f"tree_neural_{w}", "members": [tree[0], neural[0]], "weights": [1-w, w]})
        if len(tree) >= 3:
            candidates.append({"id": "three_trees_neural", "members": tree[:3]+neural[:1], "weights": [.3,.3,.3,.1]})
    scored = [{"policy": p, "validation_metrics": metrics(y, apply_policy(p, probabilities))} for p in candidates]
    # Class probability offsets selected only on validation, bounded and predeclared.
    for row in sorted(scored, key=rank_key)[:3]:
        policy = dict(row["policy"])
        base = apply_policy(policy, probabilities)
        biases = np.zeros(5)
        baseline = float(np.mean(base.argmax(axis=1)+1 == y))
        for _ in range(2):
            for c in range(5):
                best_bias, best_score = biases[c], baseline
                for value in [-.4, -.2, 0., .2, .4]:
                    trial = biases.copy(); trial[c] = value
                    acc = float(np.mean((base*np.exp(trial)).argmax(axis=1)+1 == y))
                    if acc > best_score:
                        best_bias, best_score = value, acc
                biases[c], baseline = best_bias, best_score
        policy.update(id=policy["id"]+"_offsets", class_multipliers=np.exp(biases).tolist())
        scored.append({"policy": policy, "validation_metrics": metrics(y, apply_policy(policy, probabilities))})
    return sorted(scored, key=rank_key)


def scaled(p, temperature):
    logits = np.log(np.maximum(p, 1e-12)) / temperature
    logits -= logits.max(axis=1, keepdims=True)
    p = np.exp(logits)
    return p / p.sum(axis=1, keepdims=True)


def run(args):
    folder, output = args.input_dir.resolve(), args.output_dir.resolve()
    root = Path(__file__).resolve().parents[3]
    if not output.is_relative_to(root / "output/datasets") or not 1 <= args.jobs <= 3:
        raise ValueError("Use a research output subdirectory and one to three workers")
    if args.package_dir:
        sys.path.insert(0, str(args.package_dir.resolve()))
    import xgboost, lightgbm
    if (output / "results.json").exists():
        raise ValueError("Final test already evaluated; preserve this completed run")
    output.mkdir(parents=True, exist_ok=True)
    (output / "selection_models").mkdir(exist_ok=True)
    profile = json.loads((folder / "import_profile.json").read_text(encoding="utf-8"))
    if profile["target"] != TARGET:
        raise ValueError("Wrong dataset target")
    specs = specifications()
    before = active_hashes()
    protocol_path = output / "protocol_before_training.json"
    protocol = {"created_utc": datetime.now(timezone.utc).isoformat(), "user_facing_date": "2026-11-11",
        "target": TARGET, "label_scale": "ESI", "data_profile": profile, "specs": specs, "seed": args.seed,
        "selection_objective": "Validation exact accuracy; ties macro-F1 then high-acuity recall",
        "ensemble_search": "Top 2/3/5 trees; top pair weights .25/.5/.75; best neural fraction .1/.2/.35/.5; top3 trees+neural .3/.3/.3/.1",
        "offset_search": "Top three validation policies; two coordinate passes; log-multipliers in [-.4,-.2,0,.2,.4]",
        "calibration": "One positive temperature minimizing validation log loss, bounded [.5,3]; cannot change argmax",
        "final_test_comparisons": "Frozen winner, validation-best neural, validation-best core model and majority baseline",
        "all_eligible_test_rows_scored": True, "confidence_filtering": False,
        "test_previously_used_for_model_selection": False, "active_artifacts_before": before,
        "runtime": {"python": platform.python_version(), "sklearn": sklearn.__version__, "numpy": np.__version__,
                    "xgboost": xgboost.__version__, "lightgbm": lightgbm.__version__}}
    if protocol_path.exists():
        old = json.loads(protocol_path.read_text(encoding="utf-8"))
        if old["specs"] != specs or old["seed"] != args.seed or old["data_profile"] != profile:
            raise ValueError("Cannot change a frozen experiment while resuming")
        protocol = old
    else:
        dump(protocol_path, protocol)
    print(f"[protocol] {len(specs)} models; final test will remain unused until policy freeze", flush=True)
    package_dir = str(args.package_dir.resolve()) if args.package_dir else None
    with joblib.parallel_config(backend="loky", n_jobs=args.jobs, inner_max_num_threads=1):
        stream = joblib.Parallel(return_as="generator_unordered")(
            joblib.delayed(worker)(spec, str(folder), str(output / "selection_models"), package_dir, args.seed) for spec in specs)
        trials = []
        for result in stream:
            trials.append(result)
            message = (f"accuracy={result['validation_metrics']['accuracy']:.4f}, macroF1={result['validation_metrics']['macro_f1']:.4f}, "
                       f"time={result['training']['fit_seconds']:.1f}s" if result["status"] == "success" else result["error"])
            print(f"[validation {len(trials)}/{len(specs)}] {result['id']}: {message}", flush=True)
            dump(output / "validation_trials.json", trials)
    success = [r for r in trials if r["status"] == "success"]
    if len(success) != len(specs):
        raise RuntimeError("Resolve failed candidates before freezing selection or opening final test")
    validation = read_partition(folder, "validation", profile)
    probabilities = {r["id"]: np.load(output / "selection_models" / f"{r['id']}.npz")["probabilities"] for r in success}
    ranking = policies(success, probabilities, validation[TARGET].to_numpy())
    best = ranking[0]["policy"]
    bases = sorted(success, key=lambda r: (-r["validation_metrics"]["accuracy"], -r["validation_metrics"]["macro_f1"], r["id"]))
    best_neural = next(r["id"] for r in bases if r["spec"]["family"] == "neural")
    best_core = next(r["id"] for r in bases if r["spec"]["fields"] == "core")
    val_p = apply_policy(best, probabilities)
    temperature = float(minimize_scalar(lambda t: log_loss(validation[TARGET], scaled(val_p, t), labels=CLASSES),
        bounds=(.5, 3.), method="bounded").x)
    selection = {"frozen_utc": datetime.now(timezone.utc).isoformat(), "selected_policy": best,
        "selected_neural_id": best_neural, "selected_core_id": best_core, "temperature": temperature,
        "ranking": ranking, "validation_calibrated_metrics": metrics(validation[TARGET], scaled(val_p, temperature)),
        "protocol_sha256": digest(protocol_path)}
    dump(output / "selection_before_test.json", selection)
    print(f"[freeze] selected={best['id']}; validation accuracy={ranking[0]['validation_metrics']['accuracy']:.4f}; neural={best_neural}; core={best_core}", flush=True)
    training = read_partition(folder, "train", profile)
    development = pd.concat([training, validation], ignore_index=True)
    refits = {}
    used = set(best["members"]) | {best_neural, best_core}
    for ident in sorted(used):
        trial = next(r for r in success if r["id"] == ident)
        spec = trial["spec"]
        print(f"[refit] {ident} on {len(development)} development rows", flush=True)
        model = LampangModel(spec, args.seed).fit(development[FEATURE_SETS[spec["fields"]]], development[TARGET],
            fixed_iterations=trial["training"]["iterations"])
        refits[ident] = model
        joblib.dump(model, output / f"refit_{ident}.joblib", compress=3)
    # Final partition is read only after policy and hyperparameters are frozen.
    test = read_partition(folder, "test", profile)
    assert not set(test.input_group) & set(development.input_group)
    test_prob = {ident: model.predict_proba(test[FEATURE_SETS[model.spec["fields"]]]) for ident, model in refits.items()}
    uncalibrated = apply_policy(best, test_prob)
    p = scaled(uncalibrated, temperature)
    majority_class = int(development[TARGET].mode().iloc[0])
    majority_p = np.full((len(test), 5), 1e-12); majority_p[:, majority_class-1] = 1.
    scores = {"selected": metrics(test[TARGET], p), "best_neural": metrics(test[TARGET], test_prob[best_neural]),
              "best_core": metrics(test[TARGET], test_prob[best_core]), "majority": metrics(test[TARGET], majority_p)}
    artifact = {"pipeline": LampangEnsemble({k: refits[k] for k in best["members"]}, best, temperature),
        "target_name": TARGET, "label_scale": "ESI", "schema_version": "lampang-native-esi-v1",
        "research_only": True, "feature_names": FEATURE_SETS["workflow"], "classes": CLASSES,
        "selected_policy": best, "temperature": temperature, "sklearn_version": sklearn.__version__,
        "data_sha256": profile["native_csv_sha256"], "selection_sha256": digest(output / "selection_before_test.json")}
    artifact_path = output / "selected_esi_research.joblib"
    joblib.dump(artifact, artifact_path, compress=3)
    reloaded = joblib.load(artifact_path)["pipeline"].predict_proba(test[FEATURE_SETS["workflow"]])
    if not np.array_equal(reloaded, p):
        raise AssertionError("Reloaded artifact probabilities changed")
    np.savez_compressed(output / "test_probabilities.npz", actual=test[TARGET].to_numpy(),
        encounter_ids=test.encounter_id.to_numpy(dtype=str), selected=p, best_neural=test_prob[best_neural], best_core=test_prob[best_core])
    # Descriptive error analysis; never feeds back into selection.
    subgroup = {}
    for col in ["sex", "shift"]:
        subgroup[col] = {str(v): metrics(test.loc[test[col].eq(v), TARGET], p[test[col].eq(v).to_numpy()])
                         for v in sorted(test[col].unique())}
    after = active_hashes()
    if before != after:
        raise AssertionError("Production model or canonical KTAS changed")
    result = {"protocol": protocol, "selection": selection, "validation_trials": trials,
        "test_metrics": scores, "test_uncalibrated_metrics": metrics(test[TARGET], uncalibrated),
        "subgroups_descriptive_only": subgroup, "best_neural_id": best_neural, "best_core_id": best_core,
        "refit_audit": {key: model.details_ for key, model in refits.items()},
        "target_95_required_correct": ceil(.95*len(test)), "target_95_met": scores["selected"]["accuracy"] >= .95,
        "test_predictor_group_overlap_with_development": 0, "checkpoint_probabilities_bitwise_equal": True,
        "artifact_sha256": digest(artifact_path), "active_artifacts_after": after, "active_artifacts_unchanged": True,
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "interpretation": "Native routine ESI internal encounter evaluation; not KTAS accuracy, patient-independent clinical validation or deployment authorization."}
    dump(output / "results.json", result)
    for name, m in scores.items():
        print(f"[FINAL TEST] {name}: accuracy={m['accuracy']:.6f}, macroF1={m['macro_f1']:.6f}, high_acuity_recall={m['high_acuity_recall']:.6f}", flush=True)
    print(f"[complete] 95-percent target met={result['target_95_met']}; active artifacts unchanged", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("../output/datasets/lampang_native_v1"))
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/lampang_models_v1"))
    parser.add_argument("--package-dir", type=Path)
    parser.add_argument("--seed", type=int, default=20261111)
    parser.add_argument("--jobs", type=int, default=3)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
