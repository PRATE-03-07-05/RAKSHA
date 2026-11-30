"""Import BaniHassan et al.'s open ED intake data without relabelling it KTAS."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import FEATURE_NAMES

SOURCE_URL = "https://data.mendeley.com/datasets/vhzyyktrz5/1"
PAPER_URL = "https://doi.org/10.1016/j.dib.2024.110827"
SOURCE_TARGET = "iran_triage_grade"
ENCODER_FEATURES = ["age", "spo2", "respiratory_rate", "heart_rate",
                    "systolic", "diastolic", "pain_score"]
SOURCE_COLUMNS = {"age": "age", "O2Saturation": "spo2", "RespiratoryRate": "respiratory_rate",
    "PulseRate": "heart_rate", "BlooddpressurSystol": "systolic",
    "BlooddpressurDiastol": "diastolic", "PainGrade": "pain_score", "Temperature": "temperature"}
BOUNDS = {"age": (16, 120), "spo2": (1, 100), "respiratory_rate": (4, 80),
    "heart_rate": (20, 250), "systolic": (40, 300), "diastolic": (20, 200),
    "pain_score": (0, 10), "temperature": (30, 45)}


def prepare(source, output):
    source, output = Path(source), Path(output)
    if (output.suffix.lower() != ".csv" or output.resolve() in
            {source.resolve(), DEFAULT_KTAS_CSV.resolve()}):
        raise ValueError("Use a separate CSV; do not overwrite a source or KTAS data")
    # Explicit intake allowlist. In particular, no CriticalStatus, NeedFastExecute,
    # specialist referral, procedural flags, admission outcomes or service counts.
    raw = pd.read_csv(source, usecols=["triage_code", *SOURCE_COLUMNS, "AVPU", "TriageGrade"])
    if raw.empty or raw["triage_code"].isna().any():
        raise ValueError("Recorded encounter keys and nonempty intake data are required")
    target = pd.to_numeric(raw["TriageGrade"], errors="coerce")
    if not target.isin([1, 2, 3, 4, 5]).all():
        raise ValueError("Original Iranian triage grades must be integers 1 through 5")
    age = pd.to_numeric(raw["age"], errors="coerce")
    eligible = age.between(16, 120)
    duplicate = raw.duplicated(keep="first")
    keep = eligible & ~duplicate
    out = pd.DataFrame(index=raw.index)
    unsupported = {}
    for original, name in SOURCE_COLUMNS.items():
        values = pd.to_numeric(raw[original], errors="coerce")
        invalid = raw[original].notna() & ~values.between(*BOUNDS[name])
        unsupported[name] = int((invalid & keep).sum())
        out[name] = values.mask(invalid)
    avpu = raw["AVPU"].fillna("").astype(str).str.strip().str.upper()
    out["mental_status"] = avpu.map({"A": "ALERT", "V": "VOICE", "P": "PAIN", "U": "UNRESPONSIVE"}).fillna("UNKNOWN")
    out["injury"] = "UNKNOWN"
    # Source chief complaints were retrospectively mapped to ICD-10, not the
    # English free text used by our KTAS model; no such text is invented here.
    out["chief_complaint"] = ""
    out[SOURCE_TARGET] = target.astype(int).astype(str)
    out["encounter_group"] = raw["triage_code"].astype(str).map(
        lambda value: hashlib.sha256(f"iran-ed:{value}".encode()).hexdigest()[:24])
    out["source_row"] = raw.index + 2
    out = out.loc[keep, [*FEATURE_NAMES, SOURCE_TARGET, "encounter_group", "source_row"]].copy()
    if out.empty:
        raise ValueError("No supported adult intake records remain")
    profile = {"source_url": SOURCE_URL, "paper_url": PAPER_URL,
        "authors": ["Zohreh BaniHassan", "MohammadReza Kazemi", "Majid Jangi", "Hamed Tabesh"],
        "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "input_rows": len(raw), "output_rows": len(out),
        "excluded_unsupported_age": int((~eligible).sum()),
        "removed_duplicate_adult_intake_rows": int((eligible & duplicate).sum()),
        "target": SOURCE_TARGET, "label_scale": "IRAN_SOURCE_TRIAGE_GRADE",
        "schema_version": "iran-ed-intake-v1", "expert_ktas_labels": False,
        "class_counts": out[SOURCE_TARGET].value_counts().sort_index().to_dict(),
        "unsupported_measurement_counts": unsupported,
        "missing_fraction": {name: float(out[name].isna().mean()) for name in SOURCE_COLUMNS.values()},
        "encoder_features": ENCODER_FEATURES,
        "decisions": ["Original TriageGrade values preserved; no KTAS/ESI equivalence assumed.",
            "Temperature excluded from encoder: almost entirely unrecorded; observed 35-40 interpreted as Celsius but unit not explicit in released dictionary.",
            "ChiefComplaint is ICD-10 coded, not usable English complaint text; left blank.",
            "AVPU letters directly mapped, injury unknown; neither used by the source encoder.",
            "No admission table join; released PatientCode is unique per admission and does not establish stable patient identity.",
            "Duplicate imported intake rows removed; remaining encounter/signature overlap prevented during evaluation.",
            "Out-of-range values masked and counted; no clipping, normal-value filling or synthetic records."],
        "status": "Separate source-grade research data; no automatic KTAS merge or deployment"}
    output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(output, index=False)
    profile["sha256"] = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".provenance.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
