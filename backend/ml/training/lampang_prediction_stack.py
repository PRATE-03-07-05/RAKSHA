"""Compare fixed blends and cross-fitted stacks of prior Lampang predictions."""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from ..data.prepare_lampang import TARGET, digest
from .lampang_benchmark import dump, metrics, read_partition, scaled
from .lampang_models import apply_policy


NAMES = ["original", "neural", "boosting", "transformer", "specialists"]
CONTEXT = ["age", "spo2", "respiratory_rate", "temperature", "heart_rate", "pain_score", "gcs"]
FRACTIONS = [.2, .4, .6, .8]
REGULARIZATION = [.003, .03, .3]


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def probabilities(path, key="probabilities"):
    with np.load(path) as saved:
        return saved[key]


def validation_inputs(first, refined, transformer, specialists):
    old = load_json(first / "selection_before_test.json")
    v1 = old["selected_policy"]
    old_members = {name: probabilities(first / "selection_models" / f"{name}.npz") for name in v1["members"]}
    original = scaled(apply_policy(v1, old_members), old["temperature"])
    neural = probabilities(first / "selection_models/nn_large_relu.npz")
    boosted = load_json(refined / "selection_before_test.json")
    v2 = boosted["selected_policy"]
    members = {name: probabilities(refined / "candidates" / f"{name}.npz") for name in v2["members"]}
    boosting = scaled(apply_policy(v2, members), boosted["temperature"])
    v3 = load_json(transformer / "selection_before_test.json")["candidate"]
    v4 = load_json(specialists / "selection_before_test.json")["chosen"]
    attention = probabilities(transformer / f"validation_{v3['spec']['id']}.npz")
    specialist = probabilities(specialists / f"validation_{v4['index']}.npz")
    return [original, neural, boosting, v3["tabicl_weight"]*attention + (1-v3["tabicl_weight"])*boosting,
            v4["weight"]*specialist + (1-v4["weight"])*boosting]


def features(inputs, frame, include_context, medians):
    values = [np.log(np.maximum(p, 1e-9)) for p in inputs]
    if include_context:
        values.append(frame[CONTEXT].fillna(medians).to_numpy())
    return np.concatenate(values, axis=1)


def stack(C):
    return make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=1200, tol=1e-5))


def run(output):
    root = Path(__file__).resolve().parents[3] / "output/datasets"
    if not output.is_relative_to(root) or output.exists():
        raise ValueError("Use a fresh research output directory")
    data = root / "lampang_native_v1"
    first, refined, transformer, specialists = [root / name for name in (
        "lampang_models_v1", "lampang_refinement_v2", "lampang_tabicl_v3", "lampang_specialists_v4")]
    profile = load_json(data / "import_profile.json")
    validation = read_partition(data, "validation", profile)
    train = read_partition(data, "train", profile)
    medians = train[CONTEXT].median()
    inputs = validation_inputs(first, refined, transformer, specialists)
    y = validation[TARGET].to_numpy()
    output.mkdir(parents=True)
    dump(output / "protocol.json", {"inputs": NAMES, "context": CONTEXT, "blend_fractions": FRACTIONS,
         "stack_C": REGULARIZATION, "partitions": profile["partitions"], "test_previously_reported": True,
         "selection": "Validation exact accuracy, then macro-F1. Stack predictions use five grouped folds."})
    ranking = []
    for idx in [0, 1, 2, 4]:
        for w in FRACTIONS:
            p = w*inputs[idx]+(1-w)*inputs[3]
            ranking.append({"method": "blend", "model": idx, "weight": w, "validation": metrics(y, p)})
    folds = list(StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=20261112)
                 .split(validation, y, validation.input_group))
    for context in [False, True]:
        X = features(inputs, validation, context, medians)
        for C in REGULARIZATION:
            p = np.empty((len(validation), 5))
            for fit, hold in folds:
                p[hold] = stack(C).fit(X[fit], y[fit]).predict_proba(X[hold])
            ranking.append({"method": "stack", "context": context, "C": C, "validation": metrics(y, p)})
    ranking.sort(key=lambda r: (-r["validation"]["accuracy"], -r["validation"]["macro_f1"]))
    selected = ranking[0]
    frozen = output / "selection_before_test.json"
    dump(frozen, {"selected": selected, "ranking": ranking, "incumbent_validation": metrics(y, inputs[3])})
    print(f"[freeze] {selected['method']} at {selected['validation']['accuracy']:.2%} validation", flush=True)

    test = read_partition(data, "test", profile)
    test_inputs = [probabilities(folder / "test_probabilities.npz", key) for folder, key in (
        (first, "selected"), (first, "best_neural"), (refined, "refined"),
        (transformer, "candidate"), (specialists, "candidate"))]
    recipe = {"research_only": True, "target_name": TARGET, "inputs": NAMES, "selected": selected,
              "selection_sha256": digest(frozen)}
    if selected["method"] == "stack":
        X = features(inputs, validation, selected["context"], medians)
        X_test = features(test_inputs, test, selected["context"], medians)
        recipe["stack"] = stack(selected["C"]).fit(X, y)
        recipe["medians"] = medians
        p = recipe["stack"].predict_proba(X_test)
    else:
        w = selected["weight"]
        p = w*test_inputs[selected["model"]] + (1-w)*test_inputs[3]
    if p.shape != (len(test), 5) or not np.isfinite(p).all() or not np.allclose(p.sum(1), 1):
        raise ValueError("Invalid test probabilities")
    y_test = test[TARGET].to_numpy()
    oracle = np.any([candidate.argmax(1)+1 == y_test for candidate in [*test_inputs, p]], axis=0)
    result = {"candidate": metrics(y_test, p), "incumbent": metrics(y_test, test_inputs[3]),
              "oracle_choosing_among_existing_top_predictions": {"correct": int(oracle.sum()), "accuracy": float(oracle.mean())},
              "selected": selected, "test_previously_reported": True}
    joblib.dump(recipe, output / "candidate_recipe.joblib", compress=3)
    np.savez_compressed(output / "test_probabilities.npz", candidate=p, incumbent=test_inputs[3])
    dump(output / "results.json", result)
    print(f"[test] {result['candidate']['accuracy']:.2%}; incumbent {result['incumbent']['accuracy']:.2%}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    with threadpool_limits(limits=2):
        run(parser.parse_args().output_dir.resolve())
