"""Source-specific Danish classifiers: five shared intake measurements only."""
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from ..data.prepare_danish_ed import FEATURES, TRAIN_LABELS
from ..preprocessing.pipeline import build_numeric_preprocessor
from .neural_network import BalancedMLPClassifier

SPECS = [
    {"id": "logistic", "family": "logistic", "balanced": False},
    {"id": "balanced_logistic", "family": "logistic", "balanced": True},
    {"id": "hist_gradient_boosting", "family": "hist_gradient_boosting", "balanced": False},
    {"id": "balanced_hist_gradient_boosting", "family": "hist_gradient_boosting", "balanced": True},
    {"id": "extra_trees", "family": "extra_trees", "balanced": True},
    {"id": "neural_relu_64_32", "family": "neural", "activation": "relu", "layers": [64, 32], "weight_power": 0.},
    {"id": "neural_tanh_64_32_weighted", "family": "neural", "activation": "tanh", "layers": [64, 32], "weight_power": .5},
    {"id": "neural_he_128_64_32_weighted", "family": "neural", "activation": "relu", "layers": [128, 64, 32],
        "weight_power": .5, "initialization": "he_normal"},
]


def reviewed_frame(X):
    if not isinstance(X, pd.DataFrame) or len(X.columns) != len(FEATURES) or set(X) != set(FEATURES):
        raise ValueError("Danish models require exactly the five reviewed intake fields")
    frame = X.loc[:, FEATURES].apply(pd.to_numeric, errors="raise").astype(float)
    if np.isinf(frame.to_numpy()).any():
        raise ValueError("Infinite Danish intake measurement")
    return frame


class DanishIntakeSchema(TransformerMixin, BaseEstimator):
    def fit(self, X, y=None):
        reviewed_frame(X)
        return self

    def transform(self, X):
        return reviewed_frame(X)


class DanishNeuralClassifier(BalancedMLPClassifier):
    def fit(self, X, y):
        if set(np.asarray(y).astype(str)) != set(TRAIN_LABELS):
            raise ValueError("Danish training requires its four observed native colours")
        if self.frozen_encoder is not None or self.clinical_signals or self.urgent_weight != 1:
            raise ValueError("No KTAS encoder, clinical rules or numeric urgency weights in this native experiment")
        return super().fit(reviewed_frame(X), y)

    def _preprocessor(self):
        return build_numeric_preprocessor(add_indicator=True)

    def predict_proba(self, X):
        return super().predict_proba(reviewed_frame(X))

    def training_details(self):
        result = super().training_details()
        result.update({"text_components": None, "text_max_features": None,
                       "preprocessor": "Five numeric inputs, train-only medians/missing flags/standardization",
                       "output_class_names": self.classes_.tolist()})
        return result


def build_model(spec, seed=42):
    family = spec["family"]
    weight = "balanced" if spec.get("balanced") else None
    if family == "neural":
        classifier = DanishNeuralClassifier(hidden_layer_sizes=tuple(spec["layers"]),
            activation=spec["activation"], solver="adam", alpha=.1, learning_rate_init=.001,
            max_epochs=160, patience=18, batch_size=128, balance_strength=0.,
            weight_power=spec["weight_power"], weight_cap=4., urgent_weight=1.,
            initialization=spec.get("initialization", "glorot"), group_early_stopping=True, random_state=seed)
        return Pipeline([("schema", DanishIntakeSchema()), ("clf", classifier)])
    if family == "logistic":
        classifier = LogisticRegression(C=1., class_weight=weight, max_iter=2000, random_state=seed)
    elif family == "hist_gradient_boosting":
        # Fixed iteration budget, no row-random internal validation split.
        classifier = HistGradientBoostingClassifier(max_iter=160, max_leaf_nodes=15, min_samples_leaf=25,
            l2_regularization=1., learning_rate=.05, early_stopping=False, class_weight=weight, random_state=seed)
    elif family == "extra_trees":
        classifier = ExtraTreesClassifier(n_estimators=300, max_features=1., min_samples_leaf=5,
            class_weight=weight, n_jobs=1, random_state=seed)
    else:
        raise ValueError("Unknown predeclared Danish model family")
    return Pipeline([("schema", DanishIntakeSchema()), ("pre", build_numeric_preprocessor(add_indicator=True)),
                     ("clf", classifier)])
