"""Reviewed KTAS intake schema shared by training, API and import validation."""
from typing import Any

BASE_FEATURE_NAMES = ["age", "spo2", "respiratory_rate", "temperature", "heart_rate"]
NUMERIC_FEATURES = BASE_FEATURE_NAMES + ["systolic", "diastolic", "pain_score"]
CATEGORICAL_FEATURES = ["mental_status", "injury"]
TEXT_FEATURE = "chief_complaint"
FEATURE_NAMES = NUMERIC_FEATURES + CATEGORICAL_FEATURES + [TEXT_FEATURE]
STAGE_ONE_FEATURES = BASE_FEATURE_NAMES + ["systolic", "diastolic", TEXT_FEATURE]
CLASS_NAMES = ["1", "2", "3", "4", "5"]
TARGET_NAME = "ktas_expert"
SCHEMA_VERSION = "ktas-v2"
CATEGORY_VALUES = {
    "mental_status": ["ALERT", "VOICE", "PAIN", "UNRESPONSIVE", "UNKNOWN"],
    "injury": ["YES", "NO", "UNKNOWN"],
}
# Source Pain=0 contradicts its codebook (2=non-pain). Keep the context field,
# but exclude it as a predictor until source coding is clinically clarified.
PAIN_PRESENCE_VALUES = ["YES", "NO", "UNKNOWN"]


def request_to_record(req: Any) -> dict[str, Any]:
    return {name: getattr(req, name, None) for name in FEATURE_NAMES}


def build_feature_frame(record: dict[str, Any], feature_names=None):
    import pandas as pd
    names = FEATURE_NAMES if feature_names is None else feature_names
    row = {}
    for name in names:
        value = record.get(name)
        if name in CATEGORICAL_FEATURES:
            row[name] = value or "UNKNOWN"
        elif name == TEXT_FEATURE:
            row[name] = value or ""
        else:
            row[name] = value
    frame = pd.DataFrame([row], columns=names)
    for name in names:
        if name in NUMERIC_FEATURES:
            frame[name] = pd.to_numeric(frame[name], errors="raise").astype(float)
    return frame
