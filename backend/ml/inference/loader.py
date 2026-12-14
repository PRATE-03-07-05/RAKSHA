"""Cached, schema-checked native KTAS inference with transparent fallback."""
from __future__ import annotations
import logging
import os
from dataclasses import dataclass, field
from typing import Any

from ..paths import ARTIFACT_PATH
from ..preprocessing.features import (CLASS_NAMES, FEATURE_NAMES, NUMERIC_FEATURES,
                                      CATEGORICAL_FEATURES, TEXT_FEATURE, SCHEMA_VERSION, TARGET_NAME,
                                      build_feature_frame)

log = logging.getLogger("raksha.ml")
_ARTIFACT = None
_LOAD_FAILED = False
FEATURE_LABELS = {"age": "Age (years)", "spo2": "SpO₂ (%)",
                  "respiratory_rate": "Respiratory rate (/min)",
                  "temperature": "Temperature (°C)", "heart_rate": "Heart rate (/min)"}
FEATURE_LABELS.update({"systolic": "Systolic BP (mmHg)", "diastolic": "Diastolic BP (mmHg)",
                      "pain_score": "Recorded pain rating", "mental_status": "Mental status",
                      "injury": "Injury", "chief_complaint": "Chief complaint"})


@dataclass
class MLResult:
    ktas_level: int
    confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)
    model_name: str = ""
    model_version: str = ""
    model_family: str = "CLASSICAL_ML"
    feature_names: list[str] = field(default_factory=list)
    missing_features: list[str] = field(default_factory=list)
    contributing_features: list[dict[str, Any]] = field(default_factory=list)


def _reset_cache():
    global _ARTIFACT, _LOAD_FAILED
    _ARTIFACT, _LOAD_FAILED = None, False


def _load():
    global _ARTIFACT, _LOAD_FAILED
    if os.environ.get("RAKSHA_ML_DISABLED", "").lower() in {"1", "true", "yes"}:
        return None
    if _ARTIFACT is not None or _LOAD_FAILED:
        return _ARTIFACT
    try:
        import joblib
        import sklearn
        artifact = joblib.load(ARTIFACT_PATH)
        if artifact.get("sklearn_version", sklearn.__version__) != sklearn.__version__:
            raise ValueError("scikit-learn version changed; retrain inside the serving environment")
        names = artifact.get("feature_names", [])
        classes = [str(c) for c in artifact["pipeline"].named_steps["clf"].classes_]
        if (artifact.get("schema_version") != SCHEMA_VERSION
                or artifact.get("target_name") != TARGET_NAME or not names
                or len(names) != len(set(names)) or not set(names) <= set(FEATURE_NAMES)
                or "age" not in names or set(classes) != set(CLASS_NAMES)):
            raise ValueError("Incompatible KTAS artifact; retrain with current schema")
        _ARTIFACT = artifact
    except Exception as exc:
        log.warning("KTAS model unavailable (%s); rule fallback active", exc)
        _LOAD_FAILED = True
    return _ARTIFACT


def is_ml_available():
    return _load() is not None


def model_info():
    art = _load()
    if art is None:
        return None
    return {"model_name": art["model_name"], "model_version": art["model_version"],
            "model_family": art.get("model_family", "CLASSICAL_ML"),
            "input_policy": art.get("input_policy", "all_inputs"),
            "neural_architecture": (art.get("neural_training") or {}).get("architecture"),
            "schema_version": SCHEMA_VERSION, "target": "ktas_expert",
            "classes": CLASS_NAMES, "feature_names": art["feature_names"],
            "trained_at": art.get("trained_at"), "dataset": art.get("dataset"),
            "workflow_risk_source": "RULE_BASED", "probabilities_calibrated": False}


def predict_record(record, top_k=5):
    import numpy as np
    artifact = _load()
    if artifact is None:
        raise RuntimeError("KTAS model is unavailable")
    if record.get("age") is None or record["age"] <= 15:
        raise ValueError("KTAS research model is limited to ages >15")
    names = artifact["feature_names"]
    def unavailable(name):
        value = record.get(name)
        if name in NUMERIC_FEATURES:
            return value is None or np.isnan(float(value))
        if name in CATEGORICAL_FEATURES:
            return value is None or value == "UNKNOWN"
        return not str(value or "").strip()
    missing = [name for name in names if unavailable(name)]
    if all(name == "age" or name in missing for name in names):
        raise ValueError("At least one recorded intake observation is needed for a KTAS estimate")
    frame = build_feature_frame(record, names)
    pipe = artifact["pipeline"]
    proba = np.asarray(pipe.predict_proba(frame)[0], dtype=float)
    if not np.isfinite(proba).all() or (proba < 0).any() or not np.isclose(proba.sum(), 1):
        raise ValueError("Invalid model probabilities")
    classes = [str(c) for c in pipe.named_steps["clf"].classes_]
    best = int(np.argmax(proba))
    weights = artifact.get("global_feature_weights", {})
    positive = {k: float(v) for k, v in weights.items() if k in names and v > 0}
    total = sum(positive.values()) or 1.0
    explanation = [
        {"feature": name, "label": FEATURE_LABELS[name], "value": record.get(name),
         "relative_weight": round(weight / total, 4)}
        for name, weight in sorted(positive.items(), key=lambda x: x[1], reverse=True)[:top_k]
    ]
    return MLResult(
        ktas_level=int(classes[best]), confidence=round(float(proba[best]), 4),
        probabilities={c: round(float(p), 4) for c, p in zip(classes, proba)},
        model_name=artifact["model_name"], model_version=artifact["model_version"],
        model_family=artifact.get("model_family", "CLASSICAL_ML"),
        feature_names=names, missing_features=missing, contributing_features=explanation)
