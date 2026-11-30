"""Research-only ordinal neural prediction using original five-level KTAS.

Four binary heads learn P(KTAS > k), k=1..4, from their training rows. At
inference a bounded, nonincreasing isotonic projection reconciles crossing
cumulative probabilities before taking differences. The projection does not
fit labels or assign KTAS levels from workflow rules.
"""
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.isotonic import isotonic_regression
from sklearn.utils.validation import check_is_fitted

from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES
from .neural_network import BalancedMLPClassifier


def _intake_frame(X):
    if (not isinstance(X, pd.DataFrame) or not X.columns.is_unique
            or len(X.columns) != len(FEATURE_NAMES) or set(X.columns) != set(FEATURE_NAMES)):
        raise ValueError("Ordinal neural input requires exactly the reviewed FEATURE_NAMES; no labels or site metadata")
    if not len(X):
        raise ValueError("Ordinal neural input requires at least one intake row")
    return X.loc[:, FEATURE_NAMES].copy()


def _native_targets(y, rows):
    labels = np.asarray(y)
    if labels.ndim != 1 or len(labels) != rows:
        raise ValueError("Original KTAS labels must be one-dimensional and match the intake rows")
    numeric = pd.to_numeric(pd.Series(labels), errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(numeric).all() or not np.isin(numeric, [1, 2, 3, 4, 5]).all():
        raise ValueError("Ordinal neural training requires original KTAS labels 1–5")
    classes, counts = np.unique(numeric, return_counts=True)
    if set(classes) != {1, 2, 3, 4, 5} or counts.min() < 2:
        raise ValueError("Ordinal neural training requires all five KTAS classes, with at least two examples each")
    return numeric.astype(int)


class OrdinalNeuralClassifier(ClassifierMixin, BaseEstimator):
    """Four independently trained binary MLP heads with coherent probabilities."""

    def __init__(self, hidden_layer_sizes=(32, 16), alpha=.3, learning_rate_init=.0005,
                 text_components=32, weight_power=.25, max_epochs=200, patience=20,
                 random_state=42):
        self.hidden_layer_sizes = hidden_layer_sizes
        self.alpha = alpha
        self.learning_rate_init = learning_rate_init
        self.text_components = text_components
        self.weight_power = weight_power
        self.max_epochs = max_epochs
        self.patience = patience
        self.random_state = random_state

    def fit(self, X, y):
        frame = _intake_frame(X)
        labels = _native_targets(y, len(frame))
        if not isinstance(self.random_state, (int, np.integer)):
            raise ValueError("Ordinal neural training requires a fixed integer random_state")
        self.classes_ = np.asarray(CLASS_NAMES)
        self.n_features_in_ = len(FEATURE_NAMES)
        self.feature_names_in_ = np.asarray(FEATURE_NAMES, dtype=object)
        self.thresholds_ = (1, 2, 3, 4)
        self.head_seeds_ = tuple(int(self.random_state) + threshold for threshold in self.thresholds_)
        self.heads_ = []
        self.binary_class_counts_ = []
        for threshold, seed in zip(self.thresholds_, self.head_seeds_):
            binary = np.where(labels > threshold, "1", "0")
            # Counts/weights are binary-head training counts, not native-class
            # weights reused after collapsing labels. No resampling is applied.
            head = BalancedMLPClassifier(hidden_layer_sizes=self.hidden_layer_sizes,
                alpha=self.alpha, learning_rate_init=self.learning_rate_init,
                text_components=self.text_components, weight_power=self.weight_power,
                weight_cap=4., balance_strength=0., clinical_signals=True,
                group_early_stopping=True, max_epochs=self.max_epochs,
                patience=self.patience, random_state=seed)
            head.fit(frame, binary)
            if set(head.classes_.astype(str)) != {"0", "1"}:
                raise ValueError("An ordinal head did not retain both native threshold outcomes")
            self.heads_.append(head)
            self.binary_class_counts_.append({label: int((binary == label).sum()) for label in ["0", "1"]})
        self.training_class_counts_ = {str(label): int((labels == label).sum()) for label in range(1, 6)}
        self.training_rows_ = len(frame)
        return self

    def predict_proba(self, X):
        check_is_fitted(self, "heads_")
        frame = _intake_frame(X)
        if len(self.heads_) != 4:
            raise ValueError("Ordinal neural prediction requires all four fitted threshold heads")
        columns = []
        for head in self.heads_:
            classes = list(np.asarray(head.classes_).astype(str))
            if len(classes) != 2 or set(classes) != {"0", "1"}:
                raise ValueError("Ordinal threshold head classes must be binary 0/1")
            probabilities = np.asarray(head.predict_proba(frame), dtype=float)
            if probabilities.shape != (len(frame), 2) or not np.isfinite(probabilities).all():
                raise ValueError("Invalid ordinal threshold probabilities")
            columns.append(probabilities[:, classes.index("1")])
        cumulative = np.column_stack(columns)
        projected = np.vstack([isotonic_regression(row, increasing=False, y_min=0., y_max=1.)
                               for row in cumulative])
        # q_k=P(Y>k): P(Y=1)=1-q_1, P(Y=2)=q_1-q_2, ... P(Y=5)=q_4.
        probabilities = np.column_stack([1. - projected[:, 0],
            projected[:, 0] - projected[:, 1], projected[:, 1] - projected[:, 2],
            projected[:, 2] - projected[:, 3], projected[:, 3]])
        probabilities = np.clip(probabilities, 0., 1.)
        return probabilities / probabilities.sum(axis=1, keepdims=True)

    def predict(self, X):
        return self.classes_[np.argmax(self.predict_proba(X), axis=1)]

    def training_details(self):
        check_is_fitted(self, "training_rows_")
        details = []
        for head in self.heads_:
            detail = head.training_details()
            # sklearn exposes two probability columns for a binary classifier,
            # but its fitted neural output layer contains one sigmoid unit.
            detail["architecture"] = [*detail["architecture"][:-1], int(head.network_.coefs_[-1].shape[1])]
            detail["output_class_names"] = head.classes_.astype(str).tolist()
            details.append(detail)
        return {"optimizer": "Four independent Adam binary neural heads", "head_count": 4,
            "ordinal_thresholds": list(self.thresholds_), "head_seeds": list(self.head_seeds_),
            "parameter_count": int(sum(head["parameter_count"] for head in details)),
            "raw_feature_names": FEATURE_NAMES.copy(), "classes": self.classes_.tolist(),
            "refit_training_rows": self.training_rows_, "full_training_class_counts": self.training_class_counts_,
            "class_loss_weight_power": self.weight_power, "class_loss_weight_cap": 4.,
            "projection_policy": "Per-row bounded nonincreasing isotonic projection of P(KTAS > k); no label fitting",
            "probability_conversion": "[1-q1, q1-q2, q2-q3, q3-q4, q4] after projection",
            "probabilities_calibrated": False,
            "heads": [{"threshold": threshold, "positive_outcome": f"KTAS > {threshold}",
                       "training_class_counts": counts, "neural_training": detail}
                      for threshold, counts, detail in zip(self.thresholds_, self.binary_class_counts_, details)]}
