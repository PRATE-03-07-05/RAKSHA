"""Reviewed rich intake, honest unknowns, preprocessing isolation and nested splits."""
import json
from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest

from app.models import Role
from ml.data.ktas import load_dataset
from ml.data.import_records import validate_and_import
from ml.paths import DEFAULT_KTAS_CSV
from ml.preprocessing.features import FEATURE_NAMES, TARGET_NAME, build_feature_frame
from ml.preprocessing.pipeline import ComplaintVectorizer
from ml.training.neural_network import balanced_indices
from ml.training import experiments
from .conftest import auth_headers, make_user


def test_source_codebook_categories_preserve_undocumented_pain(tmp_path):
    original = pd.DataFrame({"Age": [30, 31, 32, 33], "Saturation": [98]*4,
        "RR": [20]*4, "BT": [37]*4, "HR": [80]*4, "SBP": [120]*4, "DBP": [80]*4,
        "NRS_pain": [None, 3, None, 0], "Pain": [0, 1, 2, 0],
        "Mental": [1, 2, 3, 4], "Injury": [1, 2, 1, 2], "KTAS_expert": [1, 2, 3, 4],
        "Chief_complain": ["cough"]*4})
    path = tmp_path / "source.csv"
    original.to_csv(path, index=False)
    data = load_dataset(path, require_all_classes=False)
    assert data["mental_status"].tolist() == ["ALERT", "VOICE", "PAIN", "UNRESPONSIVE"]
    assert data["injury"].tolist() == ["NO", "YES", "NO", "YES"]
    assert data["pain_present"].tolist() == ["UNKNOWN", "YES", "NO", "UNKNOWN"]
    assert np.isnan(data["pain_score"].iloc[0]) and data["pain_score"].iloc[3] == 0
    assert "pain_present" not in FEATURE_NAMES


def test_feature_frame_distinguishes_unknown_from_zero_and_absent():
    frame = build_feature_frame({"age": 40, "pain_score": 0, "chief_complaint": "Fever"})
    assert frame.loc[0, "pain_score"] == 0
    assert np.isnan(frame.loc[0, "spo2"])
    assert frame.loc[0, "mental_status"] == "UNKNOWN"
    assert frame.loc[0, "chief_complaint"] == "Fever"


def test_text_vocabulary_does_not_learn_validation_complaints():
    vectorizer = ComplaintVectorizer().fit(pd.DataFrame({"text": ["cough fever", "cough fever"]}))
    before = dict(vectorizer.vectorizer_.vocabulary_)
    vectorizer.transform(pd.DataFrame({"text": ["zzzz neverseen"]}))
    assert vectorizer.vectorizer_.vocabulary_ == before
    assert "zzz" not in before


def test_resampling_compares_original_partial_and_full_exposure():
    y = np.array(["1"] + ["2"]*4 + ["3"]*10)
    counts = []
    for strength in [0, .5, 1]:
        rows = balanced_indices(y, np.random.default_rng(42), strength)
        counts.append(np.unique(y[rows], return_counts=True)[1].tolist())
        assert set(rows) <= set(range(len(y)))
    assert counts == [[1, 4, 10], [6, 7, 10], [10, 10, 10]]


def test_grouped_nested_evaluation_excludes_outer_rows_from_selection(monkeypatch):
    data = load_dataset(DEFAULT_KTAS_CSV).groupby(TARGET_NAME).head(8).copy()
    data = pd.concat([data, data.groupby(TARGET_NAME).head(1)]).reset_index(drop=True)
    selected_on = []
    spec = {"id": "unit_lr", "family": "logistic_regression", "C": 1., "class_weight": None}
    args = SimpleNamespace(seed=42, outer_folds=3, cv_folds=2)

    class Search:
        def __init__(self):
            self.args = args

        def compare(self, training, names, specs, seed, label):
            selected_on.append(set(training.index))
            return [{"spec": spec}]

    result = experiments.nested_evaluation(data, Search())
    splits = experiments.grouped_splits(data, 3, 142)
    for selected_rows, (training, validation) in zip(selected_on, splits):
        assert selected_rows == set(data.iloc[training].index)
        assert not selected_rows & set(data.iloc[validation].index)
    assert all(fold["group_overlap"] == 0 for fold in result["folds"])
    assert len(result["predicted"]) == len(data)
    assert sorted(result["metrics"]["confusion_matrix"]["labels"]) == ["1", "2", "3", "4", "5"]


def test_historical_holdout_signatures_are_purged_from_training_without_using_labels():
    data = load_dataset(DEFAULT_KTAS_CSV).head(4)
    training = pd.concat([data.iloc[:2], data.iloc[[3]]]).copy()
    validation = data.iloc[[3]].copy()
    training.iloc[-1, training.columns.get_loc(TARGET_NAME)] = "1"
    cleaned, count = experiments.purge_overlap(training, validation)
    assert count == 1 and len(cleaned) == 2
    assert not set(experiments.row_groups(cleaned)) & set(experiments.row_groups(validation))


@pytest.mark.parametrize("status,expected", [("UNRESPONSIVE", "CRITICAL"), ("VOICE", "HIGH"), ("PAIN", "HIGH"), ("ALERT", "LOW")])
def test_recorded_mental_status_preserves_workflow_escalation(client, db, status, expected):
    user = make_user(db, Role.ASHA)
    response = client.post("/triage/assess", headers=auth_headers(user),
                           json={"age": 30, "mental_status": status, "spo2": 98})
    assert response.status_code == 200
    assert response.json()["risk_level"] == expected


def test_invalid_or_contradictory_intake_is_rejected(client, db):
    headers = auth_headers(make_user(db, Role.ASHA))
    for extra in [{"mental_status": "2"}, {"injury": "MAYBE"}, {"pain_score": 11},
                  {"pain_present": "NO", "pain_score": 5}]:
        assert client.post("/triage/assess", headers=headers,
                           json={"age": 30, **extra}).status_code == 422


def metadata_file(tmp_path, **changes):
    path = tmp_path / "metadata.json"
    path.write_text(json.dumps({"source_id": "public-unit-test", "label_scale": "KTAS",
        "label_source": "CLINICIAN_EXPERT", "temperature_unit": "C",
        "usage_authorization": "Public KTAS source, CC BY 4.0",
        "reviewer": "test-reviewer", "population_description": "Public Korean ED subset", **changes}), encoding="utf-8")
    return path


def test_future_import_preserves_source_labels_without_automatic_merge(tmp_path):
    data = load_dataset(DEFAULT_KTAS_CSV).head(3)
    source = tmp_path / "new.csv"
    data.to_csv(source, index=False)
    output = tmp_path / "validated.csv"
    manifest = validate_and_import(source, metadata_file(tmp_path), output)
    actual = load_dataset(output, require_all_classes=False)
    assert actual[TARGET_NAME].tolist() == data[TARGET_NAME].tolist()
    assert manifest["rows"] == 3 and output.with_suffix(".provenance.json").exists()


def test_import_rejects_incompatible_label_scale_and_unreviewed_metadata(tmp_path):
    for changes in [{"label_scale": "ESI"}, {"reviewer": "REPLACE_REVIEWER"}, {"temperature_unit": "F"}]:
        with pytest.raises(ValueError):
            validate_and_import(tmp_path / "missing.csv", metadata_file(tmp_path, **changes), tmp_path / "out.csv")


def test_import_rejects_direct_identifiers_before_export(tmp_path):
    data = load_dataset(DEFAULT_KTAS_CSV).head(2)
    data["Patient Name"] = "Not for research export"
    source = tmp_path / "identifiers.csv"
    data.to_csv(source, index=False)
    output = tmp_path / "out.csv"
    with pytest.raises(ValueError, match="identifying"):
        validate_and_import(source, metadata_file(tmp_path), output)
    assert not output.exists()
