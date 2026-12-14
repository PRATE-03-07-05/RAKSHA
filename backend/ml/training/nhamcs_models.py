"""Native NHAMCS models; coded reasons are categories, never KTAS inputs."""
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from ..data.prepare_nhamcs import FEATURES, NUMERIC, REASONS
from ..preprocessing.pipeline import FeatureSelector, build_numeric_preprocessor
from .neural_network import BalancedMLPClassifier

SPECS = [
    {"id": "logistic_regression", "family": "logistic_regression", "balanced": False},
    {"id": "balanced_logistic_regression", "family": "logistic_regression", "balanced": True},
    {"id": "balanced_random_forest", "family": "random_forest", "balanced": True},
    {"id": "hist_gradient_boosting", "family": "hist_gradient_boosting", "balanced": False},
    {"id": "balanced_hist_gradient_boosting", "family": "hist_gradient_boosting", "balanced": True},
    {"id": "neural_relu_adam", "family": "neural_network", "activation": "relu", "solver": "adam"},
    {"id": "neural_tanh_adam", "family": "neural_network", "activation": "tanh", "solver": "adam"},
]


def build_native_preprocessor(clinical_signals=False):
    branches = [
        ("num", build_numeric_preprocessor(add_indicator=True), NUMERIC),
        ("reason", OneHotEncoder(handle_unknown="ignore", sparse_output=False,
                                 min_frequency=5, max_categories=64), REASONS),
    ]
    if clinical_signals:
        from ..preprocessing.clinical_signals import ClinicalSignalsTransformer
        from sklearn.impute import SimpleImputer
        from sklearn.preprocessing import StandardScaler
        branches.append(("clinical_signals", Pipeline([
            ("derive", ClinicalSignalsTransformer()),
            ("impute", SimpleImputer(strategy="constant", fill_value=0, add_indicator=True, keep_empty_features=True)),
            ("scale", StandardScaler()),
        ]), FEATURES))
    return ColumnTransformer(branches, sparse_threshold=0.)


class NHAMCSNeuralClassifier(BalancedMLPClassifier):
    """Reuse isolated epoch selection, with a source-specific intake transformer."""
    def fit(self, X, y):
        if not isinstance(X, pd.DataFrame) or set(X.columns) != set(FEATURES):
            raise ValueError("NHAMCS network accepts only its reviewed native intake schema")
        if self.frozen_encoder is not None:
            raise ValueError("This native source benchmark does not accept a KTAS transfer encoder")
        return super().fit(X, y)

    def _preprocessor(self):
        # Called separately on inner training and full past-year refit data by
        # the parent estimator; the reason vocabulary never sees validation/test.
        return build_native_preprocessor(clinical_signals=True) if self.clinical_signals else build_native_preprocessor()

    def training_details(self):
        details = super().training_details()
        details.update({"text_components": None, "coded_reason_features": REASONS,
                        "preprocessor": "NHAMCS numeric and categorical reason codes"})
        return details


def build_model(spec, seed=42):
    family = spec["family"]
    weight = "balanced" if spec.get("balanced") else None
    if family == "neural_network":
        classifier = NHAMCSNeuralClassifier(hidden_layer_sizes=tuple(spec.get("layers", [32, 16])), activation=spec["activation"],
            solver=spec["solver"], learning_rate_init=spec.get("lr", .001), alpha=spec.get("alpha", .1), batch_size=128,
            max_epochs=spec.get("max_epochs", 150), patience=spec.get("patience", 15),
            balance_strength=spec.get("balance", .5), random_state=seed,
            weight_power=spec.get("weight_power", 0.), weight_cap=spec.get("weight_cap", 4.),
            urgent_weight=spec.get("urgent_weight", 1.), initialization=spec.get("initialization", "glorot"),
            clinical_signals=spec.get("clinical_signals", False))
        return Pipeline([("pre", FeatureSelector(FEATURES)), ("clf", classifier)])
    if family == "logistic_regression":
        classifier = LogisticRegression(C=1., class_weight=weight, max_iter=2000, random_state=seed)
    elif family == "random_forest":
        classifier = RandomForestClassifier(n_estimators=250, max_depth=16, min_samples_leaf=5,
            class_weight="balanced_subsample", n_jobs=1, random_state=seed)
    elif family == "hist_gradient_boosting":
        classifier = HistGradientBoostingClassifier(max_iter=150, max_leaf_nodes=15,
            l2_regularization=.1, class_weight=weight, random_state=seed)
    else:
        raise ValueError("Unknown predeclared NHAMCS model family")
    return Pipeline([("pre", build_native_preprocessor()), ("clf", classifier)])
