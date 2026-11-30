"""Optional CatBoost/XGBoost research models with strict raw KTAS intake inputs.

No runtime dependency is added to the service. Learned transforms and CatBoost
text dictionaries are fitted only on the rows passed to fit(). Fixed fusion
policies use class-aligned probabilities; there is no fitted meta-model.
"""
import re

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.utils.validation import check_is_fitted
from threadpoolctl import threadpool_limits

from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, NUMERIC_FEATURES, CATEGORICAL_FEATURES
from ..preprocessing.clinical_signals import ClinicalSignalsTransformer, SIGNAL_NAMES
from .hybrid_models import NumericInteractionsTransformer, INTERACTION_NAMES, _preprocessor, make_base_model, NEURAL_CONTROL
from .optimized_neural import _reviewed_frame, _targets
from .weighting import class_loss_weights

SPECS = [
    {"id": "neural_control", "family": "neural"},
    {"id": "cat_ordered_text_d4", "family": "catboost", "representation": "native_text", "depth": 4,
        "iterations": 400, "l2": 3., "boosting_type": "Ordered"},
    {"id": "cat_plain_text_d6", "family": "catboost", "representation": "native_text", "depth": 6,
        "iterations": 400, "l2": 6., "boosting_type": "Plain"},
    {"id": "cat_ordered_projection_d4", "family": "catboost", "representation": "projection", "depth": 4,
        "iterations": 400, "l2": 6., "boosting_type": "Ordered"},
    {"id": "xgb_shallow_d2", "family": "xgboost", "depth": 2, "iterations": 600, "weight_power": 0.},
    {"id": "xgb_regularized_d4", "family": "xgboost", "depth": 4, "iterations": 400, "weight_power": 0.},
    {"id": "xgb_weighted_d3", "family": "xgboost", "depth": 3, "iterations": 450, "weight_power": .5},
]
POLICIES = [{"id": s["id"], "members": [s["id"]]} for s in SPECS] + [
    {"id": "cat_neural_mean", "members": ["cat_ordered_text_d4", "neural_control"]},
    {"id": "xgb_neural_mean", "members": ["xgb_shallow_d2", "neural_control"]},
    {"id": "cat_xgb_neural_mean", "members": ["cat_ordered_text_d4", "xgb_shallow_d2", "neural_control"]},
    {"id": "six_boosters_mean", "members": [s["id"] for s in SPECS if s["family"] != "neural"]},
]


def native_cat_frame(X):
    frame = _reviewed_frame(X)
    result = frame[NUMERIC_FEATURES].apply(pd.to_numeric, errors="raise").astype(float)
    if np.isinf(result.to_numpy()).any():
        raise ValueError("Infinite intake measurements")
    for name in CATEGORICAL_FEATURES:
        result[name] = frame[name].fillna("UNKNOWN").astype(str)
    result["chief_complaint"] = frame["chief_complaint"].fillna("").astype(str).map(
        lambda text: re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() or "missingcomplaint")
    for transformer, names in [(ClinicalSignalsTransformer(), SIGNAL_NAMES), (NumericInteractionsTransformer(), INTERACTION_NAMES)]:
        values = transformer.transform(frame)
        for i, name in enumerate(names):
            result[name] = values[:, i]
    return result


class BoostedIntakeClassifier(ClassifierMixin, BaseEstimator):
    def __init__(self, spec=None, random_state=42):
        self.spec = spec
        self.random_state = random_state

    def fit(self, X, y):
        frame = _reviewed_frame(X)
        labels = _targets(y, len(frame)).astype(str)
        if set(labels) != set(CLASS_NAMES):
            raise ValueError("Boosted intake training requires all five native expert-KTAS levels")
        spec = dict(self.spec)
        if spec["family"] not in {"catboost", "xgboost"}:
            raise ValueError("Unsupported boosting family")
        self.classes_ = np.asarray(CLASS_NAMES)
        self.spec_ = spec
        self.n_features_in_ = len(FEATURE_NAMES)
        self.feature_names_in_ = np.asarray(FEATURE_NAMES)
        self.training_rows_ = len(frame)
        self.native_text_ = spec.get("representation") == "native_text"
        if self.native_text_:
            transformed = native_cat_frame(frame)
            self.preprocessor_ = None
        else:
            self.preprocessor_ = _preprocessor({"kind": "extra_trees", "text_components": 64,
                "text_max_features": 2048, "clinical_signals": True, "use_interactions": True})
            transformed = self.preprocessor_.fit_transform(frame)
        self.transformed_features_ = transformed.shape[1]
        if spec["family"] == "catboost":
            from catboost import CatBoostClassifier
            kwargs = {"iterations": spec["iterations"], "depth": spec["depth"], "learning_rate": .04,
                "l2_leaf_reg": spec["l2"], "boosting_type": spec["boosting_type"],
                "loss_function": "MultiClass", "random_seed": self.random_state, "thread_count": 1,
                "allow_writing_files": False, "verbose": False, "nan_mode": "Min"}
            if self.native_text_:
                kwargs.update({"cat_features": CATEGORICAL_FEATURES, "text_features": ["chief_complaint"],
                    "tokenizers": [{"tokenizer_id": "Space", "separator_type": "ByDelimiter", "delimiter": " "}],
                    "dictionaries": [{"dictionary_id": "Unigram", "gram_order": "1",
                        "occurrence_lower_bound": "1", "max_dictionary_size": "1024"}],
                    "feature_calcers": ["BoW:top_tokens_count=512"]})
            self.model_ = CatBoostClassifier(**kwargs)
            with threadpool_limits(limits=1):
                self.model_.fit(transformed, labels)
            self.model_classes_ = [str(v) for v in self.model_.classes_]
        else:
            from xgboost import XGBClassifier
            self.model_ = XGBClassifier(n_estimators=spec["iterations"], max_depth=spec["depth"],
                learning_rate=.04, min_child_weight=3., reg_lambda=5., reg_alpha=.1,
                subsample=.85, colsample_bytree=.85, objective="multi:softprob", num_class=5,
                eval_metric="mlogloss", tree_method="hist", n_jobs=1, random_state=self.random_state)
            encoded = np.asarray([CLASS_NAMES.index(y) for y in labels])
            weights, self.class_weights_ = class_loss_weights(labels, power=spec["weight_power"], cap=4.)
            with threadpool_limits(limits=1):
                self.model_.fit(transformed, encoded, sample_weight=weights if spec["weight_power"] else None)
            self.model_classes_ = [CLASS_NAMES[int(v)] for v in self.model_.classes_]
        return self

    def predict_proba(self, X):
        check_is_fitted(self, "model_")
        frame = _reviewed_frame(X)
        transformed = native_cat_frame(frame) if self.native_text_ else self.preprocessor_.transform(frame)
        with threadpool_limits(limits=1):
            raw = (self.model_.predict_proba(transformed, thread_count=1)
                   if self.spec_["family"] == "catboost" else self.model_.predict_proba(transformed))
        return np.asarray(raw)[:, [self.model_classes_.index(c) for c in CLASS_NAMES]]

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]

    def training_details(self):
        return {"configuration": self.spec_, "training_rows": self.training_rows_,
            "raw_features": FEATURE_NAMES, "transformed_features": self.transformed_features_,
            "iterations": self.spec_["iterations"], "early_stopping": False,
            "native_text_dictionary_training_rows_only": self.native_text_,
            "text_feature_calculation": "Unigram bag of words; no supervised text calcers" if self.native_text_ else "Fold-fitted character TF-IDF/SVD",
            "numeric_interactions": INTERACTION_NAMES, "clinical_signals": SIGNAL_NAMES,
            "random_seed": self.random_state, "probabilities_calibrated": False}


def make_model(spec, seed=42):
    if spec["family"] == "neural":
        return make_base_model({"kind": "neural", "neural_spec": NEURAL_CONTROL}, seed)
    return BoostedIntakeClassifier(spec=spec, random_state=seed)


def aligned_probabilities(model, frame):
    raw = model.predict_proba(frame[FEATURE_NAMES])
    result = np.asarray(raw)[:, [list(model.classes_).index(c) for c in CLASS_NAMES]]
    if result.shape != (len(frame), 5) or not np.isfinite(result).all() or (result < 0).any() or not np.allclose(result.sum(axis=1), 1., atol=1e-6):
        raise ValueError("Invalid boosted model probabilities")
    return result


def fuse(policy, probabilities):
    members = policy["members"]
    if not members or len(set(members)) != len(members):
        raise ValueError("Fusion requires distinct predeclared member models")
    return np.mean([probabilities[name] for name in members], axis=0)


class FittedBoostedFusion:
    def __init__(self, models, policy):
        self.models, self.policy = models, policy
        self.classes_ = np.asarray(CLASS_NAMES)

    def predict_proba(self, X):
        frame = _reviewed_frame(X)
        return fuse(self.policy, {k: aligned_probabilities(self.models[k], frame) for k in self.policy["members"]})

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]
