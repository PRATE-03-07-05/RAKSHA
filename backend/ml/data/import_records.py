"""Validate future de-identified expert KTAS records into a separate dataset."""
import argparse
import hashlib
import json
from pathlib import Path
import pandas as pd
from .ktas import load_dataset
from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import FEATURE_NAMES, NUMERIC_FEATURES, TARGET_NAME


def validate_and_import(source, metadata_path, output):
    metadata = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
    if metadata.get("label_scale") != "KTAS" or metadata.get("label_source") != "CLINICIAN_EXPERT":
        raise ValueError("Only explicitly expert-labelled KTAS records can enter this pipeline; do not mix ESI/RAKSHA labels")
    for key in ["source_id", "usage_authorization", "reviewer", "population_description"]:
        if not metadata.get(key) or str(metadata[key]).startswith("REPLACE"):
            raise ValueError(f"Document {key} before import")
    if metadata.get("temperature_unit") != "C":
        raise ValueError("Explicit Celsius units are required; convert and review other units first")
    if Path(output).resolve() == DEFAULT_KTAS_CSV.resolve():
        raise ValueError("Import to a separate file; do not overwrite the attributed public dataset")
    raw = pd.read_csv(source)
    forbidden = {"name", "patient_name", "phone", "email", "address", "dob", "abha_id"}
    if forbidden & {str(c).lower().strip().replace(" ", "_") for c in raw.columns}:
        raise ValueError("Remove direct identifying columns before research import")
    missing = set(FEATURE_NAMES + [TARGET_NAME]) - set(raw.columns)
    if missing:
        raise ValueError(f"Missing reviewed intake columns (leave unmeasured cells blank): {sorted(missing)}")
    for name in NUMERIC_FEATURES:
        present = raw[name].notna() & raw[name].astype(str).str.strip().ne("")
        if pd.to_numeric(raw.loc[present, name], errors="coerce").isna().any():
            raise ValueError(f"{name} must be numeric or blank")
    df = load_dataset(source, require_all_classes=False)
    if df.empty:
        raise ValueError("No labelled records supplied")
    # Reuse the live API's physical bounds and contradictory-pain checks.
    from app.schemas import TriageRequest
    for _, row in df.iterrows():
        record = {name: None if pd.isna(row[name]) else row[name] for name in FEATURE_NAMES}
        presence = row.get("pain_present", "UNKNOWN")
        TriageRequest(**record, pain_present="UNKNOWN" if pd.isna(presence) else presence)
    if "encounter_id" in raw and (raw["encounter_id"].isna().any() or raw["encounter_id"].duplicated().any()):
        raise ValueError("Encounter IDs must be present and unique when supplied")
    df["source_row"] = df.index + 2
    if "site" not in df:
        df["site"] = metadata["source_id"]
    if "pain_present" not in df:
        df["pain_present"] = "UNKNOWN"
    columns = ["source_row", *FEATURE_NAMES, "pain_present", TARGET_NAME, "site"]
    if "patient_group" in df:
        if df["patient_group"].isna().any():
            raise ValueError("Patient grouping identifiers must be complete when supplied")
        columns.append("patient_group")
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    df[columns].to_csv(destination, index=False)
    manifest = {**metadata, "rows": len(df),
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "class_counts": df[TARGET_NAME].value_counts().sort_index().to_dict(),
        "exact_input_label_duplicates": int(df[FEATURE_NAMES + [TARGET_NAME]].duplicated().sum()),
        "patient_group_available": "patient_group" in df,
        "status": "Validated import only; no automatic merge, training or deployment"}
    destination.with_suffix(".provenance.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--metadata", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(validate_and_import(args.data, args.metadata, args.output), indent=2))


if __name__ == "__main__":
    main()
