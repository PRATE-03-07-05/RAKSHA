"""Frozen external hidden layers only: no source classification head or labels."""
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin


class FrozenTriageEncoder(TransformerMixin, BaseEstimator):
    """Cloneable numeric state; KTAS fit never refits the external encoder.

    Parameters contain plain numeric arrays so sklearn cloning preserves the
    external training state without cloning a fitted estimator back to unfitted.
    """
    def __init__(self, medians, means, scales, weights, biases, feature_names, activation="relu"):
        self.medians = medians
        self.means = means
        self.scales = scales
        self.weights = weights
        self.biases = biases
        self.feature_names = feature_names
        self.activation = activation

    def __setstate__(self, state):
        super().__setstate__(state)
        if not hasattr(self, "activation"):
            self.activation = "relu"

    def fit(self, X, y=None):
        # No target, median, vocabulary, layer or scaler learning occurs here.
        if X.shape[1] != len(self.feature_names):
            raise ValueError("Frozen encoder input schema changed")
        if self.activation not in {"relu", "tanh", "logistic", "identity"}:
            raise ValueError("Unsupported frozen hidden activation")
        return self

    def transform(self, X):
        if hasattr(X, "loc"):
            X = X.loc[:, self.feature_names].to_numpy(dtype=float)
        else:
            X = np.asarray(X, dtype=float)
        if X.ndim != 2 or X.shape[1] != len(self.feature_names):
            raise ValueError("Frozen encoder requires its named numeric intake inputs")
        values = (np.where(np.isnan(X), self.medians, X) - self.means) / self.scales
        for weights, biases in zip(self.weights, self.biases):
            values = values @ weights + biases
            activation = getattr(self, "activation", "relu")
            if activation == "relu":
                values = np.maximum(0, values)
            elif activation == "tanh":
                values = np.tanh(values)
            elif activation == "logistic":
                from scipy.special import expit
                values = expit(values)
            elif activation != "identity":
                raise ValueError("Unsupported frozen hidden activation")
        if not np.isfinite(values).all():
            raise ValueError("Non-finite frozen-encoder outputs")
        return values
