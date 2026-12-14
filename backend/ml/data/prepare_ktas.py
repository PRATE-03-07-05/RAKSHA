"""Reproduce the enriched public CSV from the unchanged original KTAS export."""
import argparse
import hashlib
import json
from pathlib import Path
import pandas as pd
from .ktas import load_dataset
from ..paths import BACKEND_DIR, DEFAULT_KTAS_CSV
from ..preprocessing.features import FEATURE_NAMES, TARGET_NAME


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=BACKEND_DIR.parent / "output/datasets/ktas_triage/KTAS_full_dataset.csv")
    parser.add_argument("--output", type=Path, default=DEFAULT_KTAS_CSV)
    args = parser.parse_args()
    df = load_dataset(args.source)
    df["source_row"] = df.index + 2
    columns = ["source_row", *FEATURE_NAMES, "pain_present", TARGET_NAME, "site"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    df[columns].to_csv(args.output, index=False)
    profile = {"rows": len(df), "class_counts": df[TARGET_NAME].value_counts().sort_index().to_dict(),
               "missing_numeric": df[[c for c in FEATURE_NAMES if c in df and pd.api.types.is_numeric_dtype(df[c])]].isna().sum().to_dict(),
               "quality_flags": ["Source Pain=0 is undocumented in the codebook; preserved as UNKNOWN and excluded as a predictor.",
                                 "Source temperature unit is interpreted as Celsius; codebook does not state the unit.",
                                 "No stable patient identifier; patient-independent evaluation cannot be established."]}
    provenance_path = args.output.parent / "ktas_provenance.json"
    provenance = json.loads(provenance_path.read_text(encoding="utf-8")) if provenance_path.exists() else {}
    provenance.setdefault("sha256", {})[args.output.name] = hashlib.sha256(args.output.read_bytes()).hexdigest()
    provenance.setdefault("changes", {})["enriched_csv"] = "Original intake BP, complaint, pain score, mental status and injury added; codebook categories mapped; Pain=0 remains UNKNOWN. No invented measurements or target mappings."
    provenance["enriched_profile"] = profile
    provenance_path.write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    print(json.dumps(profile, indent=2))


if __name__ == "__main__":
    main()
