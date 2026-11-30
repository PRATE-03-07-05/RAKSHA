"""Native ESI boosters with categorical and ordered classification variants."""
import numpy as np

from .lampang_models import preprocessor, reviewed
from .weighting import class_loss_weights


def specifications():
    return [
        {"id": "cat_d5", "family": "cat", "depth": 5, "rate": .055},
        {"id": "cat_d7", "family": "cat", "depth": 7, "rate": .05},
        {"id": "cat_d8", "family": "cat", "depth": 8, "rate": .045},
        {"id": "cat_d6_onehot", "family": "cat", "depth": 6, "rate": .05, "one_hot": 30},
        {"id": "cat_d6_weighted", "family": "cat", "depth": 6, "rate": .05, "weight": .30},
        {"id": "xgb_hist_d4", "family": "xgb", "depth": 4, "rate": .04, "bins": 512},
        {"id": "xgb_hist_d6", "family": "xgb", "depth": 6, "rate": .04, "bins": 512},
        {"id": "xgb_leaves31", "family": "xgb", "depth": 0, "rate": .04, "leaves": 31},
        {"id": "xgb_leaves63", "family": "xgb", "depth": 0, "rate": .04, "leaves": 63},
        {"id": "ordered_d3", "family": "xgb", "depth": 3, "rate": .045, "ordered": True},
        {"id": "ordered_d5", "family": "xgb", "depth": 5, "rate": .045, "ordered": True},
        {"id": "ordered_d5_weighted", "family": "xgb", "depth": 5, "rate": .045,
         "ordered": True, "weight": .25},
    ]


class LampangRefinedBooster:
    """Predict native levels directly, or model each level given remaining levels."""

    def __init__(self, spec, seed, threads=3):
        self.spec = dict(spec)
        self.seed = seed
        self.threads = threads

    def _transform(self, X):
        frame = reviewed(X, "workflow")
        if self.preprocessor_ is None:
            return frame
        return self.preprocessor_.transform(frame).astype(np.float32)

    def fit(self, X, y, validation=None, fixed_iterations=None, sample_weight=None):
        y = np.asarray(y, dtype=int)
        if set(y) != {1, 2, 3, 4, 5} or len(X) != len(y):
            raise ValueError("Training needs all five ESI classes and matching inputs")
        levels = range(1, 5) if self.spec.get("ordered") else [None]
        if (validation is None) == (fixed_iterations is None):
            raise ValueError("Supply either validation or frozen iteration counts")
        if fixed_iterations is not None and len(fixed_iterations) != len(levels):
            raise ValueError("One frozen iteration count is required per head")
        frame = reviewed(X, "workflow")
        self.preprocessor_ = None
        if self.spec["family"] == "xgb":
            self.preprocessor_ = preprocessor(frame, "xgb").fit(frame)
        train = self._transform(X)
        valid, vy = (self._transform(validation[0]), np.asarray(validation[1], dtype=int)) if validation else (None, None)
        weights, self.class_weights_ = class_loss_weights(y, self.spec.get("weight", 0), cap=4.)
        if sample_weight is not None:
            sample_weight = np.asarray(sample_weight, dtype=float)
            if sample_weight.shape != y.shape or not np.isfinite(sample_weight).all() or (sample_weight <= 0).any():
                raise ValueError("Supply one positive finite sample weight per record")
            weights *= sample_weight
        self.estimators_ = []
        self.iterations_ = []
        for i, level in enumerate(levels):
            if level is None:
                inputs, labels, sample_weight = train, y - 1, weights
                eval_set = (valid, vy - 1) if validation else None
            else:
                mask = y >= level
                inputs, labels, sample_weight = train[mask], (y[mask] == level).astype(int), weights[mask]
                eval_set = None
                if validation:
                    hold = vy >= level
                    eval_set = (valid[hold], (vy[hold] == level).astype(int))
            rounds = fixed_iterations[i] if fixed_iterations is not None else 1800
            model, used = self._fit_head(inputs, labels, sample_weight, eval_set, rounds, level is not None)
            self.estimators_.append(model)
            self.iterations_.append(used)
        return self

    def _fit_head(self, X, y, weights, validation, rounds, binary):
        s = self.spec
        if s["family"] == "cat":
            from catboost import CatBoostClassifier

            model = CatBoostClassifier(iterations=rounds, depth=s["depth"], learning_rate=s["rate"],
                loss_function="MultiClass", l2_leaf_reg=5, random_strength=.5, bootstrap_type="Bernoulli",
                subsample=.85, one_hot_max_size=s.get("one_hot", 4), max_ctr_complexity=2,
                thread_count=self.threads, random_seed=self.seed, allow_writing_files=False, verbose=False)
            model.fit(X, y, cat_features=list(X.select_dtypes(exclude="number").columns),
                sample_weight=weights, eval_set=validation, use_best_model=validation is not None,
                early_stopping_rounds=100 if validation is not None else None)
            return model, model.tree_count_

        from xgboost import XGBClassifier

        leaf_options = {"grow_policy": "lossguide", "max_leaves": s["leaves"]} if "leaves" in s else {}
        objective = {"objective": "binary:logistic", "eval_metric": "logloss"} if binary else {
            "objective": "multi:softprob", "num_class": 5, "eval_metric": "mlogloss"}
        model = XGBClassifier(n_estimators=rounds, max_depth=s["depth"], max_bin=s.get("bins", 256),
            learning_rate=s["rate"], min_child_weight=3, subsample=.90, colsample_bytree=.9,
            reg_alpha=.10, reg_lambda=5, tree_method="hist", n_jobs=self.threads, random_state=self.seed,
            early_stopping_rounds=100 if validation is not None else None, **objective, **leaf_options)
        model.fit(X, y, sample_weight=weights, eval_set=[validation] if validation is not None else None, verbose=False)
        return model, model.best_iteration + 1 if validation is not None else rounds

    def predict_proba(self, X):
        values = self._transform(X)
        if len(self.estimators_) == 1:
            p = np.asarray(self.estimators_[0].predict_proba(values), dtype=float)
        else:
            # P(level) = P(level | level or less urgent) * P(reaching level).
            remaining = np.ones(len(X))
            p = np.empty((len(X), 5))
            for i, model in enumerate(self.estimators_):
                conditional = model.predict_proba(values)[:, 1].astype(float)
                p[:, i] = remaining * conditional
                remaining *= 1. - conditional
            p[:, -1] = remaining
        if p.shape != (len(X), 5) or not np.isfinite(p).all() or (p < 0).any() or (p.sum(1) <= 0).any():
            raise ValueError("Invalid five-class ESI probabilities")
        return p / p.sum(axis=1, keepdims=True)
