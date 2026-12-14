"""External grades stay separate; only frozen hidden representations transfer."""
import copy

import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone
from sklearn.linear_model import LogisticRegression

from ml.data.ktas import load_dataset
from ml.data.prepare_iran_ed import ENCODER_FEATURES, SOURCE_TARGET, prepare
from ml.paths import DEFAULT_KTAS_CSV
from ml.preprocessing.features import FEATURE_NAMES
from ml.preprocessing.pipeline import build_pipeline
from ml.preprocessing.transfer import FrozenTriageEncoder
from ml.training import neural_network as nn
from ml.training.external_transfer import freeze_hidden, random_control, source_groups


def simple_encoder():
    return FrozenTriageEncoder(np.zeros(7), np.zeros(7), np.ones(7),
        (np.ones((7, 4)) * .01, np.ones((4, 2)) * .1),
        (np.zeros(4), np.zeros(2)), ENCODER_FEATURES.copy())


def test_external_import_preserves_native_grades_and_missingness_without_outcome_features(tmp_path):
    data = pd.DataFrame({"triage_code": [101, 102, 103], "age": [40, 50, 8],
        "O2Saturation": [98, None, 96], "RespiratoryRate": [18, 900, 20],
        "PulseRate": [80, 90, 100], "BlooddpressurSystol": [120, 110, 100],
        "BlooddpressurDiastol": [80, 70, 60], "PainGrade": [0, None, 4],
        "Temperature": [37, None, 38], "AVPU": ["A", "U", "V"], "TriageGrade": [2, 1, 4],
        "CriticalStatus": [1, 0, 1], "NeedFastExecute": [1, 2, 1],
        "ChiefComplaint": ["OUTCOME_SENTINEL"] * 3, "ref_specialist": ["OUTCOME_SENTINEL"] * 3})
    data = pd.concat([data, data.iloc[[0]]], ignore_index=True)
    source, output = tmp_path / "raw.csv", tmp_path / "separate.csv"
    data.to_csv(source, index=False)
    profile = prepare(source, output)
    actual = pd.read_csv(output)
    assert profile["output_rows"] == 2 and profile["excluded_unsupported_age"] == 1
    assert profile["removed_duplicate_adult_intake_rows"] == 1
    assert actual[SOURCE_TARGET].tolist() == [2, 1] and "ktas_expert" not in actual
    assert actual["pain_score"].iloc[0] == 0 and pd.isna(actual["pain_score"].iloc[1])
    assert pd.isna(actual["spo2"].iloc[1]) and pd.isna(actual["respiratory_rate"].iloc[1])
    assert profile["unsupported_measurement_counts"]["respiratory_rate"] == 1
    assert actual["mental_status"].tolist() == ["ALERT", "UNRESPONSIVE"]
    assert "OUTCOME_SENTINEL" not in output.read_text()
    assert not {"CriticalStatus", "NeedFastExecute", "triage_code", "ref_specialist"} & set(actual)
    with pytest.raises(ValueError, match="not expert KTAS"):
        load_dataset(output)


def test_frozen_encoder_clone_preserves_state_and_never_learns_targets():
    encoder = simple_encoder()
    data = pd.DataFrame(np.ones((10, 7)), columns=ENCODER_FEATURES)
    data.iloc[0, 1] = np.nan
    original = copy.deepcopy(encoder)
    cloned = clone(encoder).fit(data, np.arange(10))
    expected = np.maximum(0, np.nan_to_num(data.to_numpy()) @ encoder.weights[0]) @ encoder.weights[1]
    np.testing.assert_allclose(cloned.transform(data), expected)
    for before, after in zip(original.weights, encoder.weights):
        np.testing.assert_array_equal(before, after)
    assert not hasattr(cloned, "classes_") and not hasattr(cloned, "predict_proba")
    random = random_control(encoder, 42)
    assert random.transform(data).shape == cloned.transform(data).shape
    assert not np.allclose(random.transform(data), cloned.transform(data))
    np.testing.assert_array_equal(random.medians, encoder.medians)


def test_freeze_excludes_the_source_prediction_head():
    from types import SimpleNamespace
    numeric = SimpleNamespace(named_steps={
        "impute": SimpleNamespace(statistics_=np.zeros(7)),
        "scale": SimpleNamespace(mean_=np.zeros(7), scale_=np.ones(7))})
    source_model = SimpleNamespace(coefs_=[np.ones((7, 4)), np.ones((4, 2)), np.full((2, 5), 999)],
        intercepts_=[np.zeros(4), np.zeros(2), np.full(5, 999)])
    frozen = freeze_hidden(numeric, source_model)
    assert len(frozen.weights) == 2 and frozen.weights[-1].shape == (4, 2)
    source_model.coefs_[0][0, 0] = -123
    assert frozen.weights[0][0, 0] == 1  # independent copy


def test_source_partition_groups_connect_encounters_and_intake_duplicates_without_labels():
    data = pd.DataFrame(np.ones((4, 7)), columns=ENCODER_FEATURES)
    data["age"] = [30, 40, 40, 70]
    data["encounter_group"] = ["same", "same", "third", "independent"]
    data[SOURCE_TARGET] = ["1", "2", "3", "4"]
    groups = source_groups(data)
    assert groups[0] == groups[1] == groups[2] and groups[2] != groups[3]
    data[SOURCE_TARGET] = ["5"] * 4
    np.testing.assert_array_equal(groups, source_groups(data))


@pytest.mark.parametrize("neural", [False, True])
def test_transfer_pipeline_learns_only_ktas_head_and_preserves_external_state(neural):
    data = load_dataset(DEFAULT_KTAS_CSV).groupby("ktas_expert").head(10)
    frozen = simple_encoder()
    before = frozen.transform(data)
    classifier = nn.BalancedMLPClassifier(max_epochs=3, patience=1) if neural else LogisticRegression(max_iter=1500)
    pipeline = clone(build_pipeline(classifier, frozen_encoder=frozen))
    pipeline.fit(data[FEATURE_NAMES], data["ktas_expert"])
    np.testing.assert_array_equal(frozen.transform(data), before)
    assert set(pipeline.named_steps["clf"].classes_) == {"1", "2", "3", "4", "5"}
    np.testing.assert_allclose(pipeline.predict_proba(data[FEATURE_NAMES]).sum(axis=1), 1)
    if neural:
        assert pipeline.named_steps["clf"].training_details()["external_frozen_encoder"] is True


def test_neural_transfer_scaler_fits_inside_early_stopping_split(monkeypatch):
    data = load_dataset(DEFAULT_KTAS_CSV).groupby("ktas_expert").head(10)
    preprocessors = []
    factory = nn.build_preprocessor

    def track(*args, **kwargs):
        result = factory(*args, **kwargs)
        preprocessors.append(result)
        return result

    monkeypatch.setattr(nn, "build_preprocessor", track)
    frozen = simple_encoder()
    model = nn.BalancedMLPClassifier(max_epochs=2, patience=1, frozen_encoder=frozen).fit(
        data[FEATURE_NAMES], data["ktas_expert"].to_numpy())
    inner_scaler = preprocessors[0].named_transformers_["transfer"].named_steps["scale"]
    np.testing.assert_allclose(inner_scaler.mean_, frozen.transform(data.iloc[model.selection_train_indices_]).mean(axis=0))
    assert not set(model.selection_train_indices_) & set(model.validation_indices_)
    full_scaler = model.preprocessor_.named_transformers_["transfer"].named_steps["scale"]
    np.testing.assert_allclose(full_scaler.mean_, frozen.transform(data).mean(axis=0))
