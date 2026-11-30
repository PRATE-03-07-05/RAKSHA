"""Prepare a separate ESI research dataset from official MIMIC-IV-ED tables.

No download, label crosswalk, training, or serving-model replacement occurs.
Use the open demo to verify the adapter; full data requires authorized local files.
"""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import FEATURE_NAMES

ED_URL = "https://physionet.org/content/mimic-iv-ed/2.2/"
DEMO_URL = "https://physionet.org/content/mimic-iv-ed-demo/2.2/"
TRIAGE_DOC = "https://mimic.mit.edu/docs/iv/modules/ed/triage.html"
PATIENT_DOC = "https://mimic.mit.edu/docs/iv/modules/hosp/patients.html"
ESI_TARGET = "esi_acuity"
VITAL_COLUMNS = {"o2sat": "spo2", "resprate": "respiratory_rate",
                 "heartrate": "heart_rate", "sbp": "systolic", "dbp": "diastolic"}
# Match the current RAKSHA intake's supported ranges; retain exclusion counts.
# Values outside these limits need review, not clipping to a normal value.
SUPPORTED_RANGES = {"spo2": (1, 100), "respiratory_rate": (4, 80),
                    "heart_rate": (20, 250), "systolic": (40, 300), "diastolic": (20, 200)}


def _hash_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read(path, columns):
    # Only read the explicit intake allowlist. No discharge outcomes, future
    # measurements, diagnoses, interventions or date of death are imported.
    frame = pd.read_csv(path, usecols=columns, dtype={"subject_id": "string", "stay_id": "string"})
    return frame


def _identifier(series, label):
    values = series.astype("string")
    if values.isna().any() or not values.str.fullmatch(r"\d+").all():
        raise ValueError(f"Missing or invalid {label}")
    return values


def _token(value, kind):
    # These source identifiers are already deidentified by MIMIC. This hash is
    # for grouping only and is not an additional privacy/security guarantee.
    return hashlib.sha256(f"MIMIC-IV:{kind}:{value}".encode()).hexdigest()[:24]


def prepare(triage_path, stays_path, patients_path, output, dataset_kind="demo", authorization_note=""):
    if dataset_kind not in {"demo", "credentialed"}:
        raise ValueError("dataset_kind must be demo or credentialed")
    if dataset_kind == "credentialed" and not authorization_note.strip():
        raise ValueError("Record the authorized local source/access basis for credentialed data")
    destination = Path(output)
    source_paths = [Path(p) for p in [triage_path, stays_path, patients_path]]
    if destination.suffix.lower() != ".csv" or destination.resolve() in {
            DEFAULT_KTAS_CSV.resolve(), *(p.resolve() for p in source_paths)}:
        raise ValueError("Write to a separate ESI CSV; never overwrite a source or the KTAS data")
    triage = _read(triage_path, ["subject_id", "stay_id", "temperature", *VITAL_COLUMNS,
                                "pain", "acuity", "chiefcomplaint"])
    stays = _read(stays_path, ["subject_id", "stay_id", "intime"])
    patients = _read(patients_path, ["subject_id", "anchor_age", "anchor_year"])
    for frame in [triage, stays, patients]:
        frame["subject_id"] = _identifier(frame["subject_id"], "subject_id")
        if "stay_id" in frame:
            frame["stay_id"] = _identifier(frame["stay_id"], "stay_id")
            if frame["stay_id"].duplicated().any():
                raise ValueError("Duplicate stay_id; one intake row per ED encounter is required")
    if patients["subject_id"].duplicated().any():
        raise ValueError("Duplicate patient identity in patients table")
    joined = triage.merge(stays, on=["subject_id", "stay_id"], how="left",
                           validate="one_to_one", indicator=True)
    if not joined["_merge"].eq("both").all():
        raise ValueError("Every triage encounter must match its subject and stay in edstays")
    joined = joined.drop(columns="_merge").merge(patients, on="subject_id", how="left",
                                                  validate="many_to_one", indicator=True)
    if not joined["_merge"].eq("both").all():
        raise ValueError("Every encounter needs matching core patient age metadata")
    if dataset_kind == "demo" and joined["subject_id"].nunique() > 100:
        raise ValueError("The official demo has at most 100 patients; identify the correct source kind")
    intime = pd.to_datetime(joined["intime"], errors="coerce")
    anchor_age = pd.to_numeric(joined["anchor_age"], errors="coerce")
    anchor_year = pd.to_numeric(joined["anchor_year"], errors="coerce")
    if (intime.isna().any() or not anchor_age.between(0, 91).all()
            or not anchor_year.between(2000, 2300).all()
            or not anchor_age.mod(1).eq(0).all() or not anchor_year.mod(1).eq(0).all()):
        raise ValueError("Missing/invalid anchor age, anchor year or ED arrival time")
    # Approximate age at visit; source ages >89 in the anchor year are topcoded
    # to 91. Do not treat those values as precise ages or use dates as predictors.
    age = anchor_age + intime.dt.year - anchor_year
    acuity = pd.to_numeric(joined["acuity"], errors="coerce")
    missing_target = joined["acuity"].isna()
    if (~missing_target & ~acuity.isin([1, 2, 3, 4, 5])).any():
        raise ValueError("Recorded ESI acuity must be an integer from 1 through 5")
    eligible_age = age.between(16, 120)
    keep = ~missing_target & eligible_age
    out = pd.DataFrame(index=joined.index)
    out["age"] = age
    flags = {}
    for original, name in VITAL_COLUMNS.items():
        value = pd.to_numeric(joined[original], errors="coerce")
        low, high = SUPPORTED_RANGES[name]
        invalid = joined[original].notna() & (~value.between(low, high))
        flags[f"{name}_unsupported"] = invalid
        out[name] = value.mask(invalid)
    raw_temp = pd.to_numeric(joined["temperature"], errors="coerce")
    possible_celsius = raw_temp.between(25, 45)
    converted = (raw_temp - 32) * (5 / 9)
    invalid_temp = joined["temperature"].notna() & (~converted.between(30, 45))
    flags["temperature_possible_celsius"] = possible_celsius
    flags["temperature_unsupported"] = invalid_temp & ~possible_celsius
    out["temperature"] = converted.mask(invalid_temp)
    # Numeric pain only. Do not infer pain from complaint text or interpret
    # undocumented strings such as 'UTA', '10/10' or 'severe' as measurements.
    pain = pd.to_numeric(joined["pain"], errors="coerce")
    invalid_pain = joined["pain"].notna() & ~pain.between(0, 10)
    flags["pain_score_unparsed_or_unsupported"] = invalid_pain
    out["pain_score"] = pain.mask(invalid_pain)
    out["mental_status"] = "UNKNOWN"
    out["injury"] = "UNKNOWN"
    out["chief_complaint"] = joined["chiefcomplaint"].fillna("").astype(str)
    out["pain_present"] = "UNKNOWN"  # No independent pain-presence field in source.
    out[ESI_TARGET] = acuity
    out["patient_group"] = joined["subject_id"].map(lambda v: _token(v, "patient"))
    out["encounter_id"] = joined["stay_id"].map(lambda v: _token(v, "encounter"))
    out["age_topcoded"] = anchor_age.eq(91)
    out["quality_flags"] = [";".join(name for name, mask in flags.items() if mask.loc[i])
                            for i in out.index]
    out = out.loc[keep, [*FEATURE_NAMES, "pain_present", ESI_TARGET, "patient_group",
                         "encounter_id", "age_topcoded", "quality_flags"]].copy()
    if out.empty:
        raise ValueError("No adult encounters with recorded ESI labels remain")
    out[ESI_TARGET] = out[ESI_TARGET].astype(int)
    manifest = {
        "source": "MIMIC-IV-ED 2.2" + (" open demo + MIMIC-IV core demo 2.2" if dataset_kind == "demo" else " + core patient table"),
        "source_url": DEMO_URL if dataset_kind == "demo" else ED_URL,
        "dataset_kind": dataset_kind, "label_scale": "ESI", "target": ESI_TARGET,
        "schema_version": "esi-research-v1", "label_source": "ROUTINE_NURSE_TRIAGE",
        "authorization": "Official open demo, ODbL 1.0" if dataset_kind == "demo" else authorization_note,
        "license_url": "https://physionet.org/content/mimic-iv-ed-demo/view-license/2.2/" if dataset_kind == "demo"
                       else "https://physionet.org/content/mimic-iv-ed/view-license/2.2/",
        "source_sha256": {str(p.name): _hash_file(p) for p in source_paths},
        "input_rows": len(joined), "input_patients": int(joined["subject_id"].nunique()),
        "output_rows": len(out), "patients": int(out["patient_group"].nunique()),
        "excluded_missing_target": int(missing_target.sum()),
        "excluded_unsupported_age_with_label": int((~missing_target & ~eligible_age).sum()),
        "class_counts": {str(k): int(v) for k, v in out[ESI_TARGET].value_counts().sort_index().items()},
        "missing_fraction": {n: float(out[n].isna().mean()) for n in FEATURE_NAMES
                             if n not in {"mental_status", "injury", "chief_complaint"}},
        "quality_flag_counts_retained": {k: int(v.loc[keep].sum()) for k, v in flags.items()},
        "age_topcoded_rows": int(out["age_topcoded"].sum()),
        "feature_names": FEATURE_NAMES, "temperature_unit": "C",
        "transformations": ["Join triage to edstays by subject_id AND stay_id; join core patients by subject_id.",
            "Approximate visit age = anchor_age + arrival year - anchor_year; flag topcoded anchor ages.",
            "Fahrenheit to Celsius; possible Celsius-in-Fahrenheit-column values become missing and flagged, not guessed.",
            "Unsupported numeric entries become missing with counts; no clipping, zero filling or invented measurements.",
            "No mental-status/injury inference; original ESI target unchanged; identifiers used only for grouping.",
            "Only intake allowlisted columns; later vitals, outcomes, death, treatment, discharge diagnoses excluded."],
        "documentation": [TRIAGE_DOC, PATIENT_DOC],
        "status": "IMPORT_VALIDATED_ONLY; ESI not compatible with the expert KTAS serving model",
        "training_allowed_here": False,
        "limitations": ["Demo is a 100-patient subset and is not an accuracy benchmark.",
            "Full data are from a US emergency department; local RAKSHA validation is still required.",
            "ESI and KTAS cannot be interchanged; separate target/model or reviewed relabelling is needed.",
            "Approximate/topcoded ages; no precise triage timestamp; unsupported values need clinical review.",
            "Demo derivatives retain ODbL attribution/share-alike obligations; full data retain their DUA."],
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(destination, index=False)
    manifest["sha256"] = _hash_file(destination)
    destination.with_suffix(".provenance.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--triage", type=Path, required=True)
    parser.add_argument("--edstays", type=Path, required=True)
    parser.add_argument("--patients", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dataset-kind", choices=["demo", "credentialed"], default="demo")
    parser.add_argument("--authorization-note", default="")
    args = parser.parse_args()
    print(json.dumps(prepare(args.triage, args.edstays, args.patients, args.output,
                             args.dataset_kind, args.authorization_note), indent=2))


if __name__ == "__main__":
    main()
