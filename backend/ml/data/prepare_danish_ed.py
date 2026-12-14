"""Import the CC0 Danish ED release without mixing its colours with expert KTAS.

The two original RData files are also published by OpenIntro. Their bytes match
Dryad's MD5 digests; SHA256 pins below protect the reviewed release. No R code is
executed. Row numbers identify release rows, not patients.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

import numpy as np
import pandas as pd

from ..paths import DEFAULT_KTAS_CSV

SOURCE_URL = "https://doi.org/10.5061/dryad.m2bq5"
PAPER_URL = "https://doi.org/10.1186/s13049-017-0458-x"
TARGET = "danish_triage_colour"
FEATURES = ["age", "spo2", "respiratory_rate", "heart_rate", "systolic"]
LABELS = ["red", "orange", "yellow", "green", "blue"]  # decreasing urgency
TRAIN_LABELS = LABELS[:-1]
OPENINTRO_COMMIT = "be3dc62dd51954975085c7520fd5967226a195b1"
RELEASES = {
    "primary_2009_2010": {
        "file": "PrimaryDataAkutDB_Upload2017.rda", "folder": "danish_ed_primary",
        "sha256": "2254d025b1cfe354229d6cee1102a40b7940cd3c152ef520c4b69a39ffee6508",
        "md5": "9cfaf77268abd74ca71d02c051f70850", "dryad_file_id": 27091,
        "scale": "HAPT", "mapping": {"age": "age", "saturation": "spo2",
            "respirationsfrekvens": "respiratory_rate", "puls": "heart_rate", "systoliskblodtryk": "systolic"}},
    "later_2013": {
        "file": "ValidationDataTriageDB_Upload2017.rda", "folder": "danish_ed_validation",
        "sha256": "1046369dfe896a831207397c77ad16e61e83b40d7c54e684207828b43117c758",
        "md5": "dc03e6c8874b1ad9a47b94944904370d", "dryad_file_id": 27093,
        "scale": "DEPT", "mapping": {"age": "age", "sat": "spo2",
            "rf": "respiratory_rate", "puls": "heart_rate", "bts": "systolic"}},
}
BOUNDS = {"age": (16, 120), "spo2": (0, 100), "respiratory_rate": (0, 120),
          "heart_rate": (0, 300), "systolic": (0, 350)}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def download(directory):
    """Acquire checksum-pinned public CC0 originals through OpenIntro."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    manifest = {"dataset": SOURCE_URL, "license": "CC0-1.0", "commit": OPENINTRO_COMMIT, "files": []}
    for release in RELEASES.values():
        url = (f"https://raw.githubusercontent.com/OpenIntroStat/openintro/{OPENINTRO_COMMIT}"
               f"/data-raw/{release['folder']}/{release['file']}")
        target = directory / release["file"]
        if target.exists():
            raw = target.read_bytes()
        else:
            with urllib.request.urlopen(url, timeout=60) as response:
                raw = response.read()
        if (hashlib.sha256(raw).hexdigest() != release["sha256"] or
                hashlib.md5(raw).hexdigest() != release["md5"]):
            raise ValueError("Danish release checksum mismatch; review the source before training")
        if not target.exists():
            target.write_bytes(raw)
        manifest["files"].append({"path": release["file"], "url": url,
            "sha256": release["sha256"], "dryad_md5": release["md5"],
            "dryad_metadata_url": f"https://datadryad.org/api/v2/files/{release['dryad_file_id']}"})
    (directory / "acquisition_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def normalize_cohort(raw, cohort):
    if cohort not in RELEASES:
        raise ValueError("Unknown Danish cohort")
    release = RELEASES[cohort]
    required = ["triage", *release["mapping"]]
    if not set(required) <= set(raw):
        raise ValueError(f"Missing reviewed Danish intake columns: {set(required) - set(raw)}")
    # Never manufacture a label, translate colour into KTAS, or use outcome/lab columns.
    labels = raw["triage"].astype("string").str.strip().str.lower()
    allowed = TRAIN_LABELS if cohort == "primary_2009_2010" else LABELS
    if not labels.dropna().isin(allowed).all():
        raise ValueError("Unexpected native Danish triage colour")
    age = pd.to_numeric(raw["age"], errors="coerce")
    keep = labels.notna() & age.between(*BOUNDS["age"])
    output = pd.DataFrame(index=raw.index)
    invalid, nonnumeric = {}, {}
    for source, name in release["mapping"].items():
        values = pd.to_numeric(raw[source], errors="coerce").astype(float)
        nonnumeric[name] = int((values.isna() & raw[source].notna()).sum())
        outside = values.notna() & ~values.between(*BOUNDS[name])
        invalid[name] = int(outside.sum())
        output[name] = values.mask(outside)
    output[TARGET] = labels
    output["cohort"] = cohort
    output["label_scale"] = release["scale"]
    output["source_row"] = np.arange(1, len(raw) + 1)
    output["release_row_id"] = cohort + ":" + output["source_row"].astype(str)
    output = output.loc[keep].reset_index(drop=True)
    vitals = FEATURES[1:]
    profile = {"raw_rows": len(raw), "eligible_rows": len(output),
        "excluded_missing_label": int(labels.isna().sum()),
        "excluded_labelled_missing_or_out_of_scope_age": int((labels.notna() & ~age.between(*BOUNDS['age'])).sum()),
        "native_class_counts": {str(k): int(v) for k, v in output[TARGET].value_counts().items()},
        "missing_counts": {k: int(output[k].isna().sum()) for k in FEATURES},
        "out_of_range_to_missing_all_source_rows": invalid,
        "unparseable_to_missing_all_source_rows": nonnumeric,
        "all_four_vitals_recorded_zero": int(output[vitals].eq(0).all(axis=1).sum()),
        "all_four_vitals_missing": int(output[vitals].isna().all(axis=1).sum()),
        "zero_policy": "Preserve zero; source readmes do not document zero as a missing-value sentinel.",
        "excluded_source_columns": [c for c in raw if c not in required]}
    return output, profile


def prepare(source_dir, output, reader_dir=None):
    source_dir, output = Path(source_dir), Path(output)
    if output.suffix != ".csv" or output.resolve() == DEFAULT_KTAS_CSV.resolve():
        raise ValueError("Write native Danish data to a separate CSV")
    if reader_dir is not None:
        sys.path.insert(0, str(Path(reader_dir).resolve()))
    import pyreadr
    if pyreadr.__version__ != "0.5.7":
        raise ValueError("Use the reviewed pyreadr 0.5.7 reader")
    frames, cohorts = [], {}
    for cohort, release in RELEASES.items():
        path = source_dir / release["file"]
        if sha256(path) != release["sha256"]:
            raise ValueError("Danish source differs from the reviewed release")
        objects = pyreadr.read_r(str(path))
        if set(objects) != {"data"}:
            raise ValueError("Expected exactly the reviewed data object")
        normalized, profile = normalize_cohort(objects["data"], cohort)
        cohorts[cohort] = {**profile, "sha256": release["sha256"], "label_scale": release["scale"]}
        frames.append(normalized)
    data = pd.concat(frames, ignore_index=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(output, index=False)
    profile = {"source_url": SOURCE_URL, "paper_url": PAPER_URL, "license": "CC0-1.0",
        "target": TARGET, "features": FEATURES, "cohorts": cohorts, "raw_rows": sum(p["raw_rows"] for p in cohorts.values()),
        "eligible_rows": len(data), "derived_sha256": sha256(output),
        "population": "Selected Danish adult emergency admissions; not all ED arrivals, not pediatric validation.",
        "age_policy": "Recorded age rounded down; retain 16-120. Exact age >16 cannot be reconstructed.",
        "patient_ids_available": False,
        "missing_raksha_inputs": ["temperature", "diastolic", "pain_score", "mental_status", "injury", "chief_complaint"],
        "gcs_policy": "GCS exists only in primary release. Excluded from shared-feature temporal experiment; never translated to AVPU.",
        "sex_policy": "Available but outside the current KTAS feature schema; excluded from this shared-feature experiment.",
        "lab_outcome_policy": "All blood tests, mortality, ICU use, readmission and length of stay excluded from predictors.",
        "known_shift": "HAPT earlier vs DEPT later; blue absent in training; no ESI/KTAS crosswalk."}
    output.with_suffix(".profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reader-dir", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    if args.download:
        download(args.source_dir)
    print(json.dumps(prepare(args.source_dir, args.output, args.reader_dir), indent=2))


if __name__ == "__main__":
    main()
