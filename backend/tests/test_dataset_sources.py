"""Dataset joins, units, target isolation and training-fold policy controls."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone
from sklearn.linear_model import LogisticRegression

from ml.data.ktas import load_dataset
from ml.data.prepare_mimic_ed import ESI_TARGET, prepare
from ml.paths import DEFAULT_KTAS_CSV
from ml.preprocessing.features import FEATURE_NAMES
from ml.preprocessing.pipeline import build_pipeline, build_preprocessor
from ml.training import dataset_robustness as audit
from ml.training.neural_network import BalancedMLPClassifier


def mimic_tables(tmp_path):
    triage = pd.DataFrame({
        "subject_id": [100, 100, 200, 300], "stay_id": [10, 11, 20, 30],
        "temperature": [98.6, 37, None, 102.2], "heartrate": [70, 80, 90, 85],
        "resprate": [16, 18, 20, 22], "o2sat": [98, None, 300, 96],
        "sbp": [120, 125, 110, 130], "dbp": [80, 85, 70, 80],
        "pain": ["0", "UTA", "10/10", "4"], "acuity": [2, 3, 4, None],
        "chiefcomplaint": ["Chest discomfort", "Fever", "Arm injury", "Cough"],
        "discharge_diagnosis": ["OUTCOME_SENTINEL"] * 4,
    })
    stays = pd.DataFrame({"subject_id": [100, 100, 200, 300], "stay_id": [10, 11, 20, 30],
        "intime": ["2151-01-01", "2153-02-01", "2150-02-01", "2150-03-01"],
        "disposition": ["ADMITTED", "HOME", "HOME", "EXPIRED"]})
    patients = pd.DataFrame({"subject_id": [100, 200, 300], "anchor_age": [60, 91, 40],
        "anchor_year": [2150, 2150, 2150], "dod": ["OUTCOME_SENTINEL"] * 3})
    paths = [tmp_path / f"{name}.csv" for name in ["triage", "edstays", "patients"]]
    for df, path in zip([triage, stays, patients], paths):
        df.to_csv(path, index=False)
    return paths


def test_mimic_join_converts_units_preserves_unknowns_and_excludes_outcomes(tmp_path):
    paths = mimic_tables(tmp_path)
    output = tmp_path / "esi.csv"
    manifest = prepare(*paths, output)
    actual = pd.read_csv(output)
    assert len(actual) == 3 and manifest["excluded_missing_target"] == 1
    assert actual["age"].tolist() == [61, 63, 91]
    assert actual["age_topcoded"].tolist() == [False, False, True]
    assert actual.loc[0, "temperature"] == pytest.approx(37)
    assert pd.isna(actual.loc[1, "temperature"])  # ambiguous unit never guessed
    assert "temperature_possible_celsius" in actual.loc[1, "quality_flags"]
    assert actual.loc[0, "pain_score"] == 0  # measured zero stays distinct
    assert actual.loc[1:, "pain_score"].isna().all()
    assert pd.isna(actual.loc[2, "spo2"]) and "spo2_unsupported" in actual.loc[2, "quality_flags"]
    assert actual[ESI_TARGET].tolist() == [2, 3, 4]
    assert actual["patient_group"].iloc[0] == actual["patient_group"].iloc[1]
    assert actual["patient_group"].iloc[0] != actual["patient_group"].iloc[2]
    assert actual["encounter_id"].is_unique
    assert actual["mental_status"].eq("UNKNOWN").all() and actual["injury"].eq("UNKNOWN").all()
    assert "OUTCOME_SENTINEL" not in output.read_text()
    assert not {"subject_id", "stay_id", "intime", "disposition", "dod", "ktas_expert"} & set(actual)
    assert manifest["label_scale"] == "ESI" and manifest["training_allowed_here"] is False
    assert output.with_suffix(".provenance.json").exists()
    with pytest.raises(ValueError, match="ESI"):
        load_dataset(output)


@pytest.mark.parametrize("corruption", ["mismatched_subject", "duplicate_stay", "missing_patient", "bad_label"])
def test_mimic_rejects_invalid_identity_joins_and_labels(tmp_path, corruption):
    paths = mimic_tables(tmp_path)
    if corruption == "mismatched_subject":
        data = pd.read_csv(paths[1])
        data.loc[0, "subject_id"] = 999
        data.to_csv(paths[1], index=False)
    elif corruption == "duplicate_stay":
        data = pd.read_csv(paths[0])
        pd.concat([data, data.iloc[[0]]]).to_csv(paths[0], index=False)
    elif corruption == "missing_patient":
        pd.read_csv(paths[2]).iloc[1:].to_csv(paths[2], index=False)
    else:
        data = pd.read_csv(paths[0])
        data.loc[0, "acuity"] = 2.5
        data.to_csv(paths[0], index=False)
    output = tmp_path / "out.csv"
    with pytest.raises(ValueError):
        prepare(*paths, output)
    assert not output.exists()


def test_mimic_requires_full_source_access_provenance_and_protects_ktas(tmp_path):
    paths = mimic_tables(tmp_path)
    with pytest.raises(ValueError, match="authorized"):
        prepare(*paths, tmp_path / "out.csv", dataset_kind="credentialed")
    with pytest.raises(ValueError, match="separate ESI"):
        prepare(*paths, DEFAULT_KTAS_CSV)


def test_missing_indicator_policy_changes_numeric_transform_without_fitting_on_validation():
    data = load_dataset(DEFAULT_KTAS_CSV).head(30)[FEATURE_NAMES].copy()
    data.loc[data.index[0], "heart_rate"] = np.nan
    training, validation = data.iloc[:20].copy(), data.iloc[20:].copy()
    validation["heart_rate"] = 9000
    with_flags = build_preprocessor(missing_indicators=True).fit(training)
    without_flags = build_preprocessor(missing_indicators=False).fit(training)
    assert with_flags.transform(validation).shape[1] > without_flags.transform(validation).shape[1]
    for pre in [with_flags, without_flags]:
        imputer = pre.named_transformers_["num"].named_steps["impute"]
        heart_index = list(pre.transformers_[0][2]).index("heart_rate")
        assert imputer.statistics_[heart_index] == pytest.approx(training["heart_rate"].median())


def test_no_spo2_policy_truly_ignores_spo2_and_propagates_neural_flag():
    data = load_dataset(DEFAULT_KTAS_CSV).groupby("ktas_expert").head(10)
    policy = next(p for p in audit.POLICIES if p["id"] == "without_spo2")
    pipe = build_pipeline(LogisticRegression(max_iter=1000), policy["features"]).fit(data, data["ktas_expert"])
    altered = data.copy()
    altered["spo2"] = 2
    np.testing.assert_allclose(pipe.predict_proba(data), pipe.predict_proba(altered))
    neural = build_pipeline(BalancedMLPClassifier(max_epochs=2, patience=1), missing_indicators=False)
    cloned = clone(neural).fit(data[FEATURE_NAMES], data["ktas_expert"])
    assert cloned.named_steps["clf"].training_details()["missing_indicators"] is False
    imputer = cloned.named_steps["clf"].preprocessor_.named_transformers_["num"].named_steps["impute"]
    assert imputer.add_indicator is False


def test_policy_nested_selection_cannot_access_outer_validation(monkeypatch):
    data = load_dataset(DEFAULT_KTAS_CSV).groupby("ktas_expert").head(9).reset_index(drop=True)
    selected_rows = []
    spec = {"id": "unit_lr", "family": "logistic_regression", "C": 1., "class_weight": None}

    class Search:
        args = SimpleNamespace(seed=42, cv_folds=2, outer_folds=3)

        def compare(self, training, policy, seed, label):
            selected_rows.append(set(training.index))
            return [{"spec": spec}]

    result = audit.nested_policy_evaluation(data, audit.POLICIES[1], Search())
    for selection, (training, validation) in zip(selected_rows, audit.grouped_splits(data, 3, 142)):
        assert selection == set(training) and not selection & set(validation)
    assert len(result["predicted"]) == len(data)
    assert all(f["group_overlap"] == 0 for f in result["folds"])
