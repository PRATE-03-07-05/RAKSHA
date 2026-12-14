"""Native ordinal targets, threshold probability coherence and fit isolation."""
import inspect

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone
from sklearn.neural_network import MLPClassifier

from ml.preprocessing.features import CLASS_NAMES, FEATURE_NAMES
from ml.training import ordinal_neural as ordinal

HAS_WEIGHTS = "sample_weight" in inspect.signature(MLPClassifier.partial_fit).parameters


def intake_rows():
    rng = np.random.default_rng(31)
    rows = 60
    frame = pd.DataFrame({
        "age": rng.integers(16, 85, rows).astype(float),
        "spo2": rng.integers(90, 100, rows).astype(float),
        "respiratory_rate": rng.integers(12, 32, rows).astype(float),
        "temperature": rng.uniform(36, 40, rows),
        "heart_rate": rng.integers(50, 150, rows).astype(float),
        "systolic": rng.integers(90, 170, rows).astype(float),
        "diastolic": rng.integers(50, 100, rows).astype(float),
        "pain_score": rng.integers(0, 11, rows).astype(float),
        "mental_status": ["ALERT", "VOICE", "UNKNOWN"] * 20,
        "injury": ["YES", "NO", "UNKNOWN"] * 20,
        "chief_complaint": ["breathing difficulty", "abdominal pain", "injured hand"] * 20,
    })[FEATURE_NAMES]
    frame.loc[::7, "spo2"] = np.nan
    return frame, np.repeat(CLASS_NAMES, 12)


def tiny(**kwargs):
    parameters = {"hidden_layer_sizes": (4, 3), "max_epochs": 2, "patience": 1,
                  "text_components": 3, "weight_power": 0.}
    return ordinal.OrdinalNeuralClassifier(**(parameters | kwargs))


def test_four_heads_receive_original_threshold_targets_and_distinct_fixed_seeds(monkeypatch):
    frame, labels = intake_rows()
    captured = []
    original_fit = ordinal.BalancedMLPClassifier.fit

    def track(self, X, y):
        captured.append((X.copy(), np.asarray(y).copy(), self.random_state))
        return original_fit(self, X, y)

    monkeypatch.setattr(ordinal.BalancedMLPClassifier, "fit", track)
    model = tiny().fit(frame, labels)
    assert len(model.heads_) == 4
    assert model.head_seeds_ == (43, 44, 45, 46)
    np.testing.assert_array_equal(model.classes_, CLASS_NAMES)
    for threshold, (raw, target, seed), head in zip(range(1, 5), captured, model.heads_):
        pd.testing.assert_frame_equal(raw, frame)
        np.testing.assert_array_equal(target, np.where(labels.astype(int) > threshold, "1", "0"))
        assert seed == 42 + threshold
        assert head.balance_strength == 0.
        assert head.clinical_signals is True
        assert head.group_early_stopping is True
    details = model.training_details()
    assert details["head_count"] == 4
    assert details["parameter_count"] == sum(head.training_details()["parameter_count"] for head in model.heads_)
    assert [head["threshold"] for head in details["heads"]] == [1, 2, 3, 4]
    assert details["probabilities_calibrated"] is False


def test_ordinal_metadata_distinguishes_sigmoid_units_from_binary_probability_columns():
    frame, labels = intake_rows()
    model = tiny().fit(frame, labels)
    details = model.training_details()
    total_parameters = 0
    for head, row in zip(model.heads_, details["heads"]):
        metadata = row["neural_training"]
        architecture = metadata["architecture"]
        assert metadata["output_activation"] == "logistic"
        assert architecture[-1] == 1
        assert head.network_.coefs_[-1].shape[1] == 1
        assert metadata["output_class_names"] == ["0", "1"]
        assert head.predict_proba(frame).shape == (len(frame), 2)
        # A two-output-unit description would overcount the actual binary head.
        architectural_count = sum((fan_in + 1) * fan_out for fan_in, fan_out
                                  in zip(architecture[:-1], architecture[1:]))
        actual_count = sum(weights.size for weights in head.network_.coefs_) + sum(
            bias.size for bias in head.network_.intercepts_)
        assert metadata["parameter_count"] == architectural_count == actual_count
        total_parameters += actual_count
    assert details["parameter_count"] == total_parameters


class FixedBinaryHead:
    def __init__(self, positive, reverse=False):
        self.classes_ = np.array(["1", "0"] if reverse else ["0", "1"])
        self.probabilities = np.array([positive, 1. - positive] if reverse else [1. - positive, positive])

    def predict_proba(self, X):
        return np.tile(self.probabilities, (len(X), 1))

    def fit(self, *args, **kwargs):
        raise AssertionError("Ordinal projection must not fit a head or see evaluation labels")


def test_crossing_cumulative_heads_project_to_valid_native_probabilities_without_fitting():
    frame, _ = intake_rows()
    model = tiny()
    model.classes_ = np.array(CLASS_NAMES)
    model.heads_ = [FixedBinaryHead(.9), FixedBinaryHead(.4, reverse=True),
                    FixedBinaryHead(.8), FixedBinaryHead(.1, reverse=True)]
    # PAV merges the crossing middle heads: [.9,.4,.8,.1] -> [.9,.6,.6,.1].
    expected = np.tile([.1, .3, 0., .5, .1], (len(frame), 1))
    probabilities = model.predict_proba(frame)
    np.testing.assert_allclose(probabilities, expected)
    np.testing.assert_allclose(probabilities.sum(axis=1), 1.)
    assert (probabilities >= 0.).all()
    np.testing.assert_array_equal(model.predict(frame), np.full(len(frame), "4"))


def test_projection_respects_probability_bounds():
    frame, _ = intake_rows()
    model = tiny()
    model.classes_ = np.array(CLASS_NAMES)
    model.heads_ = [FixedBinaryHead(1.2), FixedBinaryHead(.8), FixedBinaryHead(.6), FixedBinaryHead(-.2)]
    np.testing.assert_allclose(model.predict_proba(frame), np.tile([0., .2, .2, .6, 0.], (len(frame), 1)))


def test_nonfinite_head_probability_rejected():
    frame, _ = intake_rows()
    model = tiny()
    model.heads_ = [FixedBinaryHead(.9), FixedBinaryHead(np.nan), FixedBinaryHead(.4), FixedBinaryHead(.1)]
    with pytest.raises(ValueError, match="Invalid ordinal"):
        model.predict_proba(frame)


@pytest.mark.parametrize("extra", ["ktas_expert", "site", "source_row", "esi_acuity"])
def test_ordinal_fit_rejects_metadata_and_target_columns(extra):
    frame, labels = intake_rows()
    with pytest.raises(ValueError, match="FEATURE_NAMES"):
        tiny().fit(frame.assign(**{extra: labels}), labels)


def test_ordinal_schema_rejects_missing_unnamed_and_duplicate_columns():
    frame, labels = intake_rows()
    for wrong in [frame.drop(columns="spo2"), frame.to_numpy(), pd.concat([frame, frame[["spo2"]]], axis=1)]:
        with pytest.raises(ValueError, match="FEATURE_NAMES"):
            tiny().fit(wrong, labels)


@pytest.mark.parametrize("bad", ["0", "6", "1.5", "ESI", np.nan])
def test_ordinal_fit_rejects_non_native_or_missing_targets(bad):
    frame, labels = intake_rows()
    labels = labels.astype(object)
    labels[0] = bad
    with pytest.raises(ValueError, match="KTAS labels"):
        tiny().fit(frame, labels)


def test_ordinal_requires_every_native_class_and_support():
    frame, labels = intake_rows()
    with pytest.raises(ValueError, match="all five"):
        tiny().fit(frame.iloc[:48], labels[:48])
    keep = np.r_[0:1, 12:60]
    with pytest.raises(ValueError, match="at least two"):
        tiny().fit(frame.iloc[keep], labels[keep])


def test_ordinal_is_deterministic_and_round_trips_with_named_column_alignment(tmp_path):
    frame, labels = intake_rows()
    specification = tiny()
    first, second = clone(specification).fit(frame, labels), clone(specification).fit(frame, labels)
    expected = first.predict_proba(frame)
    np.testing.assert_allclose(expected, second.predict_proba(frame))
    np.testing.assert_allclose(expected, first.predict_proba(frame[list(reversed(FEATURE_NAMES))]))
    path = tmp_path / "ordinal.joblib"
    joblib.dump(first, path)
    restored = joblib.load(path)
    np.testing.assert_allclose(expected, restored.predict_proba(frame))
    assert expected.shape == (len(frame), 5)
    np.testing.assert_allclose(expected.sum(axis=1), 1.)


@pytest.mark.skipif(not HAS_WEIGHTS, reason="Weighted neural training requires sklearn >=1.7")
def test_binary_loss_weights_use_each_heads_training_counts_without_resampling():
    frame, labels = intake_rows()
    model = tiny(weight_power=.25).fit(frame, labels)
    assert model.heads_[0].full_class_weights_["0"] > model.heads_[0].full_class_weights_["1"]
    assert model.heads_[-1].full_class_weights_["1"] > model.heads_[-1].full_class_weights_["0"]
    for threshold, head in enumerate(model.heads_, 1):
        binary = np.where(labels.astype(int) > threshold, "1", "0")
        weights = [head.full_class_weights_[label] for label in binary]
        assert np.mean(weights) == pytest.approx(1.)
        assert max(weights) <= 4.
        assert head.balance_strength == 0.
