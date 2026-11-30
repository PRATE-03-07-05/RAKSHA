"""Prepare Yale's public 2018 release as a separate native-ESI research source."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from ..paths import DEFAULT_KTAS_CSV
from ..preprocessing.features import FEATURE_NAMES

SOURCE_URL = "https://github.com/yaleemmlc/admissionprediction"
PAPER_URL = "https://doi.org/10.1371/journal.pone.0201016"
RELEASE_SHA256 = "02f69ee4fa21d18c738de0ac10502cd8b7c716fe740fe1c00a77ad90f1b493b2"
ENCODER_FEATURES = ["age", "spo2", "respiratory_rate", "temperature", "heart_rate", "systolic", "diastolic"]
SOURCE_COLUMNS = {"age": "age", "triage_vital_o2": "spo2", "triage_vital_rr": "respiratory_rate",
    "triage_vital_temp": "temperature", "triage_vital_hr": "heart_rate",
    "triage_vital_sbp": "systolic", "triage_vital_dbp": "diastolic"}
ALLOWLIST = ["esi", "dep_name", *SOURCE_COLUMNS]
BOUNDS = {"age": (16, 120), "spo2": (1, 100), "respiratory_rate": (4, 80),
          "temperature": (30, 45), "heart_rate": (20, 250), "systolic": (40, 300), "diastolic": (20, 200)}


def read_rdata_columns(path, columns, reader_dir=None):
    """Stream only allowlisted vectors, avoiding a 972-column dataframe in RAM.

    pyreadr's pinned librdata parser has column callbacks; unselected vectors are
    released as the parser advances. No R code from the file is executed.
    """
    if reader_dir is not None:
        sys.path.insert(0, str(Path(reader_dir).resolve()))
    import pyreadr
    from pyreadr.librdata import Parser
    from pyreadr._pyreadr_parser import ListObjectsParser
    if pyreadr.__version__ != "0.5.7":
        raise ValueError("This selective reader is verified with pyreadr 0.5.7; install requirements-readers.txt")
    class MetadataParser(ListObjectsParser):
        def handle_row_name(self, name, index):
            # pyreadr 0.5.7's metadata parser lacks this callback for explicitly
            # named rows. Row names are not intake measurements or patient IDs.
            pass

    metadata = MetadataParser()
    metadata.parse(str(path))
    objects = metadata.object_list
    obj = next((o for o in objects if o["object_name"] == "df"), None)
    if obj is None or not set(columns) <= set(obj["columns"]):
        raise ValueError("Yale release must contain df with the reviewed intake columns")
    names = obj["columns"]
    selected = {i: name for i, name in enumerate(names) if name in columns}

    class IntakeParser(Parser):
        def __init__(self):
            self.column_index, self.current, self.pending_labels = -1, False, {}
            self.vectors, self.factors, self.types = {}, {}, {}

        def handle_table(self, name):
            self.current = name == "df"
            self.column_index = -1

        def handle_value_label(self, name, index):
            if self.current and self.column_index + 1 in selected:
                self.pending_labels[index+1] = name

        def handle_column(self, name, data_type, data, count):
            self.column_index += 1
            if self.current and self.column_index in selected:
                key = selected[self.column_index]
                self.vectors[key] = data if data is not None else []
                self.types[key] = data_type.name
                if self.pending_labels:
                    self.factors[key] = self.pending_labels.copy()
            self.pending_labels = {}

        def handle_text_value(self, name, index):
            if self.current and self.column_index in selected:
                self.vectors[selected[self.column_index]].append(name)

        def handle_row_name(self, name, index):
            pass

    parser = IntakeParser()
    parser.parse(str(path))
    values = {}
    for name in columns:
        if name not in parser.vectors:
            raise ValueError(f"Missing parsed intake vector {name}")
        series = pd.Series(parser.vectors[name])
        if name in parser.factors:
            series = series.map(parser.factors[name])
        elif parser.types[name] in {"INTEGER", "LOGICAL"}:
            series = series.mask(series <= -2147483648)
        values[name] = series
    return pd.DataFrame(values)


def prepare(source, output, reader_dir=None):
    source, output = Path(source), Path(output)
    if output.suffix != ".csv" or output.resolve() in {source.resolve(), DEFAULT_KTAS_CSV.resolve()}:
        raise ValueError("Write native ESI data to a separate CSV")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if source.suffix.lower() in {".rdata", ".rda"}:
        if digest != RELEASE_SHA256:
            raise ValueError("Yale RData differs from the reviewed public release")
        raw = read_rdata_columns(source, ALLOWLIST, reader_dir)
    else:
        raw = pd.read_csv(source, usecols=ALLOWLIST)
    target = pd.to_numeric(raw["esi"], errors="coerce")
    if (target.notna() & ~target.isin([1, 2, 3, 4, 5])).any():
        raise ValueError("Recorded ESI labels must be original integer levels 1-5")
    age = pd.to_numeric(raw["age"], errors="coerce")
    keep = target.notna() & age.between(16, 120)
    out = pd.DataFrame(index=raw.index)
    invalid_counts = {}
    for original, name in SOURCE_COLUMNS.items():
        values = pd.to_numeric(raw[original], errors="coerce")
        if name == "temperature":
            values = (values - 32) * (5 / 9)
        invalid = raw[original].notna() & ~values.between(*BOUNDS[name])
        invalid_counts[name] = int((invalid & keep).sum())
        out[name] = values.mask(invalid)
    out["pain_score"] = np.nan
    out["mental_status"] = "UNKNOWN"
    out["injury"] = "UNKNOWN"
    out["chief_complaint"] = ""
    out["esi_acuity"] = target
    out["site"] = raw["dep_name"].fillna("UNKNOWN").astype(str)
    out["source_row"] = raw.index + 2
    # The de-identified public dataframe has no stable patient/encounter IDs.
    # A source row key identifies a row only; signature groups provide a partial
    # duplicate safeguard downstream, not a claim of independent patients.
    out["encounter_group"] = out["source_row"].map(lambda i: hashlib.sha256(f"yale-row:{i}".encode()).hexdigest()[:24])
    out = out.loc[keep, [*FEATURE_NAMES, "esi_acuity", "site", "source_row", "encounter_group"]].copy()
    if out.empty:
        raise ValueError("No labelled adult ESI rows remain")
    out["esi_acuity"] = out["esi_acuity"].astype(int)
    profile = {"reviewed_on": "2026-11-04", "source_url": SOURCE_URL, "paper_url": PAPER_URL,
        "archive_url": "https://zenodo.org/records/1308993",
        "authors": ["Woo Suk Hong", "Adrian Haimovich", "R. Andrew Taylor"],
        "access": "Author's public processed research release; cite original paper; separate dataset licence not explicitly stated",
        "source_sha256": digest, "input_rows": len(raw), "output_rows": len(out),
        "excluded_missing_esi": int(target.isna().sum()),
        "excluded_unsupported_age_with_label": int((target.notna() & ~age.between(16, 120)).sum()),
        "schema_version": "yale-esi-intake-v1", "target": "esi_acuity", "label_scale": "ESI",
        "class_counts": {str(k): int(v) for k, v in out["esi_acuity"].value_counts().sort_index().items()},
        "site_counts": out["site"].value_counts().to_dict(), "encoder_features": ENCODER_FEATURES,
        "unsupported_measurement_counts": invalid_counts,
        "missing_fraction": {n: float(out[n].isna().mean()) for n in ENCODER_FEATURES},
        "limitations": ["Source triage vitals average measurements up to rooming, not a single initial-triage timestamp.",
            "Original preprocessing discards some outliers, including SpO2 >=100; unreleased readings cannot be restored.",
            "No stable patient IDs in released dataframe; signature grouping cannot prove patient independence.",
            "No pain rating or English complaint text imported; no historical diagnoses, labs, treatment, disposition or admission target.",
            "Native ESI labels are not expert KTAS labels; no pooling or crosswalk.",
            "Local research only; original public files and derived row-level data are not committed or redistributed."]}
    output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(output, index=False)
    profile["sha256"] = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".provenance.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reader-dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.output, args.reader_dir), indent=2))


if __name__ == "__main__":
    main()
