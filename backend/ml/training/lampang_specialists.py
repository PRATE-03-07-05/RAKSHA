"""Validation-selected residual specialists for native Lampang ESI prediction."""
import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from ..data.prepare_lampang import FEATURE_SETS, TARGET, digest
from .accuracy_optimization import active_hashes
from .lampang_benchmark import dump, metrics, read_partition, scaled
from .lampang_models import LampangEnsemble, apply_policy, preprocessor, reviewed


FIELDS = FEATURE_SETS["workflow"]
SPECS = [
    {"groups": [], "depth": 2},
    {"groups": ["complaint_code"], "depth": 2},
    {"groups": ["complaint_code"], "depth": 3},
    {"groups": ["transport"], "depth": 2},
    {"groups": ["complaint_code", "transport"], "depth": 2},
]


class ResidualSpecialists:
    def __init__(self, base, spec):
        self.base, self.spec = base, spec

    def keys(self, X):
        if not self.spec["groups"]:
            return np.full(len(X), "all")
        return X[self.spec["groups"]].astype(str).agg("|".join, axis=1).to_numpy()

    def fit(self, X, y, validation=None, rounds=None):
        import xgboost as xgb

        frame = reviewed(X, "workflow")
        self.pre = preprocessor(frame, "xgb")
        values = self.pre.fit_transform(frame)
        margins = np.log(np.maximum(self.base.predict_proba(X), 1e-9))
        keys = self.keys(X)
        if validation is not None:
            vx, vy = validation
            vv = self.pre.transform(reviewed(vx, "workflow"))
            vm = np.log(np.maximum(self.base.predict_proba(vx), 1e-9))
            vk = self.keys(vx)
        self.models, self.rounds = {}, {}
        for key in sorted(set(keys)):
            mask = keys == key
            if rounds is not None and key not in rounds:
                continue
            if validation is not None and (mask.sum() < 400 or (vk == key).sum() < 80):
                continue
            train = xgb.DMatrix(values[mask], label=np.asarray(y)[mask]-1, base_margin=margins[mask])
            evaluations = []
            if validation is not None:
                valid_mask = vk == key
                valid = xgb.DMatrix(vv[valid_mask], label=np.asarray(vy)[valid_mask]-1, base_margin=vm[valid_mask])
                evaluations = [(valid, "validation")]
            model = xgb.train({"objective": "multi:softprob", "num_class": 5, "eval_metric": "mlogloss",
                "max_depth": self.spec["depth"], "eta": .03, "min_child_weight": 15,
                "lambda": 10, "alpha": .2, "subsample": .9, "colsample_bytree": .9,
                "tree_method": "hist", "nthread": 4, "seed": 20261112}, train,
                num_boost_round=rounds[key] if rounds is not None else 800, evals=evaluations,
                early_stopping_rounds=60 if validation is not None else None, verbose_eval=False)
            count = model.best_iteration + 1 if validation is not None else rounds[key]
            self.models[key], self.rounds[key] = model[:count], count
        return self

    def predict_proba(self, X):
        import xgboost as xgb

        p = self.base.predict_proba(X)
        values = self.pre.transform(reviewed(X, "workflow"))
        keys = self.keys(X)
        for key, model in self.models.items():
            mask = keys == key
            if mask.any():
                data = xgb.DMatrix(values[mask], base_margin=np.log(np.maximum(p[mask], 1e-9)))
                p[mask] = model.predict(data)
        return p / p.sum(1, keepdims=True)


class SpecialistBlend:
    def __init__(self, specialist, incumbent, weight):
        self.specialist, self.incumbent, self.weight = specialist, incumbent, weight

    def predict_proba(self, X):
        return self.weight*self.specialist.predict_proba(X) + (1-self.weight)*self.incumbent.predict_proba(X)


def run(args):
    sys.path.insert(0, str(args.package_dir.resolve()))
    root = Path(__file__).resolve().parents[3]
    data = root / "output/datasets/lampang_native_v1"
    v1 = root / "output/datasets/lampang_models_v1"
    v2 = root / "output/datasets/lampang_refinement_v2"
    v3 = root / "output/datasets/lampang_tabicl_v3"
    output = args.output_dir.resolve()
    if not output.is_relative_to(root / "output/datasets") or output.exists():
        raise ValueError("Use a fresh research output directory")
    output.mkdir(parents=True)
    profile = json.loads((data / "import_profile.json").read_text())
    active = active_hashes()
    dump(output / "protocol.json", {"specifications": SPECS, "partitions": profile["partitions"],
        "weights": [.1, .25, .5, .75, 1.], "objective": "Validation exact accuracy, then macro-F1",
        "test_previously_reported": True, "active_hashes": active})
    train, validation = [read_partition(data, name, profile) for name in ("train", "validation")]
    artifact1 = joblib.load(v1 / "selected_esi_research.joblib")
    artifact2 = joblib.load(v2 / "selected_esi_research.joblib")
    policy1 = artifact1["selected_policy"]
    base = LampangEnsemble({name: joblib.load(v1 / "selection_models" / f"{name}.joblib")
                           for name in policy1["members"]}, policy1, artifact1["temperature"])
    policy2 = artifact2["selected_policy"]
    predictions2 = {}
    for name in policy2["members"]:
        with np.load(v2 / "candidates" / f"{name}.npz") as saved:
            predictions2[name] = saved["probabilities"]
    baseline_val = scaled(apply_policy(policy2, predictions2), artifact2["temperature"])
    ranking = []
    for index, spec in enumerate(SPECS):
        model = ResidualSpecialists(base, spec).fit(train[FIELDS], train[TARGET],
            validation=(validation[FIELDS], validation[TARGET]))
        p = model.predict_proba(validation[FIELDS])
        np.savez_compressed(output / f"validation_{index}.npz", probabilities=p)
        for w in [.1, .25, .5, .75, 1.]:
            ranking.append({"index": index, "spec": spec, "weight": w, "rounds": model.rounds,
                "validation": metrics(validation[TARGET], w*p+(1-w)*baseline_val)})
        print(f"[validation] {spec}: {ranking[-1]['validation']['accuracy']:.2%}; {len(model.models)} specialists", flush=True)
    ranking.sort(key=lambda row: (-row["validation"]["accuracy"], -row["validation"]["macro_f1"]))
    chosen = ranking[0]
    dump(output / "selection_before_test.json", {"chosen": chosen, "ranking": ranking})
    print(f"[freeze] {chosen['spec']}; weight {chosen['weight']}; validation {chosen['validation']['accuracy']:.2%}", flush=True)
    development = pd.concat([train, validation], ignore_index=True)
    model = ResidualSpecialists(artifact1["pipeline"], chosen["spec"]).fit(development[FIELDS], development[TARGET], rounds=chosen["rounds"])
    blend = SpecialistBlend(model, artifact2["pipeline"], chosen["weight"])
    path = output / "candidate_esi_research.joblib"
    joblib.dump({"pipeline": blend, "target_name": TARGET, "research_only": True,
                 "selection_sha256": digest(output / "selection_before_test.json")}, path, compress=3)
    test = read_partition(data, "test", profile)
    if set(test.input_group) & set(development.input_group):
        raise AssertionError("Split groups overlap")
    p = blend.predict_proba(test[FIELDS])
    assert np.array_equal(p, joblib.load(path)["pipeline"].predict_proba(test[FIELDS]))
    assert active == active_hashes()
    with np.load(v3 / "test_probabilities.npz") as previous:
        baseline = previous["candidate"]
    result = {"candidate": metrics(test[TARGET], p), "previous_best": metrics(test[TARGET], baseline),
              "selection": chosen, "test_previously_reported": True, "active_artifacts_verified": True}
    np.savez_compressed(output / "test_probabilities.npz", candidate=p, previous=baseline)
    dump(output / "results.json", result)
    print(f"[test] candidate {result['candidate']['accuracy']:.2%}, previous {result['previous_best']['accuracy']:.2%}", flush=True)


if __name__ == "__main__":
    from .lampang_specialists import run

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--package-dir", type=Path, required=True)
    run(parser.parse_args())
