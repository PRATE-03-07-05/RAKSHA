"""Expand native NHAMCS intake research to 2015-2022 and five patient reasons.

Source data: official CDC/NCHS public SAS releases. Target remains IMMEDR, which
includes CDC-rescaled triage systems; it is neither expert KTAS nor native ESI.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

import pandas as pd

from .prepare_nhamcs import ALLOWLIST, LABELS, NUMERIC, SOURCE_URL, TARGET, normalize_year
from ..paths import DEFAULT_KTAS_CSV

YEARS = list(range(2015, 2023))
REASONS = [f"reason_{i}" for i in range(1, 6)]
FEATURES = NUMERIC + REASONS
SOURCE_ALLOWLIST = ALLOWLIST + ["RFV4", "RFV5"]
CODEBOOKS = {2015: "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc15_ed.pdf",
    2016: "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc16_ed.pdf",
    2017: "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc17_ed-508.pdf",
    2018: "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc18-ed-508.pdf",
    2022: "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc22-ed-508.pdf"}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def acquire_year(directory, year, existing_directory=None):
    if year not in YEARS:
        raise ValueError("Only reviewed 2015-2022 releases are supported")
    name = f"ed{year}-sas.zip" if year == 2015 else f"ed{year}_sas.zip"
    url = "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/dataset_documentation/nhamcs/sas/" + name
    path = Path(directory) / name
    old = Path(existing_directory) / name if existing_directory else None
    if old and old.exists():
        path = old
    if not path.exists():
        with urllib.request.urlopen(url, timeout=45) as response:
            payload = response.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            if len([n for n in archive.namelist() if n.lower().endswith(".sas7bdat")]) != 1:
                raise ValueError("Expected one SAS table in official archive")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    return path, {"year": year, "file": name, "url": url, "sha256": digest(path), "bytes": path.stat().st_size}


def read_year(path):
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".sas7bdat")]
        if len(names) != 1:
            raise ValueError("Expected exactly one official SAS data table")
        frame = pd.read_sas(io.BytesIO(archive.read(names[0])), format="sas7bdat", encoding="latin1")
    if not set(SOURCE_ALLOWLIST) <= set(frame):
        raise ValueError("Expanded source lacks reviewed intake fields")
    return frame[SOURCE_ALLOWLIST].copy()


def normalize_expanded(raw, year):
    if year not in YEARS or not set(SOURCE_ALLOWLIST) <= set(raw):
        raise ValueError("Unsupported year or incomplete expanded source")
    out, profile = normalize_year(raw[ALLOWLIST], year)
    for source, name in [("RFV4", "reason_4"), ("RFV5", "reason_5")]:
        values = pd.to_numeric(raw[source], errors="coerce")
        valid = values.between(10050, 89990) & values.mod(1).eq(0)
        codes = values.where(valid).map(lambda v: str(int(v)) if pd.notna(v) else "UNKNOWN")
        out[name] = codes.loc[out.index]
    profile["reason_missing_counts"] = {name: int(out[name].eq("UNKNOWN").sum()) for name in REASONS}
    return out[[*FEATURES, *[c for c in out if c not in FEATURES]]], profile


def prepare(directory, output, existing_directory=None):
    directory, output = Path(directory), Path(output)
    if output.suffix != ".csv" or output.resolve() == DEFAULT_KTAS_CSV.resolve():
        raise ValueError("Write to a separate native NHAMCS CSV")
    frames, profiles, downloads = [], [], []
    for year in YEARS:
        path, manifest = acquire_year(directory, year, existing_directory)
        frame, profile = normalize_expanded(read_year(path), year)
        frames.append(frame); profiles.append(profile); downloads.append(manifest)
        print(f"[import] {year}: {profile['retained_rows']}/{profile['raw_rows']} eligible", flush=True)
    result = pd.concat(frames, ignore_index=True)
    if result.encounter_id.duplicated().any():
        raise ValueError("Duplicate source encounter keys across releases")
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)
    profile = {"reviewed_on": "2026-11-10", "source_url": SOURCE_URL, "target": TARGET,
        "schema_version": "nhamcs-expanded-native-v1", "label_scale": "NHAMCS_IMMEDR", "labels": LABELS,
        "feature_names": FEATURES, "years": profiles, "download_manifest": downloads, "codebooks": CODEBOOKS,
        "raw_rows": sum(p["raw_rows"] for p in profiles), "eligible_rows": len(result), "sha256": digest(output),
        "decisions": ["Retain documented IMMEDR 1-5 only; missing/no-triage/unknown/DOA codes excluded.",
            "CDC rescales some 3/4-level hospital systems into these categories; no KTAS or ESI equivalence claimed.",
            "Keep recorded/calculated age 16-120; exclude age derived from source-imputed birth date.",
            "Only initial vital signs and five patient reason-for-visit codes enter predictors.",
            "Preserve measured zero; special/negative/out-of-range readings become missing and are counted.",
            "Divide TEMPF by ten before Fahrenheit-to-Celsius conversion.",
            "Reasons remain categorical codes; no invented English complaints, injury labels or diagnoses.",
            "No final vitals, tests, diagnoses, procedures, disposition, resource use or outcomes as predictors.",
            "Year, hospital/record keys, and survey variables remain metadata only.",
            "No stable patient IDs or established cross-year hospital IDs; later-year evaluation is not proof of patient/site independence.",
            "2022 has been inspected in prior experiments; subsequent comparisons are exploratory reuse."]}
    output.with_suffix(".provenance.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("../output/datasets/nhamcs_expanded"))
    parser.add_argument("--output", type=Path, default=Path("../output/datasets/nhamcs_expanded/native_intake.csv"))
    parser.add_argument("--existing-directory", type=Path, default=Path("../output/datasets/nhamcs_2019_2022"))
    args = parser.parse_args()
    profile = prepare(args.directory, args.output, args.existing_directory)
    print(json.dumps({"raw_rows": profile["raw_rows"], "eligible_rows": profile["eligible_rows"], "sha256": profile["sha256"]}))


if __name__ == "__main__":
    main()
