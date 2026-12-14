"""Acquire and audit the original pediatric MTS workbook; do not train or export KTAS.

Only aggregate information is written to the review. Patientnumber is a release
row key, not evidence of a stable patient identifier. xlrd reads XLS data without
executing workbook macros or embedded code.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
SOURCE_URL = "https://doi.org/10.1371/journal.pone.0083267.s002"
PAPER_URL = "https://doi.org/10.1371/journal.pone.0083267"
METADATA_URL = "https://api.figshare.com/v2/articles/901859"
DOWNLOAD_URL = "https://ndownloader.figshare.com/files/1348308"
SHA256 = "320dfc67436d0431acf9f7869bfdb7ab5b079ee432931a9d39b37319b76cf86c"
MD5 = "def923e3f0c3faa5455ad91f63ef01f9"
LABELS = ["Emergent", "Very urgent", "Urgent", "Standard", "Non urgent"]
NUMERIC = ["Age", "Respiratory rate", "Heart rate", "Temperature", "Oxygen saturation"]
COLUMNS = ["Patientnumber", "Hospital", "Arrival date", *NUMERIC, "Original MTS",
           "MTS 1", "Positive discriminator", "Presenting problem", "Hospitalisation"]


def acquire(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "Data_S1.xls"
    if path.exists():
        raw = path.read_bytes()
    else:
        with urllib.request.urlopen(DOWNLOAD_URL, timeout=60) as response:
            raw = response.read()
    if hashlib.sha256(raw).hexdigest() != SHA256 or hashlib.md5(raw).hexdigest() != MD5:
        raise ValueError("MTS source checksum mismatch; review the release before using it")
    if not path.exists():
        path.write_bytes(raw)
    return path


def audit(path):
    path = Path(path)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Review accepts only the checksum-pinned original MTS workbook")
    data = pd.read_excel(path, sheet_name="Database article plos one", engine="xlrd")
    data.columns = data.columns.str.strip()
    if data.columns.tolist() != COLUMNS or len(data) != 60735:
        raise ValueError("Unexpected MTS workbook schema or row count")
    for column in ["Original MTS", "MTS 1"]:
        if data[column].isna().any() or set(data[column]) != set(LABELS):
            raise ValueError("Unexpected native MTS labels")

    counts = lambda values: {str(k): int(v) for k, v in values.items()}
    rows = len(data)
    numeric = {name: {"missing": int(data[name].isna().sum()),
                     "missing_percent": float(data[name].isna().mean() * 100),
                     "zero_count": int(data[name].eq(0).sum()),
                     "minimum_observed": float(data[name].min()),
                     "maximum_observed": float(data[name].max())} for name in NUMERIC}
    sites = {str(name): {"rows": len(part),
                        "missing_counts": counts(part[NUMERIC].isna().sum()),
                        "native_class_counts": counts(part["Original MTS"].value_counts())}
             for name, part in data.groupby("Hospital")}
    table = pd.crosstab(data["Positive discriminator"], data["Original MTS"])
    modal_matches = int(table.max(axis=1).sum())
    active_paths = [ROOT / "backend/ml/models" / name for name in
                    ["triage_model.joblib", "ktas_neural_network.joblib"]]
    return {
        "reviewed_on": "2026-11-10", "dataset": "seiger_2014_pediatric_mts",
        "paper_url": PAPER_URL, "source_url": SOURCE_URL, "metadata_url": METADATA_URL,
        "download_url": DOWNLOAD_URL, "file": path.name, "bytes": len(raw),
        "sha256": SHA256, "figshare_md5": MD5,
        "license": "CC BY 4.0 (current Figshare release metadata)",
        "attribution": "Seiger et al. (2014), PLOS ONE 9(1): e83267",
        "records_verified": rows, "columns_verified": len(data.columns),
        "columns": data.columns.tolist(),
        "native_targets": {name: counts(data[name].value_counts().reindex(LABELS))
                           for name in ["Original MTS", "MTS 1"]},
        "population": "Pediatric emergency encounters, four hospitals in Netherlands, Portugal and UK",
        "population_cautions": {"documented_age_scope": "under 16 years",
            "observed_age_range_years": [float(data.Age.min()), float(data.Age.max())],
            "missing_age": int(data.Age.isna().sum()),
            "age_equal_16": int(data.Age.eq(16).sum()),
            "age_above_15": int(data.Age.gt(15).sum()),
            "article_abstract_rows": 60375,
            "article_detailed_results_rows": 60735},
        "numeric_fields": numeric, "sites": sites,
        "complete_age_and_four_vitals": int(data[NUMERIC].notna().all(axis=1).sum()),
        "all_four_vitals_missing": int(data[NUMERIC[1:]].isna().all(axis=1).sum()),
        "presenting_problem_counts": counts(data["Presenting problem"].value_counts()),
        "unique_release_row_keys": int(data.Patientnumber.nunique()),
        "stable_patient_identity_established": False,
        "discriminator_shortcut_audit": {
            "distinct_discriminators": len(table),
            "modal_label_matches_within_same_release": modal_matches,
            "modal_label_match_fraction_within_same_release": modal_matches / rows,
            "interpretation": "Descriptive same-release association, NOT fitted or held-out prediction accuracy. "
                              "The triage-selected discriminator is a decision element of the labelled protocol."},
        "missing_raksha_fields": ["systolic", "diastolic", "pain_score", "mental_status",
                                  "injury (dedicated binary field)", "chief_complaint (free text)"],
        "zero_policy": "Originals untouched; zeros counted, not silently treated as normal or missing.",
        "training_or_deployment_performed": False,
        "active_artifact_sha256_at_review": {
            str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in active_paths},
        "decision": "Candidate for separate native pediatric MTS research. Do not pool with adult expert KTAS.",
        "proposed_predictors": [*NUMERIC, "Presenting problem (native category)"],
        "exclude_from_primary_prediction": ["Patientnumber", "Hospital", "Arrival date", "MTS 1",
                                             "Positive discriminator", "Hospitalisation"],
        "evaluation_requirements": [
            "Retain all five native classes; use Original MTS as the target, not as a predictor.",
            "Keep a completely uninspected evaluation cohort; fit preprocessing and select models on training only.",
            "Evaluate each hospital separately and use hospital-held-out comparisons.",
            "Treat release row numbers as encounter keys; repeat patients cannot be reliably separated.",
            "Report per-class recall, high-acuity misses, macro-F1 and calibration alongside accuracy.",
            "Use pediatric preprocessing; review zero measurements and age boundaries before training."
        ]
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "output/datasets/seiger_2014_mts")
    parser.add_argument("--reader-dir", type=Path)
    parser.add_argument("--profile", type=Path, default=ROOT / "docs/MTS_DATASET_PROFILE.json")
    args = parser.parse_args()
    if args.reader_dir:
        sys.path.insert(0, str(args.reader_dir.resolve()))
    result = audit(acquire(args.directory))
    args.profile.parent.mkdir(parents=True, exist_ok=True)
    args.profile.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"records": result["records_verified"], "columns": result["columns_verified"],
                      "profile": str(args.profile.resolve()), "sha256": SHA256}))


if __name__ == "__main__":
    main()
