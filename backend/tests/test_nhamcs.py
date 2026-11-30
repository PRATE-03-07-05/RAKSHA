"""NHAMCS sentinels, native targets, temporal split and validation isolation."""
import numpy as np
import pandas as pd
import pytest

from ml.data.ktas import load_dataset
from ml.data.prepare_nhamcs import LABELS, NUMERIC, REASONS, TARGET, normalize_year
from ml.training import nhamcs_models
from ml.training.nhamcs_benchmark import cluster_intervals, native_metrics, temporal_partitions


def source_rows():
    return pd.DataFrame({"AGE": [40., 50., 60., 8., 70., 30.], "AGEFL": [0, 1, -9, 0, 0, 0],
        "POPCT": [98, -9, 95, 97, 96, 0], "RESPR": [18, 0, 20, 22, 24, 0],
        "TEMPF": [981, 1004, 982, 983, 984, -9], "PULSE": [80, 0, 90, 100, 110, 998],
        "BPSYS": [120, 0, 130, 100, 140, -9], "BPDIAS": [80, 998, 90, 60, 100, -9],
        "PAINSCALE": [0, -8, 5, 4, 3, -9], "RFV1": [15451, 10100, 14400, 10050, 10400, -9],
        "RFV2": [-9]*6, "RFV3": [-9]*6, "IMMEDR": [1, 2, 3, 4, -8, 5],
        "YEAR": [2022]*6, "HOSPCODE": [1, 1, 2, 2, 3, 3], "PATCODE": [1, 2, 1, 2, 1, 2],
        "PATWT": [100.]*6, "CPSUM": [1]*6, "CSTRATM": [1]*6,
        "DIAG1": ["OUTCOME_SENTINEL"]*6, "INJURY": [1]*6, "ADMIT": [1]*6})


def test_nhamcs_decodes_temperature_and_missing_codes_preserving_real_zero(tmp_path):
    frame, profile = normalize_year(source_rows(), 2022)
    assert len(frame) == 3
    assert frame[TARGET].tolist() == ["1", "2", "5"]
    assert frame.temperature.iloc[:2].tolist() == pytest.approx([(98.1-32)*5/9, 38.])
    assert frame.pain_score.iloc[0] == 0 and pd.isna(frame.pain_score.iloc[1])
    assert frame.heart_rate.iloc[1] == 0 and pd.isna(frame.heart_rate.iloc[2])
    assert pd.isna(frame.spo2.iloc[1]) and frame.spo2.iloc[2] == 0
    assert pd.isna(frame.diastolic.iloc[1])
    assert frame.reason_1.tolist() == ["15451", "10100", "UNKNOWN"]
    assert profile["excluded_labelled_imputed_age"] == 1
    assert profile["excluded_labelled_observed_age_outside_scope"] == 1
    assert not {"DIAG1", "INJURY", "ADMIT", "IMMEDR"} & set(frame)
    output = tmp_path / "source.csv"
    frame.to_csv(output, index=False)
    assert "OUTCOME_SENTINEL" not in output.read_text()
    with pytest.raises(ValueError, match="NHAMCS"):
        load_dataset(output)


@pytest.mark.parametrize("corruption", ["wrong_year", "duplicate_record", "unknown_label"])
def test_nhamcs_rejects_source_semantic_errors(corruption):
    data = source_rows()
    if corruption == "wrong_year":
        data.loc[0, "YEAR"] = 2021
    elif corruption == "duplicate_record":
        data.loc[1, ["HOSPCODE", "PATCODE"]] = [1, 1]
    else:
        data.loc[0, "IMMEDR"] = 6
    with pytest.raises(ValueError):
        normalize_year(data, 2022)


def test_temporal_partition_separates_years_and_preserves_every_test_record():
    data = pd.DataFrame({"year": np.repeat([2019, 2020, 2021, 2022], 5),
        TARGET: list(LABELS)*4, "encounter_id": [f"record-{i}" for i in range(20)]})
    training, validation, test = temporal_partitions(data)
    assert set(training.year) == {2019, 2020} and set(validation.year) == {2021} and set(test.year) == {2022}
    assert len(test) == 5 and not set(training.encounter_id) & set(test.encounter_id)
    data.loc[19, "encounter_id"] = data.loc[0, "encounter_id"]
    with pytest.raises(ValueError, match="unique"):
        temporal_partitions(data)


def native_rows():
    rng = np.random.default_rng(7)
    frame = pd.DataFrame(rng.normal(size=(60, 8)), columns=NUMERIC)
    frame["age"] = np.arange(60) + 16
    frame.loc[::7, "heart_rate"] = np.nan
    for name in REASONS:
        frame[name] = ["15451", "10100", "UNKNOWN"]*20
    return frame, np.repeat(list(LABELS), 12)


def test_native_neural_vocabulary_and_scaling_exclude_inner_validation(monkeypatch):
    data, labels = native_rows()
    preprocessors = []
    factory = nhamcs_models.build_native_preprocessor

    def track():
        transformer = factory()
        preprocessors.append(transformer)
        return transformer

    monkeypatch.setattr(nhamcs_models, "build_native_preprocessor", track)
    model = nhamcs_models.NHAMCSNeuralClassifier(max_epochs=3, patience=1).fit(data, labels)
    inner = data.iloc[model.selection_train_indices_]
    imputer = preprocessors[0].named_transformers_["num"].named_steps["impute"]
    np.testing.assert_allclose(imputer.statistics_, inner[NUMERIC].median().to_numpy())
    assert not set(model.selection_train_indices_) & set(model.validation_indices_)
    assert model.training_details()["text_components"] is None
    wrong = data.copy()
    wrong[TARGET] = labels
    with pytest.raises(ValueError, match="schema"):
        nhamcs_models.NHAMCSNeuralClassifier().fit(wrong, labels)


def test_nhamcs_metrics_name_native_labels_and_cluster_intervals_are_repeatable():
    actual = np.array(["1", "2", "3", "4", "5"]*4)
    predicted = actual.copy();predicted[0] = "3"
    metrics = native_metrics(actual, predicted)
    assert metrics["accuracy"] == .95 and metrics["immediate_emergent_recall"] == .875
    assert metrics["label_scale"] == "NHAMCS_IMMEDR" and "urgent_recall_levels_1_2" not in metrics
    assert "recall_95_ci" not in metrics["per_class"]["1"]
    groups = np.repeat([1, 2, 3, 4], 5)
    first = cluster_intervals(actual, predicted, groups, seed=42)
    assert first == cluster_intervals(actual, predicted, groups, seed=42)
    assert first["accuracy_95_interval"][0] <= .95 <= first["accuracy_95_interval"][1]


def test_nhamcs_probability_metrics_use_immediate_emergent_classes_only():
    actual = np.array(["1", "2", "3", "4", "5"])
    probabilities = np.eye(5)
    metrics = native_metrics(actual, actual, probabilities)
    assert metrics["immediate_emergent_roc_auc"] == 1
    assert metrics["immediate_emergent_average_precision"] == 1


def test_larger_native_network_uses_reviewed_categories_and_signal_branch():
    # Test the native factory, including all-missing AVPU (not in this source).
    data, labels = native_rows()
    model = nhamcs_models.build_model({"family": "neural_network", "activation": "tanh", "solver": "adam",
        "layers": [24, 12], "clinical_signals": True, "max_epochs": 2, "patience": 1})
    model.fit(data, labels)
    classifier = model.named_steps["clf"]
    assert classifier.hidden_layer_sizes == (24, 12)
    assert "clinical_signals" in classifier.preprocessor_.named_transformers_
    assert classifier.training_details()["clinical_signal_features"] is True
    np.testing.assert_allclose(model.predict_proba(data).sum(axis=1), 1.)
