"""Validate canonical or original KTAS records without manufacturing labels."""
from pathlib import Path
import numpy as np
import pandas as pd
from ..preprocessing.features import (BASE_FEATURE_NAMES, CATEGORY_VALUES, CATEGORICAL_FEATURES,
                                     CLASS_NAMES, NUMERIC_FEATURES, TARGET_NAME, TEXT_FEATURE)

ORIGINAL_COLUMNS = {"Age": "age", "Saturation": "spo2", "RR": "respiratory_rate",
                    "BT": "temperature", "HR": "heart_rate", "SBP": "systolic",
                    "DBP": "diastolic", "Chief_complain": TEXT_FEATURE,
                    "NRS_pain": "pain_score", "KTAS_expert": TARGET_NAME, "Group": "site"}
MENTAL_CODES = {1: "ALERT", 2: "VOICE", 3: "PAIN", 4: "UNRESPONSIVE"}
INJURY_CODES = {1: "NO", 2: "YES"}
PAIN_CODES = {1: "YES", 2: "NO"}  # observed undocumented 0 deliberately stays UNKNOWN


def load_dataset(path: str | Path, require_all_classes=True):
    df = pd.read_csv(path).rename(columns=ORIGINAL_COLUMNS)
    if "esi_acuity" in df:
        raise ValueError("ESI records cannot enter expert-KTAS training or evaluation; keep the targets separate")
    if "iran_triage_grade" in df:
        raise ValueError("Iranian source triage grades are not expert KTAS labels; keep the targets separate")
    if "nhamcs_immediacy" in df:
        raise ValueError("NHAMCS immediacy labels are not expert KTAS labels; keep the targets separate")
    if "danish_triage_colour" in df:
        raise ValueError("Danish HAPT/DEPT colours are not expert KTAS labels; keep the targets separate")
    missing = [name for name in BASE_FEATURE_NAMES + [TARGET_NAME] if name not in df]
    if missing:
        raise ValueError(f"KTAS dataset missing columns: {missing}")
    target = pd.to_numeric(df[TARGET_NAME], errors="coerce")
    if target.isna().any() or not target.isin([1, 2, 3, 4, 5]).all():
        raise ValueError("ktas_expert must contain only original integer levels 1–5")
    df[TARGET_NAME] = target.astype(int).astype(str)
    for source, destination, codes in [("Mental", "mental_status", MENTAL_CODES),
                                        ("Injury", "injury", INJURY_CODES),
                                        ("Pain", "pain_present", PAIN_CODES)]:
        if source in df and destination not in df:
            df[destination] = pd.to_numeric(df[source], errors="coerce").map(codes).fillna("UNKNOWN")
    for name in NUMERIC_FEATURES:
        if name not in df:
            df[name] = np.nan
        df[name] = pd.to_numeric(df[name], errors="coerce")
        if np.isinf(df[name].to_numpy()).any():
            raise ValueError(f"Infinite value in {name}")
    for name in CATEGORICAL_FEATURES:
        if name not in df:
            df[name] = "UNKNOWN"
        df[name] = df[name].fillna("UNKNOWN").astype(str).str.upper()
        if not df[name].isin(CATEGORY_VALUES[name]).all():
            raise ValueError(f"Unknown category in {name}; review the KTAS codebook")
    if TEXT_FEATURE not in df:
        df[TEXT_FEATURE] = ""
    df[TEXT_FEATURE] = df[TEXT_FEATURE].fillna("").astype(str)
    if df["age"].isna().any() or (df["age"] <= 15).any():
        raise ValueError("KTAS research data requires recorded age >15 years")
    if df["pain_score"].notna().any() and not df["pain_score"].dropna().between(0, 10).all():
        raise ValueError("Recorded pain scores must be between 0 and 10")
    if require_all_classes and set(df[TARGET_NAME]) != set(CLASS_NAMES):
        raise ValueError("Training data must include all five KTAS levels")
    return df
