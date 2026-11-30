"""MLP with isolated early stopping; original resampling supports sklearn 1.6+.

The neural-network/backpropagation implementation is sklearn's MLPClassifier.
Weighted loss requires sklearn >=1.7. This estimator controls training exposure,
initialization, validation and full-training refit.
"""
from math import ceil
import inspect

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.metrics import log_loss
from sklearn.model_selection import StratifiedGroupKFold, train_test_split
from sklearn.neural_network import MLPClassifier
from sklearn.utils.validation import check_array, check_is_fitted, check_X_y
from threadpoolctl import threadpool_limits

from ..preprocessing.pipeline import build_numeric_preprocessor, build_preprocessor


def balanced_indices(y, rng, strength=1.0):
    """Bootstrap minority training rows; never generate new clinical values."""
    classes, counts = np.unique(y, return_counts=True)
    maximum = int(counts.max())
    indices = np.concatenate([
        rng.choice(np.flatnonzero(y == cls),
                   size=int(ceil(count + strength * (maximum - count))),
                   replace=strength > 0 and count < maximum)
        for cls, count in zip(classes, counts)
    ])
    rng.shuffle(indices)
    return indices


class BalancedMLPClassifier(ClassifierMixin, BaseEstimator):
    """Incremental MLP; choose epochs on original, unresampled validation data."""

    handles_preprocessing = True

    def __init__(self, hidden_layer_sizes=(16, 8), alpha=0.01,
                 learning_rate_init=0.001, batch_size=64, max_epochs=400,
                 patience=30, validation_fraction=0.15, tol=0.0001,
                 random_state=42, balance_strength=1.0, text_components=16,
                 missing_indicators=True, frozen_encoder=None, activation="relu",
                 solver="adam", momentum=0.9, nesterovs_momentum=True,
                 weight_power=0., weight_cap=4., urgent_weight=1.,
                 initialization="glorot", clinical_signals=False,
                 text_max_features=512, group_early_stopping=False):
        self.hidden_layer_sizes = hidden_layer_sizes
        self.alpha = alpha
        self.learning_rate_init = learning_rate_init
        self.batch_size = batch_size
        self.max_epochs = max_epochs
        self.patience = patience
        self.validation_fraction = validation_fraction
        self.tol = tol
        self.random_state = random_state
        self.balance_strength = balance_strength
        self.text_components = text_components
        self.missing_indicators = missing_indicators
        self.frozen_encoder = frozen_encoder
        self.activation = activation
        self.solver = solver
        self.momentum = momentum
        self.nesterovs_momentum = nesterovs_momentum
        self.weight_power = weight_power
        self.weight_cap = weight_cap
        self.urgent_weight = urgent_weight
        self.initialization = initialization
        self.clinical_signals = clinical_signals
        self.text_max_features = text_max_features
        self.group_early_stopping = group_early_stopping

    def __setstate__(self, state):
        super().__setstate__(state)
        # Preserve sklearn cloning/inspection of previously saved research models.
        for name, default in {"activation": "relu", "solver": "adam", "momentum": .9,
                              "nesterovs_momentum": True, "frozen_encoder": None,
                              "missing_indicators": True, "weight_power": 0., "weight_cap": 4.,
                              "urgent_weight": 1., "initialization": "glorot", "clinical_signals": False,
                              "text_max_features": 512, "group_early_stopping": False}.items():
            if not hasattr(self, name):
                setattr(self, name, default)

    def _new_network(self):
        from .weighting import HeInitializedMLPClassifier
        network_type = HeInitializedMLPClassifier if self.initialization == "he_normal" else MLPClassifier
        return network_type(
            hidden_layer_sizes=self.hidden_layer_sizes, activation=self.activation,
            solver=self.solver, alpha=self.alpha, learning_rate_init=self.learning_rate_init,
            batch_size=self.batch_size, max_iter=1, early_stopping=False,
            random_state=self.random_state, shuffle=True, momentum=self.momentum,
            nesterovs_momentum=self.nesterovs_momentum,
        )

    def _epoch(self, network, X, y, rng):
        rows = balanced_indices(y, rng, self.balance_strength)
        network.batch_size = min(self.batch_size, len(rows))
        if self.weight_power > 0 or self.urgent_weight > 1:
            from .weighting import class_loss_weights
            weights, _ = class_loss_weights(y, self.weight_power, self.weight_cap, self.urgent_weight)
            network.partial_fit(X[rows], y[rows], classes=self.classes_, sample_weight=weights[rows])
        else:
            network.partial_fit(X[rows], y[rows], classes=self.classes_)
        return float(network.loss_)

    def fit(self, X, y):
        if self.initialization not in {"glorot", "he_normal"} or (self.initialization == "he_normal" and self.activation != "relu"):
            raise ValueError("He-normal requires ReLU; supported initializers are glorot/he_normal")
        if not 0 <= self.weight_power <= 1 or not np.isfinite(self.weight_cap) or self.weight_cap < 1 or not np.isfinite(self.urgent_weight) or self.urgent_weight < 1:
            raise ValueError("Invalid class loss weight settings")
        if self.weight_power > 0 or self.urgent_weight > 1:
            if self.balance_strength != 0:
                raise ValueError("Use either class loss weights or class resampling, not both")
            if "sample_weight" not in inspect.signature(MLPClassifier.partial_fit).parameters:
                raise ValueError("Weighted neural training requires scikit-learn >=1.7; original resampling remains supported")
        if self.activation not in {"relu", "tanh", "logistic", "identity"}:
            raise ValueError("Unsupported hidden activation")
        if self.solver not in {"adam", "sgd"}:
            raise ValueError("Epoch-isolated incremental training supports Adam or SGD")
        self.raw_dataframe_ = isinstance(X, pd.DataFrame)
        if self.raw_dataframe_:
            X, y = X.copy(), np.asarray(y)
            if len(X) != len(y):
                raise ValueError("Feature and target row counts differ")
            self.input_feature_names_ = list(X.columns)
        else:
            X, y = check_X_y(X, y, dtype=float, ensure_all_finite="allow-nan")
            self.input_feature_names_ = None
        self.classes_, counts = np.unique(y, return_counts=True)
        self.n_features_in_ = X.shape[1]
        if len(self.classes_) < 2 or counts.min() < 2:
            raise ValueError("MLP early stopping requires at least two examples per class")
        if (self.max_epochs < 1 or self.patience < 1 or self.batch_size < 1
                or self.tol < 0 or not 0 < self.validation_fraction < 1
                or not 0 <= self.balance_strength <= 1):
            raise ValueError("Invalid MLP epoch, batch, patience or validation settings")
        n_validation = max(len(self.classes_), ceil(len(y) * self.validation_fraction))
        if len(y) - n_validation < len(self.classes_):
            raise ValueError("Not enough training rows for a stratified MLP validation split")
        self.selection_train_indices_, self.validation_indices_ = train_test_split(
            np.arange(len(y)), test_size=n_validation, stratify=y,
            random_state=self.random_state)
        if self.group_early_stopping:
            if not self.raw_dataframe_:
                raise ValueError("Grouped neural early stopping requires named raw intake fields")
            groups = pd.util.hash_pandas_object(X.fillna("__MISSING__").astype(str), index=False).to_numpy()
            if np.intersect1d(groups[self.selection_train_indices_], groups[self.validation_indices_]).size:
                folds = min(int(counts.min()), max(2, round(1 / self.validation_fraction)))
                splitter = StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=self.random_state)
                for inner_idx, val_idx in splitter.split(X, y, groups):
                    if (set(y[val_idx]) == set(self.classes_) and set(y[inner_idx]) == set(self.classes_)
                            and np.unique(y[inner_idx], return_counts=True)[1].min() >= 2):
                        self.selection_train_indices_, self.validation_indices_ = inner_idx, val_idx
                        break
                else:
                    raise ValueError("Cannot form group-disjoint neural early-stopping partitions with all classes")
            self.inner_validation_group_overlap_ = int(np.intersect1d(
                groups[self.selection_train_indices_], groups[self.validation_indices_]).size)
        inner_X = X.iloc[self.selection_train_indices_] if self.raw_dataframe_ else X[self.selection_train_indices_]
        val_X = X.iloc[self.validation_indices_] if self.raw_dataframe_ else X[self.validation_indices_]
        inner_y, val_y = y[self.selection_train_indices_], y[self.validation_indices_]
        from .weighting import class_loss_weights
        if self.weight_power > 0 or self.urgent_weight > 1:
            _, self.inner_class_weights_ = class_loss_weights(inner_y, self.weight_power, self.weight_cap, self.urgent_weight)
            _, self.full_class_weights_ = class_loss_weights(y, self.weight_power, self.weight_cap, self.urgent_weight)
        else:
            self.inner_class_weights_, self.full_class_weights_ = None, None

        with threadpool_limits(limits=1):
            # Split ORIGINAL observations before preprocessing or oversampling.
            inner_pre = self._preprocessor()
            inner_X = inner_pre.fit_transform(inner_X)
            val_X = inner_pre.transform(val_X)
            network = self._new_network()
            rng = np.random.default_rng(self.random_state)
            self.early_stopping_loss_curve_, self.validation_loss_curve_ = [], []
            self.best_validation_loss_, self.best_epoch_ = float("inf"), 0
            stale = 0
            for epoch in range(1, self.max_epochs + 1):
                loss = self._epoch(network, inner_X, inner_y, rng)
                validation_loss = float(log_loss(val_y, network.predict_proba(val_X),
                                                 labels=self.classes_))
                if not np.isfinite(loss) or not np.isfinite(validation_loss):
                    raise ValueError("Non-finite neural-network loss")
                self.early_stopping_loss_curve_.append(loss)
                self.validation_loss_curve_.append(validation_loss)
                if validation_loss < self.best_validation_loss_ - self.tol:
                    self.best_validation_loss_ = validation_loss
                    self.best_epoch_, stale = epoch, 0
                else:
                    stale += 1
                if stale >= self.patience:
                    break

            # Refit fresh weights and preprocessing on all outer training rows
            # for the epoch count selected above. Outer CV/test rows stay unseen.
            self.preprocessor_ = self._preprocessor()
            full_X = self.preprocessor_.fit_transform(X)
            self.network_ = self._new_network()
            rng = np.random.default_rng(self.random_state)
            self.loss_curve_ = [self._epoch(self.network_, full_X, y, rng)
                                for _ in range(self.best_epoch_)]

        self.epochs_searched_ = len(self.validation_loss_curve_)
        self.n_iter_ = self.best_epoch_
        self.class_counts_ = {str(cls): int(n) for cls, n in zip(self.classes_, counts)}
        return self

    def _preprocessor(self):
        return (build_preprocessor(self.input_feature_names_, text_components=self.text_components,
                                   missing_indicators=getattr(self, "missing_indicators", True),
                                   frozen_encoder=getattr(self, "frozen_encoder", None),
                                   clinical_signals=getattr(self, "clinical_signals", False),
                                   text_max_features=getattr(self, "text_max_features", 512))
                if self.raw_dataframe_ else build_numeric_preprocessor())

    def predict_proba(self, X):
        check_is_fitted(self, "network_")
        if self.raw_dataframe_:
            if not isinstance(X, pd.DataFrame):
                raise ValueError("Multimodal network requires named intake fields")
            X = X.loc[:, self.input_feature_names_]
        else:
            X = check_array(X, dtype=float, ensure_all_finite="allow-nan")
        if X.shape[1] != self.n_features_in_:
            raise ValueError("Neural-network input feature count changed")
        return self.network_.predict_proba(self.preprocessor_.transform(X))

    def predict(self, X):
        return self.classes_[np.argmax(self.predict_proba(X), axis=1)]

    def training_details(self):
        check_is_fitted(self, "network_")
        return {
            "architecture": [self.network_.coefs_[0].shape[0], *self.hidden_layer_sizes, len(self.classes_)],
            "raw_feature_names": self.input_feature_names_,
            "text_components": self.text_components if self.raw_dataframe_ else None,
            "text_max_features": self.text_max_features if self.raw_dataframe_ else None,
            "group_early_stopping": self.group_early_stopping,
            "inner_validation_group_overlap": getattr(self, "inner_validation_group_overlap_", None),
            "missing_indicators": getattr(self, "missing_indicators", True),
            "external_frozen_encoder": getattr(self, "frozen_encoder", None) is not None,
            "clinical_signal_features": getattr(self, "clinical_signals", False),
            "weight_initialization": getattr(self, "initialization", "glorot"),
            "class_loss_weight_power": getattr(self, "weight_power", 0.),
            "class_loss_weight_cap": getattr(self, "weight_cap", 4.),
            "urgent_class_multiplier": getattr(self, "urgent_weight", 1.),
            "inner_training_class_weights": getattr(self, "inner_class_weights_", None),
            "full_training_class_weights": getattr(self, "full_class_weights_", None),
            "parameter_count": int(sum(w.size for w in self.network_.coefs_)
                                   + sum(b.size for b in self.network_.intercepts_)),
            "hidden_activation": self.network_.activation, "output_activation": self.network_.out_activation_,
            "optimizer": self.network_.solver, "learning_rate": self.learning_rate_init,
            "momentum": self.network_.momentum if self.network_.solver == "sgd" else None,
            "nesterovs_momentum": self.network_.nesterovs_momentum if self.network_.solver == "sgd" else None,
            "l2_alpha": self.alpha, "batch_size": self.batch_size,
            "max_epochs": self.max_epochs, "patience": self.patience,
            "minimum_loss_improvement": self.tol,
            "validation_fraction": self.validation_fraction,
            "epochs_searched": self.epochs_searched_, "selected_epoch": self.best_epoch_,
            "best_validation_log_loss": self.best_validation_loss_,
            "stopped_early": self.epochs_searched_ < self.max_epochs,
            "inner_training_rows": len(self.selection_train_indices_),
            "inner_validation_rows": len(self.validation_indices_),
            "refit_training_rows": sum(self.class_counts_.values()),
            "class_counts_before_resampling": self.class_counts_,
            "balance_strength": self.balance_strength,
            "balancing": ("Training-only capped class loss weights, mean row weight one; no resampling"
                          if self.weight_power > 0 or self.urgent_weight > 1 else
                          "Training-only class resampling; 0=original, 0.5=partial, 1=equal classes"),
            "early_stopping_train_loss": self.early_stopping_loss_curve_,
            "validation_log_loss": self.validation_loss_curve_,
            "full_training_refit_loss": self.loss_curve_,
        }
