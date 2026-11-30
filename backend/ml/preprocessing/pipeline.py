"""Fold-fitted numeric, categorical and complaint-text preprocessing."""
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .features import (BASE_FEATURE_NAMES, CATEGORY_VALUES, CATEGORICAL_FEATURES,
                       FEATURE_NAMES, NUMERIC_FEATURES, TEXT_FEATURE)


class FeatureSelector(TransformerMixin, BaseEstimator):
    def __init__(self, feature_names):
        self.feature_names = feature_names

    def fit(self, X, y=None):
        return self

    def transform(self, X):
        return X.loc[:, self.feature_names].copy()


class ComplaintVectorizer(TransformerMixin, BaseEstimator):
    """Character ngrams handle local abbreviations without invented symptom flags."""
    def __init__(self, max_features=512):
        self.max_features = max_features

    @staticmethod
    def documents(X):
        return pd.Series(np.asarray(X).reshape(-1)).fillna("").astype(str).map(
            lambda text: text.strip().lower() or "__missing_complaint__").tolist()

    def fit(self, X, y=None):
        self.vectorizer_ = TfidfVectorizer(
            analyzer="char_wb", ngram_range=(3, 5), min_df=2,
            max_features=self.max_features, sublinear_tf=True)
        try:
            self.vectorizer_.fit(self.documents(X))
        except ValueError as exc:
            if "vocabulary" not in str(exc) and "terms remain" not in str(exc):
                raise
            self.vectorizer_.set_params(min_df=1)
            self.vectorizer_.fit(["__missing_complaint__"])
        return self

    def transform(self, X):
        return self.vectorizer_.transform(self.documents(X))


class DenseTextProjection(TransformerMixin, BaseEstimator):
    """SVD dimension adapts to each training fold, including tiny test datasets."""
    def __init__(self, n_components=16, random_state=42):
        self.n_components = n_components
        self.random_state = random_state

    def fit(self, X, y=None):
        count = min(self.n_components, X.shape[0] - 1, X.shape[1] - 1)
        self.svd_ = None
        if count >= 1:
            self.svd_ = TruncatedSVD(n_components=count, random_state=self.random_state)
            self.svd_.fit(X)
        return self

    def transform(self, X):
        return self.svd_.transform(X) if self.svd_ is not None else X.toarray()


def build_numeric_preprocessor(add_indicator=False):
    return Pipeline([
        ("impute", SimpleImputer(strategy="median", keep_empty_features=True,
                                add_indicator=add_indicator)),
        ("scale", StandardScaler()),
    ])


def build_preprocessor(feature_names=None, text_components=None, missing_indicators=True,
                       frozen_encoder=None, clinical_signals=False, text_max_features=512):
    names = FEATURE_NAMES if feature_names is None else feature_names
    branches = []
    numeric = [name for name in names if name in NUMERIC_FEATURES]
    if numeric:
        rich = any(name not in BASE_FEATURE_NAMES for name in names)
        branches.append(("num", build_numeric_preprocessor(add_indicator=rich and missing_indicators), numeric))
    categorical = [name for name in names if name in CATEGORICAL_FEATURES]
    if categorical:
        branches.append(("cat", OneHotEncoder(
            categories=[CATEGORY_VALUES[name] for name in categorical],
            handle_unknown="ignore", sparse_output=False), categorical))
    if TEXT_FEATURE in names:
        steps = [("tfidf", ComplaintVectorizer(max_features=text_max_features))]
        if text_components is not None:
            steps += [("projection", DenseTextProjection(n_components=text_components)),
                      ("scale", StandardScaler())]
        branches.append(("text", Pipeline(steps), [TEXT_FEATURE]))
    if frozen_encoder is not None:
        if not set(frozen_encoder.feature_names) <= set(names):
            raise ValueError("All external encoder inputs must be available as raw predictors")
        branches.append(("transfer", Pipeline([("encoder", frozen_encoder),
                                               ("scale", StandardScaler())]),
                         list(frozen_encoder.feature_names)))
    if clinical_signals:
        from .clinical_signals import ClinicalSignalsTransformer
        branches.append(("clinical", Pipeline([
            ("derive", ClinicalSignalsTransformer()),
            ("impute", SimpleImputer(strategy="constant", fill_value=0, add_indicator=True, keep_empty_features=True)),
            ("scale", StandardScaler()),
        ]), list(names)))
    return ColumnTransformer(branches, sparse_threshold=0.0)


def build_pipeline(classifier, feature_names=None, missing_indicators=True, frozen_encoder=None):
    names = FEATURE_NAMES if feature_names is None else feature_names
    # The MLP owns its inner split and learns all transformers inside that split.
    if getattr(classifier, "handles_preprocessing", False):
        classifier.set_params(missing_indicators=missing_indicators, frozen_encoder=frozen_encoder)
        pre = FeatureSelector(names)
    else:
        pre = build_preprocessor(names, missing_indicators=missing_indicators, frozen_encoder=frozen_encoder)
    return Pipeline([("pre", pre), ("clf", classifier)])
