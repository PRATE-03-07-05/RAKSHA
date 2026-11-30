"""Spline, case-based, hierarchical and generative KTAS research models.

All learned scales, dictionaries, bins and training-support masks are local to
fit(). Only reviewed intake fields are accepted. No deployment or label changes.
"""
import numpy as np
import pandas as pd
from scipy.special import softmax
from sklearn.base import BaseEstimator, ClassifierMixin, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import CategoricalNB, MultinomialNB
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, SplineTransformer
from sklearn.utils.validation import check_is_fitted
from threadpoolctl import threadpool_limits

from ..preprocessing.features import (CATEGORY_VALUES, CLASS_NAMES, FEATURE_NAMES,
                                      NUMERIC_FEATURES, CATEGORICAL_FEATURES)
from ..preprocessing.pipeline import ComplaintVectorizer
from .boosted_intake import FittedBoostedFusion
from .hybrid_models import NumericInteractionsTransformer, WordComplaintVectorizer, make_base_model, NEURAL_CONTROL
from .optimized_neural import _reviewed_frame, _targets

SPECS = [
    {"id": "spline_c03", "family": "spline", "C": .3},
    {"id": "spline_c3", "family": "spline", "C": 3.},
    {"id": "neighbours_k7_text60", "family": "neighbours", "k": 7, "text_weight": .6},
    {"id": "neighbours_k21_text60", "family": "neighbours", "k": 21, "text_weight": .6},
    {"id": "neighbours_k21_text85", "family": "neighbours", "k": 21, "text_weight": .85},
    {"id": "hierarchical_original", "family": "hierarchical", "balanced_gate": False},
    {"id": "hierarchical_balanced_gate", "family": "hierarchical", "balanced_gate": True},
    {"id": "bayes_text05", "family": "bayes", "text_weight": .5},
    {"id": "bayes_text15", "family": "bayes", "text_weight": 1.5},
    {"id": "rich_linear_control", "family": "rich_linear"},
    {"id": "neural_control", "family": "neural"},
]
POLICIES = [{"id": s["id"], "members": [s["id"]]} for s in SPECS] + [
    {"id": "spline_neighbours_mean", "members": ["spline_c3", "neighbours_k21_text60"]},
    {"id": "spline_hierarchy_bayes_mean", "members": ["spline_c3", "hierarchical_original", "bayes_text05"]},
    {"id": "spline_neural_mean", "members": ["spline_c3", "neural_control"]},
]


def reviewed(X):
    frame = _reviewed_frame(X)
    frame[NUMERIC_FEATURES] = frame[NUMERIC_FEATURES].apply(pd.to_numeric, errors="raise").astype(float)
    if np.isinf(frame[NUMERIC_FEATURES].to_numpy()).any():
        raise ValueError("Infinite intake values")
    return frame


def labels(y, rows):
    values = _targets(y, rows).astype(str)
    if set(values) != set(CLASS_NAMES):
        raise ValueError("Alternative training requires all five original expert-KTAS levels")
    return values


class SupportedSplineBasis(TransformerMixin, BaseEstimator):
    """Ignore training-constant values/flags, including entirely absent fields."""
    def __init__(self, n_knots=5):
        self.n_knots = n_knots

    def fit(self, X, y=None):
        values = np.asarray(X, dtype=float)
        self.n_features_in_ = values.shape[1]
        self.imputer_ = SimpleImputer(strategy="median", keep_empty_features=True).fit(values)
        imputed = self.imputer_.transform(values)
        self.variable_ = np.array([np.unique(imputed[:, i]).size > 1 for i in range(values.shape[1])])
        missing = np.isnan(values)
        self.variable_missing_ = missing.any(axis=0) & ~missing.all(axis=0)
        self.splines_ = None
        if self.variable_.any():
            self.splines_ = SplineTransformer(n_knots=self.n_knots, degree=3, knots="uniform",
                extrapolation="constant", include_bias=False).fit(imputed[:, self.variable_])
        return self

    def transform(self, X):
        check_is_fitted(self, "variable_")
        values = np.asarray(X, dtype=float)
        if values.shape[1] != self.n_features_in_:
            raise ValueError("Spline input schema changed")
        parts = [np.zeros((len(values), 0))]
        if self.splines_ is not None:
            parts.append(self.splines_.transform(self.imputer_.transform(values)[:, self.variable_]))
        parts.append(np.isnan(values)[:, self.variable_missing_].astype(float))
        return np.column_stack(parts)


def additive_preprocessor():
    return ColumnTransformer([
        ("numeric", SupportedSplineBasis(), NUMERIC_FEATURES),
        ("categories", OneHotEncoder(categories=[CATEGORY_VALUES[n] for n in CATEGORICAL_FEATURES],
            handle_unknown="ignore", sparse_output=True), CATEGORICAL_FEATURES),
        ("characters", ComplaintVectorizer(max_features=2048), ["chief_complaint"]),
        ("words", WordComplaintVectorizer(max_features=1024), ["chief_complaint"]),
        ("interactions", Pipeline([("derive", NumericInteractionsTransformer()),
                                   ("spline", SupportedSplineBasis(n_knots=4))]), FEATURE_NAMES),
    ], sparse_threshold=1.)


class AdditiveIntakeClassifier(ClassifierMixin, BaseEstimator):
    def __init__(self, C=1., hierarchical=False, balanced_gate=False, random_state=42):
        self.C, self.hierarchical, self.balanced_gate, self.random_state = C, hierarchical, balanced_gate, random_state

    def _head(self, balanced=False):
        return LogisticRegression(C=self.C, max_iter=2000, class_weight="balanced" if balanced else None,
                                  random_state=self.random_state)

    def fit(self, X, y):
        frame = reviewed(X)
        y = labels(y, len(frame))
        self.classes_ = np.asarray(CLASS_NAMES)
        self.preprocessor_ = additive_preprocessor()
        with threadpool_limits(limits=1):
            values = self.preprocessor_.fit_transform(frame)
            if self.hierarchical:
                urgent = np.isin(y, ["1", "2"])
                self.gate_ = self._head(self.balanced_gate).fit(values, urgent.astype(int))
                self.urgent_ = self._head().fit(values[urgent], y[urgent])
                self.other_ = self._head().fit(values[~urgent], y[~urgent])
            else:
                self.model_ = self._head().fit(values, y)
        self.transformed_features_, self.training_rows_ = values.shape[1], len(frame)
        return self

    def predict_proba(self, X):
        check_is_fitted(self, "preprocessor_")
        with threadpool_limits(limits=1):
            values = self.preprocessor_.transform(reviewed(X))
            if not self.hierarchical:
                raw = self.model_.predict_proba(values)
                return raw[:, [list(self.model_.classes_).index(c) for c in CLASS_NAMES]]
            gate = self.gate_.predict_proba(values)[:, list(self.gate_.classes_).index(1)]
            result = np.zeros((values.shape[0], 5))
            for head, branch_mass in [(self.urgent_, gate), (self.other_, 1-gate)]:
                conditional = head.predict_proba(values)
                for i, label in enumerate(head.classes_):
                    result[:, CLASS_NAMES.index(label)] = branch_mass * conditional[:, i]
            return result

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]

    def training_details(self):
        basis = self.preprocessor_.named_transformers_["numeric"]
        heads = [self.gate_, self.urgent_, self.other_] if self.hierarchical else [self.model_]
        return {"family": "hierarchical_additive" if self.hierarchical else "additive_spline_logistic",
            "training_rows": self.training_rows_, "transformed_features": self.transformed_features_,
            "supported_numeric_features": [n for n, keep in zip(NUMERIC_FEATURES, basis.variable_) if keep],
            "variable_missingness_features": [n for n, keep in zip(NUMERIC_FEATURES, basis.variable_missing_) if keep],
            "head_iterations": [h.n_iter_.tolist() for h in heads], "C": self.C, "balanced_gate": self.balanced_gate,
            "hierarchy": "P(class)=P(urgent branch)*P(class|branch)" if self.hierarchical else None,
            "spline_degree": 3, "spline_knots": 5, "extrapolation": "constant", "probabilities_calibrated": False}


class MixedIntakeNeighbours(ClassifierMixin, BaseEstimator):
    def __init__(self, n_neighbors=21, text_weight=.6, temperature=.15):
        self.n_neighbors, self.text_weight, self.temperature = n_neighbors, text_weight, temperature

    def fit(self, X, y):
        frame = reviewed(X)
        self.y_ = labels(y, len(frame))
        if self.n_neighbors < 1 or not 0 <= self.text_weight <= 1 or self.temperature <= 0:
            raise ValueError("Invalid case-based hyperparameters")
        self.classes_ = np.asarray(CLASS_NAMES)
        self.numeric_ = frame[NUMERIC_FEATURES].to_numpy(float)
        self.support_ = np.array([len(np.unique(v[np.isfinite(v)])) > 1 for v in self.numeric_.T])
        self.scale_ = np.ones(len(NUMERIC_FEATURES))
        for i in np.flatnonzero(self.support_):
            values = self.numeric_[:, i]
            values = values[np.isfinite(values)]
            q25, q75 = np.quantile(values, [.25, .75])
            self.scale_[i] = (q75-q25) if q75 > q25 else max(float(np.ptp(values)), 1.)
        self.categories_ = frame[CATEGORICAL_FEATURES].fillna("UNKNOWN").astype(str).to_numpy()
        self.cat_support_ = np.array([len(set(v)-{"UNKNOWN"}) > 1 for v in self.categories_.T])
        self.text_ = ComplaintVectorizer(max_features=2048).fit(frame[["chief_complaint"]])
        self.text_matrix_ = self.text_.transform(frame[["chief_complaint"]])
        self.text_present_ = frame.chief_complaint.fillna("").astype(str).str.strip().ne("").to_numpy()
        self.prior_ = np.asarray([(self.y_ == c).mean() for c in CLASS_NAMES])
        return self

    def _distances(self, frame):
        numeric = frame[NUMERIC_FEATURES].to_numpy(float)
        total = np.zeros((len(frame), len(self.y_)))
        shared = np.zeros_like(total)
        for i in np.flatnonzero(self.support_):
            known = np.isfinite(numeric[:, i, None]) & np.isfinite(self.numeric_[None, :, i])
            difference = np.minimum(1., np.abs(numeric[:, i, None]-self.numeric_[None, :, i])/self.scale_[i])
            total += np.where(known, difference, 0.)
            shared += known
        categories = frame[CATEGORICAL_FEATURES].fillna("UNKNOWN").astype(str).to_numpy()
        for i in np.flatnonzero(self.cat_support_):
            known = (categories[:, i, None] != "UNKNOWN") & (self.categories_[None, :, i] != "UNKNOWN")
            total += known & (categories[:, i, None] != self.categories_[None, :, i])
            shared += known
        structured = np.divide(total, shared, out=np.ones_like(total), where=shared > 0)
        similarity = (self.text_.transform(frame[["chief_complaint"]]) @ self.text_matrix_.T).toarray()
        present = frame.chief_complaint.fillna("").astype(str).str.strip().ne("").to_numpy()
        text_known = present[:, None] & self.text_present_[None, :]
        distance = np.where(text_known, (1-self.text_weight)*structured + self.text_weight*(1-np.clip(similarity, 0, 1)), structured)
        support_count = max(1, int(self.support_.sum()+self.cat_support_.sum()))
        return distance + .1*(1-shared/support_count)

    def predict_proba(self, X):
        check_is_fitted(self, "y_")
        frame = reviewed(X)
        predictions = []
        for start in range(0, len(frame), 256):
            distances = self._distances(frame.iloc[start:start+256])
            idx = np.argsort(distances, axis=1, kind="stable")[:, :min(self.n_neighbors, len(self.y_))]
            weights = np.exp(-np.take_along_axis(distances, idx, axis=1)/self.temperature)
            votes = np.column_stack([(weights * (self.y_[idx] == c)).sum(axis=1) for c in CLASS_NAMES])
            votes += .01*self.prior_
            predictions.append(votes/votes.sum(axis=1, keepdims=True))
        return np.concatenate(predictions)

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]

    def training_details(self):
        return {"family": "mixed_distance_neighbours", "training_rows": len(self.y_), "neighbours": self.n_neighbors,
            "text_weight": self.text_weight, "temperature": self.temperature, "overlap_penalty": .1,
            "supported_numeric_features": [n for n, keep in zip(NUMERIC_FEATURES, self.support_) if keep],
            "vocabulary_size": len(self.text_.vectorizer_.vocabulary_), "imputed_normal_values": False,
            "probabilities_calibrated": False, "checkpoint_retains_training_intake_records": True}


class BinnedIntakeBayes(ClassifierMixin, BaseEstimator):
    def __init__(self, text_weight=.5):
        self.text_weight = text_weight

    def _bins(self, frame):
        columns = []
        for name, edges in self.edges_.items():
            values = frame[name].to_numpy(float)
            columns.append(np.where(np.isnan(values), 8, np.searchsorted(edges, values, side="right")))
        for name in CATEGORICAL_FEATURES:
            codes = {value: i for i, value in enumerate(CATEGORY_VALUES[name])}
            columns.append(frame[name].fillna("UNKNOWN").map(codes).fillna(codes["UNKNOWN"]).to_numpy(int))
        return np.column_stack(columns)

    def fit(self, X, y):
        frame = reviewed(X)
        y = labels(y, len(frame))
        self.classes_ = np.asarray(CLASS_NAMES)
        self.edges_ = {}
        for name in NUMERIC_FEATURES:
            values = frame[name].dropna().to_numpy()
            if np.unique(values).size > 1:
                self.edges_[name] = np.unique(np.quantile(values, np.linspace(0, 1, 9)[1:-1]))
        self.structured_ = CategoricalNB(alpha=1., min_categories=[9]*len(self.edges_) +
            [len(CATEGORY_VALUES[n]) for n in CATEGORICAL_FEATURES]).fit(self._bins(frame), y)
        self.vocabulary_ = CountVectorizer(ngram_range=(1, 2), min_df=2, max_features=1024)
        documents = ComplaintVectorizer.documents(frame[["chief_complaint"]])
        try:
            counts = self.vocabulary_.fit_transform(documents)
        except ValueError as exc:
            if "vocabulary" not in str(exc) and "terms remain" not in str(exc):
                raise
            self.vocabulary_.set_params(min_df=1)
            self.vocabulary_.fit(["missingcomplaint"])
            counts = self.vocabulary_.transform(documents)
        self.text_ = MultinomialNB(alpha=1.).fit(counts, y)
        self.training_rows_ = len(frame)
        return self

    def predict_proba(self, X):
        check_is_fitted(self, "structured_")
        frame = reviewed(X)
        structured = self.structured_.predict_log_proba(self._bins(frame))
        text = self.text_.predict_log_proba(self.vocabulary_.transform(ComplaintVectorizer.documents(frame[["chief_complaint"]])))
        # Subtract the text prior to avoid counting the same class prior twice.
        combined = structured + self.text_weight*(text-self.text_.class_log_prior_)
        raw = softmax(combined, axis=1)
        return raw[:, [list(self.structured_.classes_).index(c) for c in CLASS_NAMES]]

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]

    def training_details(self):
        return {"family": "binned_vital_and_text_naive_bayes", "training_rows": self.training_rows_,
            "quantile_bins": 8, "separate_missing_bin": 8, "supported_numeric_features": list(self.edges_),
            "vocabulary_size": len(self.vocabulary_.vocabulary_), "text_weight": self.text_weight,
            "class_prior_counted_once": True, "probabilities_calibrated": False}


def make_model(spec, seed=42):
    family = spec["family"]
    if family == "spline":
        return AdditiveIntakeClassifier(C=spec["C"], random_state=seed)
    if family == "hierarchical":
        return AdditiveIntakeClassifier(C=1., hierarchical=True, balanced_gate=spec["balanced_gate"], random_state=seed)
    if family == "neighbours":
        return MixedIntakeNeighbours(n_neighbors=spec["k"], text_weight=spec["text_weight"])
    if family == "bayes":
        return BinnedIntakeBayes(text_weight=spec["text_weight"])
    if family == "rich_linear":
        return make_base_model({"kind": "rich_lr", "C": 3.}, seed)
    if family == "neural":
        return make_base_model({"kind": "neural", "neural_spec": NEURAL_CONTROL}, seed)
    raise ValueError("Unknown alternative model family")


class FittedAlternativeFusion(FittedBoostedFusion):
    """Fixed probability fusion; no boosted-tree dependency is required."""
