"""Fold-fitted research baselines for native KTAS intake combinations.

The SVM returns an explicitly uncalibrated softmax of OVR decision scores,
not LIBSVM-calibrated probabilities. No internal random calibration partition
is introduced. External cross-fitting/selection belongs to the experiment runner.

Primary estimator documentation:
https://scikit-learn.org/stable/modules/generated/sklearn.svm.SVC.html
https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.ExtraTreesClassifier.html
"""
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.svm import SVC
from sklearn.utils.validation import check_is_fitted
from threadpoolctl import threadpool_limits

from ..preprocessing.features import FEATURE_NAMES
from ..preprocessing.pipeline import ComplaintVectorizer, build_numeric_preprocessor, build_preprocessor
from .optimized_neural import _reviewed_frame, _targets, candidate_model

INTERACTION_NAMES = ["shock_index", "pulse_pressure", "mean_arterial_pressure"]
SUPPORTED_KINDS = {"rich_lr", "svm", "extra_trees", "hgb", "neural"}
NEURAL_CONTROL = {"kind": "adam", "layers": [128, 64], "activation": "tanh", "alpha": .1,
                  "lr": .0005, "balance": 0., "weight_power": .5,
                  "text_components": 64, "clinical_signals": True}


class NumericInteractionsTransformer(TransformerMixin, BaseEstimator):
    """Deterministic arithmetic only; missing values are not normal readings."""

    def fit(self, X, y=None):
        return self

    def transform(self, X):
        if not isinstance(X, pd.DataFrame):
            raise ValueError("Numeric interactions require named raw observations")

        def numeric(name):
            if name not in X:
                return np.full(len(X), np.nan)
            return pd.to_numeric(X[name], errors="coerce").to_numpy(dtype=float)

        hr, sbp, dbp = (numeric(name) for name in ["heart_rate", "systolic", "diastolic"])
        shock = np.full(len(X), np.nan)
        np.divide(hr, sbp, out=shock, where=np.isfinite(hr) & np.isfinite(sbp) & (sbp > 0))
        pressure_known = np.isfinite(sbp) & np.isfinite(dbp)
        pulse = np.where(pressure_known, sbp - dbp, np.nan)
        mean = np.where(pressure_known, (sbp + 2 * dbp) / 3, np.nan)
        return np.column_stack([shock, pulse, mean])

    def get_feature_names_out(self, input_features=None):
        return np.asarray(INTERACTION_NAMES, dtype=object)


class WordComplaintVectorizer(ComplaintVectorizer):
    """Fold-fitted English word/bigram TF-IDF, alongside character ngrams."""

    def __init__(self, max_features=1024):
        self.max_features = max_features

    def fit(self, X, y=None):
        documents = self.documents(X)
        self.vectorizer_ = TfidfVectorizer(analyzer="word", ngram_range=(1, 2),
            min_df=2 if len(documents) >= 2 else 1, max_features=self.max_features,
            sublinear_tf=True)
        try:
            self.vectorizer_.fit(documents)
        except ValueError as exc:
            if "vocabulary" not in str(exc) and "terms remain" not in str(exc):
                raise
            self.vectorizer_.set_params(min_df=1)
            self.vectorizer_.fit(["__missing_complaint__"])
        return self


def _preprocessor(spec):
    rich = spec.get("kind", "rich_lr") == "rich_lr"
    names = list(spec.get("feature_names", FEATURE_NAMES))
    if not names or len(set(names)) != len(names) or not set(names) <= set(FEATURE_NAMES):
        raise ValueError("Internal model feature_names must be a nonempty reviewed intake subset")
    base = build_preprocessor(names,
        text_components=None if rich else spec.get("text_components", 64),
        text_max_features=spec.get("char_max_features", 2048) if rich else spec.get("text_max_features", 512),
        clinical_signals=spec.get("clinical_signals", True),
        missing_indicators=spec.get("missing_indicators", True))
    branches = list(base.transformers)
    if rich and "chief_complaint" in names:
        branches.append(("word", WordComplaintVectorizer(spec.get("word_max_features", 1024)), ["chief_complaint"]))
    if spec.get("use_interactions", spec.get("numeric_interactions", rich)):
        branches.append(("interactions", Pipeline([
            ("derive", NumericInteractionsTransformer()),
            ("numeric", build_numeric_preprocessor(add_indicator=spec.get("missing_indicators", True))),
        ]), names))
    return ColumnTransformer(branches, sparse_threshold=.3 if rich else 0.)


class IntakeBaseClassifier(ClassifierMixin, BaseEstimator):
    """Strict raw-intake wrapper; every learned transform is fitted in fit()."""

    def __init__(self, spec=None, random_state=42):
        self.spec = spec
        self.random_state = random_state

    def fit(self, X, y):
        frame = _reviewed_frame(X)
        labels = _targets(y, len(frame))
        spec = {"kind": "rich_lr"} if self.spec is None else dict(self.spec)
        kind = spec.get("kind", "rich_lr")
        if kind not in SUPPORTED_KINDS:
            raise ValueError(f"Unsupported hybrid base model kind: {kind}")
        if kind == "neural":
            model = candidate_model(spec.get("neural_spec", NEURAL_CONTROL), self.random_state)
        else:
            if kind == "rich_lr":
                classifier = LogisticRegression(C=spec.get("C", 3.), max_iter=spec.get("max_iter", 2000),
                    class_weight=spec.get("class_weight"), random_state=self.random_state)
            elif kind == "svm":
                # break_ties aligns predict() with argmax of the OVR scores.
                # https://scikit-learn.org/stable/modules/generated/sklearn.svm.SVC.html
                classifier = SVC(C=spec.get("C", 3.), gamma=spec.get("gamma", "scale"), kernel="rbf",
                    probability=False, decision_function_shape="ovr", break_ties=True,
                    class_weight=spec.get("class_weight"), random_state=self.random_state)
            elif kind == "extra_trees":
                classifier = ExtraTreesClassifier(n_estimators=spec.get("n_estimators", 500),
                    min_samples_leaf=spec.get("min_samples_leaf", 3), max_features=spec.get("max_features", .8),
                    max_depth=spec.get("max_depth"), class_weight=spec.get("class_weight"),
                    random_state=self.random_state, n_jobs=1)
            else:
                classifier = HistGradientBoostingClassifier(max_iter=spec.get("max_iter", 150),
                    max_leaf_nodes=spec.get("max_leaf_nodes", 15),
                    l2_regularization=spec.get("l2_regularization", .1),
                    class_weight=spec.get("class_weight"), random_state=self.random_state)
            model = Pipeline([("pre", _preprocessor(spec)), ("clf", classifier)])
        with threadpool_limits(limits=1):
            model.fit(frame, labels)
        self.model_ = model
        self.classes_ = model.classes_.copy()
        self.n_features_in_ = len(FEATURE_NAMES)
        self.feature_names_in_ = np.asarray(FEATURE_NAMES, dtype=object)
        self.kind_ = kind
        self.training_rows_ = len(frame)
        self.spec_ = spec
        return self

    def predict_proba(self, X):
        check_is_fitted(self, "model_")
        frame = _reviewed_frame(X)
        with threadpool_limits(limits=1):
            if self.kind_ != "svm":
                return self.model_.predict_proba(frame)
            scores = self.model_.decision_function(frame)
        if scores.ndim == 1:
            scores = np.column_stack([-scores, scores])
        exp = np.exp(scores - np.max(scores, axis=1, keepdims=True))
        return exp / exp.sum(axis=1, keepdims=True)

    def predict(self, X):
        return self.classes_[np.argmax(self.predict_proba(X), axis=1)]

    def training_details(self):
        check_is_fitted(self, "model_")
        details = {"kind": self.kind_, "configuration": self.spec_.copy(),
            "raw_feature_names": FEATURE_NAMES.copy(), "training_rows": self.training_rows_,
            "random_state": self.random_state,
            "selected_feature_names": list(self.spec_.get("feature_names", FEATURE_NAMES)),
            "probabilities_calibrated": False,
            "probability_semantics": ("Uncalibrated softmax of OVR decision scores; not calibrated class probabilities"
                                      if self.kind_ == "svm" else "Native estimator class probabilities; not independently calibrated"),
            "numeric_interactions": self.spec_.get("use_interactions", self.spec_.get("numeric_interactions", self.kind_ == "rich_lr")) if self.kind_ != "neural" else False}
        if self.kind_ == "neural":
            details["neural_training"] = self.model_.training_details()
        else:
            classifier = self.model_.named_steps["clf"]
            details["transformed_features"] = int(classifier.n_features_in_)
            if self.kind_ == "rich_lr":
                details["iterations"] = classifier.n_iter_.tolist()
            elif self.kind_ == "svm":
                details["support_vector_counts"] = classifier.n_support_.tolist()
            elif self.kind_ == "extra_trees":
                details["trees"] = len(classifier.estimators_)
            else:
                details["iterations"] = int(classifier.n_iter_)
        return details


def make_base_model(spec, seed=42):
    """Return an unfitted sklearn-compatible estimator with strict raw inputs."""
    if spec.get("kind", "rich_lr") not in SUPPORTED_KINDS:
        raise ValueError(f"Unsupported hybrid base model kind: {spec.get('kind')}")
    return IntakeBaseClassifier(spec=spec, random_state=seed)
