"""Checksum-pinned Lampang import; retain native ESI independently of KTAS."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedGroupKFold

SOURCE_SHA256 = "eb5181a745e426cb28019824022565dc259115b691f20d7f82ffb45cfca82f4d"
SOURCE_URL = "https://doi.org/10.6084/m9.figshare.26232080.v1"
TARGET = "lampang_esi"
CORE = ["age", "spo2", "respiratory_rate", "temperature", "heart_rate", "systolic", "diastolic", "pain_score"]
CLINICAL = CORE + ["gcs", "sex", "complaint_code"]
WORKFLOW = CLINICAL + ["carrier", "transport", "shift"]
FEATURE_SETS = {"core": CORE, "clinical": CLINICAL, "workflow": WORKFLOW}
CLASSES = [1, 2, 3, 4, 5]
MAPPING = {"age": "age", "spo2": "spo2", "rr": "respiratory_rate", "temp": "temperature",
           "pr": "heart_rate", "bp_sys": "systolic", "bp_di": "diastolic", "pain scale": "pain_score",
           "gcs_sum": "gcs", "sex": "sex", "cbd": "complaint_code", "carrier": "carrier",
           "transport": "transport", "shift": "shift"}
SOURCE_COLUMNS = ["order", "triagelevel", "age", "sex", "shift", "cbd", "carrier", "transport",
                  "bp_sys", "bp_di", "map", "pr", "rr", "spo2", "temp", "gcs_sum", "pain scale", "ett", "tt"]
BOUNDS = {"age": (0, 120), "spo2": (0, 100), "respiratory_rate": (0, 100), "temperature": (25, 45),
          "heart_rate": (0, 350), "systolic": (0, 400), "diastolic": (0, 300), "pain_score": (0, 10), "gcs": (3, 15)}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def normalize(raw, *, minimum_age=16):
    if list(raw.columns) != SOURCE_COLUMNS:
        raise ValueError("Unexpected Lampang workbook columns")
    if raw.order.isna().any() or raw.order.duplicated().any():
        raise ValueError("Source encounter index must be present and unique")
    labels = pd.to_numeric(raw.triagelevel, errors="raise")
    ages = pd.to_numeric(raw.age, errors="raise")
    if not labels.isin(CLASSES).all():
        raise ValueError("Expected native ESI labels 1-5")
    keep = ages.between(minimum_age, 120)
    data = raw.loc[keep, list(MAPPING)].rename(columns=MAPPING).copy()
    quality = {}
    for col, (low, high) in BOUNDS.items():
        values = pd.to_numeric(data[col], errors="raise").astype(float)
        valid = np.isfinite(values) & values.between(low, high)
        quality[col + "_invalid_to_missing"] = int((~valid).sum())
        data[col] = values.where(valid)
    # Retain zero pulse as recorded; its clinical/source meaning is not established.
    # A contradictory BP pair cannot supply a reliable derived pressure or ratio.
    bad_bp = data.systolic.lt(data.diastolic)
    quality["contradictory_bp_pairs_to_missing"] = int(bad_bp.sum())
    data.loc[bad_bp, ["systolic", "diastolic"]] = np.nan
    for col in ["sex", "complaint_code", "carrier", "transport", "shift"]:
        values = data[col]
        if col == "complaint_code":
            values = pd.to_numeric(values, errors="raise").map(lambda x: str(int(x)) if pd.notna(x) else "UNKNOWN")
        data[col] = values.fillna("UNKNOWN").astype(str)
    data[TARGET] = labels.loc[keep].astype(int)
    data["encounter_id"] = raw.loc[keep, "order"].map(lambda v: f"lampang:{int(v)}")
    # Group on the smallest predictor set so every candidate has duplicate protection.
    data["input_group"] = pd.util.hash_pandas_object(data[CORE], index=False).map(str)
    return data.reset_index(drop=True), {"source_rows": len(raw), "eligible_rows": len(data),
        f"excluded_under_{minimum_age}_or_invalid_age": int((~keep).sum()), "quality_counts": quality,
        "class_counts": data[TARGET].value_counts().sort_index().to_dict(),
        "input_groups": data.input_group.nunique(), "zero_pulse_preserved": int(data.heart_rate.eq(0).sum())}


def split_indices(data, seed=20261111):
    if data.encounter_id.duplicated().any() or data.input_group.isna().any():
        raise ValueError("Unique encounter keys and complete input groups are required")
    outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed)
    dev, test = next(outer.split(data, data[TARGET], data.input_group))
    inner = StratifiedGroupKFold(n_splits=4, shuffle=True, random_state=seed + 1)
    tr, va = next(inner.split(data.iloc[dev], data.iloc[dev][TARGET], data.iloc[dev].input_group))
    parts = {"train": dev[tr], "validation": dev[va], "test": test}
    for name, idx in parts.items():
        if set(data.iloc[idx][TARGET]) != set(CLASSES):
            raise ValueError(f"Missing ESI class in {name}")
        for other, jdx in parts.items():
            if other != name and set(data.iloc[idx].input_group) & set(data.iloc[jdx].input_group):
                raise AssertionError("Duplicate intake signature crossed a partition")
    return parts


def prepare(source, output, seed=20261111):
    source, output = Path(source), Path(output)
    root = Path(__file__).resolve().parents[3]
    if not output.resolve().is_relative_to(root / "output/datasets"):
        raise ValueError("Write source research only below output/datasets")
    if digest(source) != SOURCE_SHA256:
        raise ValueError("Lampang original checksum mismatch")
    if output.exists() and any(output.iterdir()):
        raise ValueError("Use a fresh import directory; preserve existing partitions")
    raw = pd.read_excel(source)
    data, profile = normalize(raw)
    parts = split_indices(data, seed)
    output.mkdir(parents=True, exist_ok=True)
    data.to_csv(output / "native_intake.csv", index=False)
    manifest = {}
    for name, idx in parts.items():
        frame = data.iloc[idx]
        path = output / f"{name}.csv"
        frame.to_csv(path, index=False)
        manifest[name] = {"rows": len(frame), "sha256": digest(path), "groups": frame.input_group.nunique(),
                          "class_counts": frame[TARGET].value_counts().sort_index().to_dict()}
    profile.update({"created_utc": datetime.now(timezone.utc).isoformat(), "source_url": SOURCE_URL,
        "source_sha256": SOURCE_SHA256, "native_csv_sha256": digest(output / "native_intake.csv"),
        "target": TARGET, "label_scale": "ESI", "label_source": "ROUTINE_NURSE_TRIAGE", "license": "CC BY 4.0",
        "schema_version": "lampang-native-esi-v1", "feature_sets": FEATURE_SETS, "split_seed": seed,
        "partitions": manifest, "partition_policy": "Approximately 60/20/20 train/validation/test, stratified by native ESI and grouped by core intake signature",
        "excluded_source_columns": ["order (metadata only)", "triagelevel (target only)", "map (recompute from cleaned BP)", "ett", "tt"],
        "decisions": ["Age 16+ cohort matches existing RAKSHA research boundary; no unique-patient claim.",
            "All eligible rows retained, including anomalous/missing measurements and duplicate encounters.",
            "Complete-case source selection precedes this import; zero empty cells does not prove representative missingness.",
            "GCS and CBD remain native fields; no GCS-to-AVPU or ESI-to-KTAS conversion.",
            "Temperature interpreted as Celsius from source values and paper; no Fahrenheit conversion.",
            "No dates or patient identifiers: random grouped internal evaluation is not independent clinical validation.",
            "Paper methods say 2023-2024, repository says 2026-2027; collection-date discrepancy retained."]})
    (output / "import_profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("../output/datasets/lampang_triage_2024/DatasetPredictTriage.xlsx"))
    parser.add_argument("--output", type=Path, default=Path("../output/datasets/lampang_native_v1"))
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
