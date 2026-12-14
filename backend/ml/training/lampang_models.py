"""Strict native-ESI models with train-fitted preprocessing and held-out tuning."""
from copy import deepcopy
import time

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.metrics import accuracy_score, log_loss
from sklearn.neural_network import MLPClassifier
from threadpoolctl import threadpool_limits

from ..data.prepare_lampang import CORE, FEATURE_SETS, CLASSES
from .weighting import HeInitializedMLPClassifier, class_loss_weights


def specifications():
    specs = [
        {"id": "linear_clinical", "family": "linear", "fields": "clinical"},
        {"id": "extra_trees_clinical", "family": "extra", "fields": "clinical", "trees": 500, "leaf": 2},
        {"id": "random_forest_workflow", "family": "forest", "fields": "workflow", "trees": 500, "leaf": 2},
    ]
    for fields, depths in [("core", [4, 7]), ("clinical", [3, 5, 7, 9]), ("workflow", [4, 6, 8])]:
        for depth in depths:
            specs.append({"id": f"xgb_{fields}_d{depth}", "family": "xgb", "fields": fields,
                "depth": depth, "trees": 1800, "lr": .045, "min_child": 5, "weight_power": 0.})
    specs.append({"id": "xgb_workflow_weighted", "family": "xgb", "fields": "workflow", "depth": 6,
                  "trees": 1800, "lr": .045, "min_child": 5, "weight_power": .35})
    for fields, leaves in [("core", 31), ("clinical", 15), ("clinical", 31), ("clinical", 63), ("workflow", 31), ("workflow", 63)]:
        specs.append({"id": f"lgb_{fields}_l{leaves}", "family": "lgb", "fields": fields,
                      "leaves": leaves, "trees": 2200, "lr": .035, "leaf": 30})
    neural = [
        ("small_relu", "clinical", [64, 32], "relu", "adam", .001, .01, 0.),
        ("deep_relu", "clinical", [256, 128, 64], "relu", "adam", .0007, .1, 0.),
        ("large_relu", "workflow", [512, 256, 128], "relu", "adam", .0005, .3, 0.),
        ("tanh", "clinical", [256, 128], "tanh", "adam", .0007, .1, 0.),
        ("sigmoid", "clinical", [128, 64], "logistic", "adam", .001, .1, 0.),
        ("weighted_relu", "workflow", [256, 128, 64], "relu", "adam", .0007, .1, .35),
        ("momentum_relu", "clinical", [128, 64], "relu", "sgd", .015, .1, 0.),
        ("core_relu", "core", [128, 64], "relu", "adam", .0007, .1, 0.),
    ]
    for name, fields, layers, activation, solver, lr, alpha, weight in neural:
        specs.append({"id": "nn_" + name, "family": "neural", "fields": fields, "layers": layers,
            "activation": activation, "solver": solver, "lr": lr, "alpha": alpha,
            "weight_power": weight, "epochs": 220, "patience": 25, "batch_size": 256})
    return specs


def reviewed(X, fields):
    names = FEATURE_SETS[fields]
    if not isinstance(X, pd.DataFrame) or not X.columns.is_unique or set(X) != set(names):
        raise ValueError("Use exactly the declared Lampang intake columns; targets and metadata are forbidden")
    frame = X.loc[:, names].copy()
    numeric = CORE + (["gcs"] if "gcs" in names else [])
    for col in numeric:
        frame[col] = pd.to_numeric(frame[col], errors="raise").astype(float)
    if np.isinf(frame[numeric].to_numpy()).any():
        raise ValueError("Infinite measurement")
    for col in set(names) - set(numeric):
        frame[col] = frame[col].fillna("UNKNOWN").astype(str)
    # Target-free deterministic feature engineering. No rules assign ESI labels.
    frame["pulse_pressure"] = frame.systolic - frame.diastolic
    frame["calculated_map"] = (frame.systolic + 2 * frame.diastolic) / 3
    frame["shock_index"] = frame.heart_rate / frame.systolic.where(frame.systolic.gt(0))
    frame["resp_pulse_ratio"] = frame.respiratory_rate / frame.heart_rate.where(frame.heart_rate.gt(0))
    frame["oxygen_deficit"] = 100 - frame.spo2
    frame["pulse_zero"] = frame.heart_rate.eq(0).astype(float)
    frame["bp_missing"] = frame.systolic.isna().astype(float)
    return frame


def preprocessor(frame, family):
    numeric = list(frame.select_dtypes(include="number").columns)
    categorical = [c for c in frame if c not in numeric]
    if family in {"xgb", "lgb"}:
        num = "passthrough"
    else:
        steps = [("impute", SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True))]
        if family in {"linear", "neural"}:
            steps.append(("scale", StandardScaler()))
        num = Pipeline(steps)
    return ColumnTransformer([("numeric", num, numeric),
        ("categories", OneHotEncoder(handle_unknown="ignore", sparse_output=False, dtype=np.float32), categorical)],
        sparse_threshold=0.)


class LampangModel:
    def __init__(self, spec, seed=20261111):
        self.spec, self.seed = dict(spec), seed

    def fit(self, X, y, validation=None, fixed_iterations=None):
        started = time.perf_counter()
        spec, family = self.spec, self.spec["family"]
        raw = reviewed(X, spec["fields"])
        y = np.asarray(y, dtype=int)
        if set(y) != set(CLASSES) or len(y) != len(X):
            raise ValueError("All five native ESI classes are required")
        self.classes_ = np.asarray(CLASSES)
        self.preprocessor_ = preprocessor(raw, family)
        values = self.preprocessor_.fit_transform(raw).astype(np.float32)
        held, held_y = None, None
        if validation is not None:
            held = self.preprocessor_.transform(reviewed(validation[0], spec["fields"])).astype(np.float32)
            held_y = np.asarray(validation[1], dtype=int)
        weights, weight_map = class_loss_weights(y, spec.get("weight_power", 0.), cap=4.)
        self.details_ = {"spec": spec, "training_rows": len(y), "transformed_columns": values.shape[1],
            "class_weights": weight_map, "validation_used_for_early_stopping": validation is not None and family in {"neural", "xgb", "lgb"}}
        with threadpool_limits(limits=1):
            if family == "neural":
                self._fit_neural(values, y, held, held_y, weights, fixed_iterations)
            elif family == "xgb":
                from xgboost import XGBClassifier
                self.estimator_ = XGBClassifier(n_estimators=fixed_iterations or spec["trees"],
                    max_depth=spec["depth"], learning_rate=spec["lr"], min_child_weight=spec["min_child"],
                    subsample=.9, colsample_bytree=.9, reg_lambda=5., reg_alpha=.1,
                    objective="multi:softprob", num_class=5, eval_metric="mlogloss", tree_method="hist",
                    n_jobs=1, random_state=self.seed, early_stopping_rounds=100 if held is not None else None)
                args = {"sample_weight": weights, "verbose": False}
                if held is not None:
                    args["eval_set"] = [(held, held_y - 1)]
                self.estimator_.fit(values, y - 1, **args)
                self.iterations_ = self.estimator_.best_iteration + 1 if held is not None else fixed_iterations or spec["trees"]
            elif family == "lgb":
                from lightgbm import LGBMClassifier, early_stopping, log_evaluation
                self.estimator_ = LGBMClassifier(n_estimators=fixed_iterations or spec["trees"],
                    num_leaves=spec["leaves"], learning_rate=spec["lr"], min_child_samples=spec["leaf"],
                    reg_lambda=5., reg_alpha=.1, subsample=.9, subsample_freq=1, colsample_bytree=.9,
                    objective="multiclass", num_class=5, n_jobs=1, random_state=self.seed, verbosity=-1)
                args = {"sample_weight": weights}
                if held is not None:
                    args.update(eval_set=[(held, held_y)], eval_metric="multi_logloss",
                                callbacks=[early_stopping(100, verbose=False), log_evaluation(0)])
                self.estimator_.fit(values, y, **args)
                self.iterations_ = self.estimator_.best_iteration_ if held is not None else fixed_iterations or spec["trees"]
            else:
                if family == "linear":
                    from sklearn.linear_model import LogisticRegression
                    self.estimator_ = LogisticRegression(C=1., max_iter=1500)
                elif family in {"extra", "forest"}:
                    from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
                    cls = ExtraTreesClassifier if family == "extra" else RandomForestClassifier
                    self.estimator_ = cls(n_estimators=spec["trees"], min_samples_leaf=spec["leaf"],
                        max_features=.85 if family == "extra" else "sqrt", n_jobs=1, random_state=self.seed)
                else:
                    raise ValueError("Unknown model family")
                self.estimator_.fit(values, y, sample_weight=weights)
                self.iterations_ = None
        self.details_.update(iterations=self.iterations_, fit_seconds=time.perf_counter() - started)
        return self

    def _fit_neural(self, X, y, val, vy, weights, fixed):
        s = self.spec
        cls = HeInitializedMLPClassifier if s["activation"] == "relu" else MLPClassifier
        self.estimator_ = cls(hidden_layer_sizes=tuple(s["layers"]), activation=s["activation"],
            solver=s["solver"], alpha=s["alpha"], learning_rate_init=s["lr"], batch_size=s["batch_size"],
            momentum=.9, nesterovs_momentum=True, shuffle=True, max_iter=1, early_stopping=False,
            random_state=self.seed)
        if val is None and fixed is None:
            raise ValueError("Neural fitting requires isolated validation or a frozen epoch count")
        best, stale, history, selected = (-1., -float("inf")), 0, [], None
        for epoch in range(1, (fixed or s["epochs"]) + 1):
            self.estimator_.partial_fit(X, y, classes=self.classes_, sample_weight=weights)
            row = {"epoch": epoch, "training_loss": float(self.estimator_.loss_)}
            if val is not None:
                p = self.estimator_.predict_proba(val)
                accuracy = float(accuracy_score(vy, self.classes_[p.argmax(axis=1)]))
                loss = float(log_loss(vy, p, labels=CLASSES))
                key = (accuracy, -loss)
                row.update(validation_accuracy=accuracy, validation_log_loss=loss)
                if key > best:
                    best, stale, self.iterations_ = key, 0, epoch
                    selected = deepcopy(self.estimator_)
                else:
                    stale += 1
            history.append(row)
            if val is not None and stale >= s["patience"]:
                break
        if val is not None:
            self.estimator_ = selected
        else:
            self.iterations_ = fixed
        self.details_.update(history=history,
            architecture=[X.shape[1], *s["layers"], 5],
            parameter_count=int(sum(w.size for w in self.estimator_.coefs_) + sum(b.size for b in self.estimator_.intercepts_)),
            initializer="He hidden/Glorot softmax" if s["activation"] == "relu" else "sklearn Glorot",
            output_activation=self.estimator_.out_activation_)

    def predict_proba(self, X):
        values = self.preprocessor_.transform(reviewed(X, self.spec["fields"])).astype(np.float32)
        with threadpool_limits(limits=1):
            p = np.asarray(self.estimator_.predict_proba(values), dtype=float)
        if p.shape != (len(X), 5) or not np.isfinite(p).all():
            raise ValueError("Invalid native ESI probability matrix")
        return p / p.sum(axis=1, keepdims=True)


class LampangEnsemble:
    def __init__(self, models, policy, temperature=1.):
        self.models, self.policy, self.temperature = models, policy, temperature

    def predict_proba(self, X):
        if not isinstance(X, pd.DataFrame) or set(X) != set(FEATURE_SETS["workflow"]):
            raise ValueError("Research ensemble expects exactly the reviewed workflow schema")
        probabilities = {
            key: model.predict_proba(X[FEATURE_SETS[model.spec.get("fields", "workflow")]])
            for key, model in self.models.items()
        }
        p = apply_policy(self.policy, probabilities)
        logits = np.log(np.maximum(p, 1e-12)) / self.temperature
        logits -= logits.max(axis=1, keepdims=True)
        p = np.exp(logits)
        return p / p.sum(axis=1, keepdims=True)


def apply_policy(policy, probabilities):
    p = sum(w * probabilities[key] for key, w in zip(policy["members"], policy["weights"]))
    p = p * np.asarray(policy.get("class_multipliers", [1.] * 5))
    return p / p.sum(axis=1, keepdims=True)
