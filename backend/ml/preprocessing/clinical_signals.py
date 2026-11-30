"""Target-free adult IITT signal features; unknown measurements stay unknown.

These inputs assist a learned model. They never assign an expert KTAS label.
Thresholds are frozen feature semantics, independent of runtime rule overrides.
"""
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

SOURCE_URL = "https://www.who.int/tools/triage"
POLICY_VERSION = "adult-iitt-signals-v1"
SIGNAL_NAMES = ["hr_red", "hr_review", "rr_review", "temperature_review", "oxygen_review", "non_alert_avpu"]


class ClinicalSignalsTransformer(TransformerMixin, BaseEstimator):
    def fit(self, X, y=None):
        return self

    def transform(self, X):
        if not isinstance(X, pd.DataFrame):
            raise ValueError("Clinical signal derivation requires named raw observations")

        def numeric(name):
            return pd.to_numeric(X[name], errors="coerce").to_numpy(float) if name in X else np.full(len(X), np.nan)

        adult = numeric("age") >= 12

        def flag(value, predicate):
            return np.where(adult & np.isfinite(value), predicate(value).astype(float), np.nan)

        hr, rr, temp, spo2 = (numeric(n) for n in ["heart_rate", "respiratory_rate", "temperature", "spo2"])
        avpu = X["mental_status"].fillna("UNKNOWN").to_numpy() if "mental_status" in X else np.full(len(X), "UNKNOWN")
        mental = np.where(adult & np.isin(avpu, ["ALERT", "VOICE", "PAIN", "UNRESPONSIVE"]),
                          (avpu != "ALERT").astype(float), np.nan)
        return np.column_stack([
            flag(hr, lambda a: (a < 50) | (a > 150)),
            flag(hr, lambda a: (a < 60) | (a > 130)),
            flag(rr, lambda a: (a < 10) | (a > 30)),
            flag(temp, lambda a: (a < 36) | (a > 39)),
            flag(spo2, lambda a: a < 92), mental])
