"""Native NHAMCS: hashed reasons for trees, train-only reason SVD for networks."""
import re

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction import DictVectorizer, FeatureHasher
from sklearn.feature_extraction.text import TfidfTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.utils.validation import check_is_fitted
from threadpoolctl import threadpool_limits

from ..data.prepare_nhamcs_expanded import FEATURES, NUMERIC, REASONS, LABELS
from ..preprocessing.pipeline import DenseTextProjection, build_numeric_preprocessor
from .neural_network import BalancedMLPClassifier

CLASSES = list(LABELS)
SPECS = [
    {"id": "linear_reason_svd", "family": "linear"},
    {"id": "xgb_native_missing_d3", "family": "xgboost", "depth": 3, "iterations": 400},
    {"id": "xgb_native_missing_d5", "family": "xgboost", "depth": 5, "iterations": 400},
    {"id": "xgb_three_reasons_d3", "family": "xgboost", "depth": 3, "iterations": 400, "reason_count": 3},
    {"id": "neural_reason_relu", "family": "neural", "activation": "relu", "weight_power": 0.},
    {"id": "neural_reason_tanh_weighted", "family": "neural", "activation": "tanh", "weight_power": .5},
]
POLICIES = [{"id": s["id"], "members": [s["id"]]} for s in SPECS] + [
    {"id": "shallow_xgb_neural_mean", "members": ["xgb_native_missing_d3", "neural_reason_relu"]},
    {"id": "deep_xgb_neural_mean", "members": ["xgb_native_missing_d5", "neural_reason_relu"]},
    {"id": "two_xgb_neural_mean", "members": ["xgb_native_missing_d3", "xgb_native_missing_d5", "neural_reason_relu"]},
]


def reviewed(X):
    if not isinstance(X, pd.DataFrame) or not X.columns.is_unique or set(X) != set(FEATURES):
        raise ValueError("Expanded NHAMCS models require exactly their thirteen native intake fields")
    frame = X.loc[:, FEATURES].copy()
    frame[NUMERIC] = frame[NUMERIC].apply(pd.to_numeric, errors="raise").astype(float)
    if np.isinf(frame[NUMERIC].to_numpy()).any():
        raise ValueError("Infinite source intake measurement")
    for name in REASONS:
        frame[name] = frame[name].fillna("UNKNOWN").astype(str)
        if not frame[name].map(lambda c: c == "UNKNOWN" or re.fullmatch(r"[1-8][0-9]{4}", c) is not None).all():
            raise ValueError("Reason codes must be normalized five-digit categories or UNKNOWN")
    return frame


def reason_documents(X):
    if not isinstance(X, pd.DataFrame) or list(X.columns) != REASONS:
        raise ValueError("Reason encoding requires the five reviewed reason columns in order")
    documents = []
    for values in X.fillna("UNKNOWN").astype(str).itertuples(index=False, name=None):
        tokens = {}
        for i, code in enumerate(values):
            if code == "UNKNOWN":
                continue
            role = "primary" if i == 0 else "secondary"
            for token in [f"{role}:{code}", f"prefix:{code[:3]}"]:
                tokens[token] = tokens.get(token, 0.) + 1.
        documents.append(tokens)
    return documents


class ReasonProjection(TransformerMixin, BaseEstimator):
    def __init__(self, components=32):
        self.components = components

    def fit(self, X, y=None):
        documents = reason_documents(X)
        self.vectorizer_ = DictVectorizer(sparse=True)
        self.vectorizer_.fit(documents if any(documents) else [{"__empty_training_vocabulary__": 1.}])
        counts = self.vectorizer_.transform(documents)
        self.tfidf_ = TfidfTransformer(sublinear_tf=True).fit(counts)
        weighted = self.tfidf_.transform(counts)
        self.projection_ = DenseTextProjection(n_components=self.components, random_state=42).fit(weighted)
        self.scale_ = StandardScaler().fit(self.projection_.transform(weighted))
        return self

    def transform(self, X):
        check_is_fitted(self, "scale_")
        counts = self.vectorizer_.transform(reason_documents(X))
        return self.scale_.transform(self.projection_.transform(self.tfidf_.transform(counts)))


def embedded_preprocessor():
    return ColumnTransformer([("numeric", build_numeric_preprocessor(add_indicator=True), NUMERIC),
                              ("reasons", ReasonProjection(32), REASONS)], sparse_threshold=0.)


class ExpandedNHAMCSNeural(BalancedMLPClassifier):
    def fit(self, X, y):
        if set(np.asarray(y).astype(str)) != set(CLASSES):
            raise ValueError("Expected all five native NHAMCS classes")
        if self.frozen_encoder is not None or self.clinical_signals:
            raise ValueError("This source model does not accept external encoders or clinical-rule features")
        return super().fit(reviewed(X), y)

    def _preprocessor(self):
        return embedded_preprocessor()

    def predict_proba(self, X):
        return super().predict_proba(reviewed(X))

    def training_details(self):
        result = super().training_details()
        result.update({"text_components": None, "text_max_features": None, "reason_svd_components": 32,
            "reason_vocabulary_size": len(self.preprocessor_.named_transformers_["reasons"].vectorizer_.vocabulary_),
            "input_policy": "Eight numeric fields and five coded patient reasons; no English text or metadata"})
        return result


class ExpandedNHAMCSModel(ClassifierMixin, BaseEstimator):
    def __init__(self, spec=None, random_state=42):
        self.spec, self.random_state = spec, random_state

    def fit(self, X, y):
        frame = reviewed(X)
        y = np.asarray(y).astype(str)
        if y.ndim != 1 or len(y) != len(frame) or set(y) != set(CLASSES):
            raise ValueError("Complete native NHAMCS labels matching the intake rows are required")
        spec = dict(self.spec)
        self.classes_, self.spec_, self.training_rows_ = np.asarray(CLASSES), spec, len(frame)
        if spec["family"] == "neural":
            self.preprocessor_ = None
            self.model_ = ExpandedNHAMCSNeural(hidden_layer_sizes=(64, 32), activation=spec["activation"],
                solver="adam", alpha=.3, learning_rate_init=.001, batch_size=256, max_epochs=80, patience=10,
                balance_strength=0., weight_power=spec["weight_power"], weight_cap=4., random_state=self.random_state,
                group_early_stopping=True)
            self.model_.fit(frame, y)
        elif spec["family"] == "linear":
            self.preprocessor_ = embedded_preprocessor()
            self.model_ = LogisticRegression(C=1., max_iter=2000, random_state=self.random_state)
            with threadpool_limits(limits=1):
                self.model_.fit(self.preprocessor_.fit_transform(frame), y)
        elif spec["family"] == "xgboost":
            from xgboost import XGBClassifier
            self.preprocessor_ = FeatureHasher(n_features=512, input_type="dict", alternate_sign=False)
            self.preprocessor_.fit(reason_documents(frame[REASONS]))
            values = self._tree_values(frame)
            self.model_ = XGBClassifier(n_estimators=spec["iterations"], max_depth=spec["depth"], learning_rate=.04,
                min_child_weight=5., reg_lambda=10., reg_alpha=.1, subsample=.85, colsample_bytree=.85,
                objective="multi:softprob", num_class=5, eval_metric="mlogloss", tree_method="hist",
                n_jobs=1, random_state=self.random_state)
            with threadpool_limits(limits=1):
                self.model_.fit(values, np.asarray([CLASSES.index(c) for c in y]))
        else:
            raise ValueError("Unknown expanded source model family")
        return self

    def _tree_values(self, frame):
        reasons = frame[REASONS].copy()
        for name in REASONS[self.spec_.get("reason_count", 5):]:
            reasons[name] = "UNKNOWN"
        reason_counts = self.preprocessor_.transform(reason_documents(reasons)).toarray().astype(np.float32)
        # Dense numeric columns preserve explicit recorded zeros as distinct from
        # NaN. A sparse conversion would let XGBoost interpret omitted zero as missing.
        return np.column_stack([frame[NUMERIC].to_numpy(np.float32), reason_counts])

    def predict_proba(self, X):
        check_is_fitted(self, "model_")
        frame = reviewed(X)
        with threadpool_limits(limits=1):
            if self.spec_["family"] == "neural":
                raw = self.model_.predict_proba(frame)
            elif self.spec_["family"] == "linear":
                raw = self.model_.predict_proba(self.preprocessor_.transform(frame))
            else:
                raw = self.model_.predict_proba(self._tree_values(frame))
        names = CLASSES if self.spec_["family"] == "xgboost" else list(self.model_.classes_)
        probabilities = np.asarray(raw, dtype=float)[:, [names.index(c) for c in CLASSES]]
        if probabilities.shape != (len(frame), 5) or not np.isfinite(probabilities).all() or (probabilities < 0).any():
            raise ValueError("Invalid source probabilities")
        return probabilities/probabilities.sum(axis=1, keepdims=True)

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]

    def training_details(self):
        result = {"spec": self.spec_, "training_rows": self.training_rows_, "feature_names": FEATURES,
                  "probabilities_calibrated": False}
        if self.spec_["family"] == "neural":
            result["neural_training"] = self.model_.training_details()
        elif self.spec_["family"] == "xgboost":
            result.update({"numeric_missing_policy": "Native learned missing-value split direction; no numeric imputation",
                "reason_hash_dimensions": 512, "hash_collisions_possible": True, "explicit_numeric_zero_preserved": True})
        else:
            result["iterations"] = self.model_.n_iter_.tolist()
        return result


class ExpandedNHAMCSFusion:
    def __init__(self, models, policy):
        self.models, self.policy = models, policy
        self.classes_ = np.asarray(CLASSES)

    def predict_proba(self, X):
        frame = reviewed(X)
        return np.mean([self.models[name].predict_proba(frame) for name in self.policy["members"]], axis=0)

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]
