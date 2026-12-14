"""Research-only intake neural models and fixed-seed probability ensembles.

All preprocessing is learned from the rows passed to ``fit``. Model selection
and held-out evaluation belong to the experiment runner, never these classes.
No KTAS labels, site metadata or source row identifiers are accepted as inputs.
"""
import inspect
import warnings

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.exceptions import ConvergenceWarning
from sklearn.neural_network import MLPClassifier
from sklearn.utils.validation import check_is_fitted
from threadpoolctl import threadpool_limits

from ..preprocessing.features import FEATURE_NAMES
from ..preprocessing.pipeline import build_preprocessor
from .neural_network import BalancedMLPClassifier
from .weighting import class_loss_weights


def _reviewed_frame(X):
    if (not isinstance(X, pd.DataFrame) or not X.columns.is_unique
            or len(X.columns) != len(FEATURE_NAMES) or set(X.columns) != set(FEATURE_NAMES)):
        raise ValueError("Neural intake requires exactly the reviewed FEATURE_NAMES; targets and metadata are excluded")
    return X.loc[:, FEATURE_NAMES].copy()


def _targets(y, rows):
    values = np.asarray(y)
    if values.ndim != 1 or len(values) != rows or pd.isna(values).any():
        raise ValueError("Training labels must be a complete one-dimensional array matching the intake rows")
    return values


class LBFGSIntakeClassifier(ClassifierMixin, BaseEstimator):
    """A full-batch MLP; outer training CV must choose its regularization."""

    handles_preprocessing = True

    def __init__(self, hidden_layer_sizes=(32,), alpha=1., activation="tanh",
                 text_components=64, text_max_features=512, clinical_signals=True,
                 weight_power=0., weight_cap=4., max_iter=600, random_state=42):
        self.hidden_layer_sizes = hidden_layer_sizes
        self.alpha = alpha
        self.activation = activation
        self.text_components = text_components
        self.text_max_features = text_max_features
        self.clinical_signals = clinical_signals
        self.weight_power = weight_power
        self.weight_cap = weight_cap
        self.max_iter = max_iter
        self.random_state = random_state

    def fit(self, X, y):
        frame = _reviewed_frame(X)
        labels = _targets(y, len(frame))
        # This also validates the requested power/cap when weighting is disabled.
        weights, class_weights = class_loss_weights(labels, self.weight_power, self.weight_cap)
        weighted = self.weight_power > 0
        if weighted and "sample_weight" not in inspect.signature(MLPClassifier.fit).parameters:
            raise ValueError("Weighted L-BFGS neural training requires scikit-learn >=1.7")
        self.preprocessor_ = build_preprocessor(FEATURE_NAMES, text_components=self.text_components,
            clinical_signals=self.clinical_signals, text_max_features=self.text_max_features)
        self.network_ = MLPClassifier(hidden_layer_sizes=self.hidden_layer_sizes,
            activation=self.activation, solver="lbfgs", alpha=self.alpha,
            max_iter=self.max_iter, max_fun=20000, tol=1e-5, random_state=self.random_state)
        with threadpool_limits(limits=1):
            transformed = self.preprocessor_.fit_transform(frame)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ConvergenceWarning)
                if weighted:
                    self.network_.fit(transformed, labels, sample_weight=weights)
                else:
                    self.network_.fit(transformed, labels)
        self.convergence_warnings_ = [str(w.message) for w in caught
                                      if issubclass(w.category, ConvergenceWarning)]
        # Preserve unrelated warnings rather than hiding them as a side effect
        # of recording the optimizer's convergence diagnostics.
        for warning in caught:
            if not issubclass(warning.category, ConvergenceWarning):
                warnings.warn_explicit(warning.message, warning.category, warning.filename, warning.lineno)
        self.converged_ = not self.convergence_warnings_
        self.classes_ = self.network_.classes_.copy()
        self.n_features_in_ = len(FEATURE_NAMES)
        self.feature_names_in_ = np.asarray(FEATURE_NAMES, dtype=object)
        self.n_iter_ = int(self.network_.n_iter_)
        self.full_class_weights_ = class_weights if weighted else None
        self.training_rows_ = len(frame)
        return self

    def predict_proba(self, X):
        check_is_fitted(self, "classes_")
        frame = _reviewed_frame(X)
        with threadpool_limits(limits=1):
            return self.network_.predict_proba(self.preprocessor_.transform(frame))

    def predict(self, X):
        return self.classes_[np.argmax(self.predict_proba(X), axis=1)]

    def training_details(self):
        check_is_fitted(self, "classes_")
        return {"architecture": [self.network_.coefs_[0].shape[0], *self.hidden_layer_sizes, len(self.classes_)],
            "parameter_count": int(sum(w.size for w in self.network_.coefs_)
                                   + sum(b.size for b in self.network_.intercepts_)),
            "optimizer": "lbfgs", "hidden_activation": self.activation,
            "output_activation": self.network_.out_activation_, "l2_alpha": self.alpha,
            "text_components": self.text_components, "text_max_features": self.text_max_features,
            "clinical_signal_features": self.clinical_signals, "raw_feature_names": FEATURE_NAMES.copy(),
            "class_loss_weight_power": self.weight_power, "class_loss_weight_cap": self.weight_cap,
            "full_training_class_weights": self.full_class_weights_,
            "class_loss_weights": self.full_class_weights_, "refit_training_rows": self.training_rows_,
            "loss": float(self.network_.loss_), "iterations": self.n_iter_,
            "max_iterations": self.max_iter, "converged": self.converged_,
            "convergence_warnings": self.convergence_warnings_.copy(),
            "early_stopping": False, "random_state": self.random_state}


class NeuralProbabilityEnsemble(ClassifierMixin, BaseEstimator):
    """Average every predeclared seed's probabilities; never pick a best seed."""

    handles_preprocessing = True

    def __init__(self, base_spec=None, seeds=(42, 73, 101)):
        self.base_spec = base_spec
        self.seeds = seeds

    def fit(self, X, y):
        frame = _reviewed_frame(X)
        labels = _targets(y, len(frame))
        if not self.seeds or any(not isinstance(seed, (int, np.integer)) for seed in self.seeds):
            raise ValueError("The ensemble requires a nonempty sequence of fixed integer seeds")
        if len(set(self.seeds)) != len(self.seeds):
            raise ValueError("Ensemble seeds must be distinct; duplicated members do not add diversity")
        base = {"kind": "adam"} if self.base_spec is None else dict(self.base_spec)
        if base.get("kind", "adam") == "ensemble":
            raise ValueError("Recursive neural ensembles are not supported")
        self.classes_ = np.unique(labels)
        self.n_features_in_ = len(FEATURE_NAMES)
        self.feature_names_in_ = np.asarray(FEATURE_NAMES, dtype=object)
        self.seeds_ = tuple(int(seed) for seed in self.seeds)
        self.models_ = []
        for seed in self.seeds_:
            member = candidate_model(base, seed)
            member.fit(frame, labels)
            if set(member.classes_) != set(self.classes_):
                raise ValueError("Every ensemble member must retain all training classes")
            self.models_.append(member)
        return self

    def predict_proba(self, X):
        check_is_fitted(self, "models_")
        frame = _reviewed_frame(X)
        aligned = []
        for member in self.models_:
            columns = [list(member.classes_).index(cls) for cls in self.classes_]
            aligned.append(member.predict_proba(frame)[:, columns])
        return np.mean(aligned, axis=0)

    def predict(self, X):
        return self.classes_[np.argmax(self.predict_proba(X), axis=1)]

    def training_details(self):
        check_is_fitted(self, "models_")
        details = [member.training_details() for member in self.models_]
        return {"optimizer": "fixed-seed probability ensemble", "ensemble_seeds": list(self.seeds_),
            "member_count": len(self.models_), "members": details,
            "parameter_count": sum(member["parameter_count"] for member in details),
            "raw_feature_names": FEATURE_NAMES.copy(),
            "aggregation": "Equal mean of class-aligned probabilities; all fixed seeds included"}


def candidate_model(spec, seed=42):
    """Construct a predeclared research candidate without fitting anything."""
    kind = spec.get("kind", "adam")
    if kind == "ensemble":
        return NeuralProbabilityEnsemble(base_spec=spec.get("base_spec"), seeds=tuple(spec.get("seeds", [42, 73, 101])))
    if kind == "lbfgs":
        return LBFGSIntakeClassifier(hidden_layer_sizes=tuple(spec.get("layers", [32])),
            alpha=spec.get("alpha", 1.), activation=spec.get("activation", "tanh"),
            text_components=spec.get("text_components", 64), text_max_features=spec.get("text_max_features", 512),
            clinical_signals=spec.get("clinical_signals", True), weight_power=spec.get("weight_power", 0.),
            weight_cap=spec.get("weight_cap", 4.), max_iter=spec.get("max_iter", 600), random_state=seed)
    if kind == "adam":
        weighted = spec.get("weight_power", 0.) > 0 or spec.get("urgent_weight", 1.) > 1
        return BalancedMLPClassifier(hidden_layer_sizes=tuple(spec.get("layers", [128, 64])),
            alpha=spec.get("alpha", .1), activation=spec.get("activation", "tanh"), solver="adam",
            learning_rate_init=spec.get("lr", .0005), balance_strength=spec.get("balance", 0. if weighted else .5),
            text_components=spec.get("text_components", 64), text_max_features=spec.get("text_max_features", 512),
            weight_power=spec.get("weight_power", 0.), weight_cap=spec.get("weight_cap", 4.),
            urgent_weight=spec.get("urgent_weight", 1.), clinical_signals=spec.get("clinical_signals", True),
            initialization=spec.get("initialization", "glorot"),
            max_epochs=spec.get("max_epochs", 250), patience=spec.get("patience", 25),
            group_early_stopping=spec.get("group_early_stopping", True), random_state=seed)
    raise ValueError(f"Unknown neural research candidate kind: {kind}")
