"""Read official NHAMCS 2019-2022 public SAS files, preserving native IMMEDR."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

import pandas as pd

from ..paths import DEFAULT_KTAS_CSV

SOURCE_URL = "https://www.cdc.gov/nchs/nhamcs/documentation/index.html"
DOC_URL = "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc22-ed-508.pdf"
TARGET = "nhamcs_immediacy"
NUMERIC = ["age", "spo2", "respiratory_rate", "temperature", "heart_rate", "systolic", "diastolic", "pain_score"]
REASONS = ["reason_1", "reason_2", "reason_3"]
FEATURES = NUMERIC + REASONS
SOURCE_NUMERIC = {"AGE": "age", "POPCT": "spo2", "RESPR": "respiratory_rate", "TEMPF": "temperature",
                  "PULSE": "heart_rate", "BPSYS": "systolic", "BPDIAS": "diastolic", "PAINSCALE": "pain_score"}
BOUNDS = {"age": (16, 120), "spo2": (0, 100), "respiratory_rate": (0, 150), "temperature": (25, 45),
          "heart_rate": (0, 300), "systolic": (0, 300), "diastolic": (0, 200), "pain_score": (0, 10)}
ALLOWLIST = [*SOURCE_NUMERIC, "RFV1", "RFV2", "RFV3", "IMMEDR", "AGEFL", "YEAR", "HOSPCODE", "PATCODE", "PATWT", "CPSUM", "CSTRATM"]
LABELS = {"1": "Immediate", "2": "Emergent", "3": "Urgent", "4": "Semi-urgent", "5": "Nonurgent"}


def download_year(directory, year):
    if year not in {2019, 2020, 2021, 2022}:
        raise ValueError("Only the four reviewed NHAMCS releases are supported")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    name = f"ed{year}_sas.zip"
    url = f"https://ftp.cdc.gov/pub/Health_Statistics/NCHS/dataset_documentation/nhamcs/sas/{name}"
    path = directory / name
    if not path.exists():
        payload = urllib.request.urlopen(url, timeout=45).read()
        # Verify this is a data archive before preserving downloaded bytes.
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            if not any(n.lower().endswith(".sas7bdat") for n in archive.namelist()):
                raise ValueError("Official archive contains no SAS data table")
        path.write_bytes(payload)
    return path, {"name": name, "url": url, "bytes": path.stat().st_size,
                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def read_official_year(path):
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if n.lower().endswith(".sas7bdat")]
        if len(names) != 1:
            raise ValueError("Expected one official SAS data table per archive")
        # These releases use legacy single-byte text in metadata, including NBSP.
        data = pd.read_sas(io.BytesIO(archive.read(names[0])), format="sas7bdat", encoding="latin1")
    return data.loc[:, ALLOWLIST].copy()


def normalize_year(raw, year):
    missing = set(ALLOWLIST) - set(raw)
    if missing:
        raise ValueError(f"NHAMCS file missing reviewed columns: {sorted(missing)}")
    if not raw["YEAR"].eq(year).all():
        raise ValueError("Source year does not match the declared release")
    if raw[["HOSPCODE", "PATCODE"]].isna().any().any() or raw[["HOSPCODE", "PATCODE"]].duplicated().any():
        raise ValueError("Each source hospital/record key must be recorded and unique within a year")
    target = pd.to_numeric(raw["IMMEDR"], errors="coerce")
    if (~target.isin([-9, -8, 0, 1, 2, 3, 4, 5, 7])).any():
        raise ValueError("Undocumented NHAMCS IMMEDR code")
    if not raw["AGEFL"].isin([-9, 0, 1]).all():
        raise ValueError("Undocumented age provenance code")
    labelled = target.isin([1, 2, 3, 4, 5])
    observed_age = raw["AGEFL"].isin([0, 1])  # -9 is an imputed birth date, not a missing flag to ignore.
    age = pd.to_numeric(raw["AGE"], errors="coerce")
    adult = age.between(16, 120)
    keep = labelled & observed_age & adult
    out = pd.DataFrame(index=raw.index)
    invalid_counts, zero_counts = {}, {}
    for original, name in SOURCE_NUMERIC.items():
        value = pd.to_numeric(raw[original], errors="coerce")
        if name == "temperature":
            # SAS values retain the codebook's implied decimal: 981 -> 98.1 F.
            value = (value / 10 - 32) * (5 / 9)
        low, high = BOUNDS[name]
        invalid = ~value.between(low, high)
        invalid_counts[name] = int((invalid & keep).sum())
        out[name] = value.mask(invalid)
        zero_counts[name] = int((out[name].eq(0) & keep).sum())
    for source, name in zip(["RFV1", "RFV2", "RFV3"], REASONS):
        value = pd.to_numeric(raw[source], errors="coerce")
        valid = value.between(10050, 89990) & value.mod(1).eq(0)
        out[name] = value.where(valid).map(lambda n: str(int(n)) if pd.notna(n) else "UNKNOWN")
    out[TARGET] = target
    out["year"] = int(year)
    out["hospital_group"] = raw["HOSPCODE"].astype(int).astype(str)
    out["encounter_id"] = [hashlib.sha256(f"NHAMCS:{year}:{int(h)}:{int(p)}".encode()).hexdigest()[:24]
                           for h, p in zip(raw["HOSPCODE"], raw["PATCODE"])]
    out["source_row"] = raw.index + 2
    out["survey_weight"] = pd.to_numeric(raw["PATWT"], errors="coerce")
    out["survey_psu"] = raw["CPSUM"]
    out["survey_stratum"] = raw["CSTRATM"]
    out = out.loc[keep].copy()
    out[TARGET] = out[TARGET].astype(int).astype(str)
    if out.empty or not out["survey_weight"].gt(0).all():
        raise ValueError("Nonempty labelled cohort and positive survey weights required")
    profile = {"year": year, "raw_rows": len(raw), "retained_rows": len(out),
        "excluded_nonlabel_codes": {str(int(k)): int(v) for k, v in target[~labelled].value_counts().sort_index().items()},
        "excluded_labelled_imputed_age": int((labelled & ~observed_age).sum()),
        "excluded_labelled_observed_age_outside_scope": int((labelled & observed_age & ~adult).sum()),
        "class_counts": out[TARGET].value_counts().sort_index().to_dict(),
        "hospital_codes": int(out["hospital_group"].nunique()),
        "missing_numeric_fraction": {n: float(out[n].isna().mean()) for n in NUMERIC},
        "unsupported_or_sentinel_numeric_counts": invalid_counts, "recorded_zero_counts": zero_counts}
    return out, profile


def prepare(directory, output):
    output = Path(output)
    if output.suffix != ".csv" or output.resolve() == DEFAULT_KTAS_CSV.resolve():
        raise ValueError("Write to a separate native NHAMCS CSV")
    frames, profiles, manifest = [], [], []
    for year in [2019, 2020, 2021, 2022]:
        path, item = download_year(directory, year)
        frame, profile = normalize_year(read_official_year(path), year)
        frames.append(frame); profiles.append(profile); manifest.append(item)
    result = pd.concat(frames, ignore_index=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)
    profile = {"reviewed_on": "2026-11-04", "source_url": SOURCE_URL, "codebook_url": DOC_URL,
        "target": TARGET, "label_scale": "NHAMCS_IMMEDR", "schema_version": "nhamcs-native-v1", "label_names": LABELS,
        "feature_names": FEATURES, "numeric_features": NUMERIC, "coded_reason_features": REASONS,
        "raw_rows": sum(p["raw_rows"] for p in profiles), "retained_rows": len(result),
        "years": profiles, "download_manifest": manifest,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "decisions": ["Original non-imputed IMMEDR 1-5 only; no ESI or expert KTAS mapping.",
            "Source-imputed age excluded; source-reported ages retained, including topcoded ages per release.",
            "Initial vital signs only; documented negative/special sentinels become missing, measured zero retained.",
            "TEMPF has an implied decimal; divide by 10 before Fahrenheit-to-Celsius conversion.",
            "RFV1-3 are opaque categorical patient-reason codes, not diagnoses or invented English text.",
            "Injury variables excluded because CDC derives them partly from final diagnoses.",
            "No final vital signs, diagnoses, tests, treatment, waiting time, disposition, admission or outcomes as predictors.",
            "Year, masked hospital/record identifiers and survey design variables are metadata only.",
            "Hospital codes may be masked/split and are not established stable across years; patient identity unavailable.",
            "Dataset and artifacts stay local research outputs; no automatic merge, training or serving change."]}
    output.with_suffix(".provenance.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("../output/datasets/nhamcs_2019_2022"))
    parser.add_argument("--output", type=Path, default=Path("../output/datasets/nhamcs_2019_2022/native_intake.csv"))
    args = parser.parse_args()
    print(json.dumps(prepare(args.directory, args.output), indent=2))


if __name__ == "__main__":
    main()
