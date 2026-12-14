"""Protect native labels, intake-only features, grouping and temporal evaluation."""
import numpy as np
import pandas as pd
import pytest

from ml.data.ktas import load_dataset
from ml.data.prepare_danish_ed import FEATURES, LABELS, TARGET, TRAIN_LABELS, normalize_cohort
from ml.training import danish_models
from ml.training.danish_benchmark import (aligned_probabilities, grouped_folds, native_metrics,
                                          signatures, temporal_partitions)


def source_rows():
    return pd.DataFrame({"triage": ["red", "orange", "yellow", "green", "blue", None, "green"],
        "age": [35, 42, 71, 16, 57, 50, 14], "sat": [0, 97, 98, 101, 96, 98, 99],
        "rf": [0, 20, 18, None, 19, 21, 25], "puls": [0, 100, 80, 72, 91, 85, 92],
        "bts": [0, 120, 135, 112, 143, 134, 132], "mort30": [1]*7,
        "LOS": [500]*7, "crp": [99]*7, "sex": [1]*7, "gcs": [3]*7})


def test_import_native_labels_and_intake_allowlist(tmp_path):
    frame, profile = normalize_cohort(source_rows(), "later_2013")
    assert len(frame) == 5 and frame[TARGET].tolist() == LABELS
    assert not {"mort30", "LOS", "crp", "sex", "gcs", "ktas_expert"} & set(frame)
    assert frame[FEATURES[1:]].iloc[0].eq(0).all()
    assert np.isnan(frame.spo2.iloc[3]) and np.isnan(frame.respiratory_rate.iloc[3])
    assert profile["all_four_vitals_recorded_zero"] == 1
    assert profile["excluded_missing_label"] == 1
    assert profile["excluded_labelled_missing_or_out_of_scope_age"] == 1
    path = tmp_path / "native.csv"
    frame["ktas_expert"] = "1"  # even a mistakenly added KTAS column must not enable mixing
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="Danish"):
        load_dataset(path)


@pytest.mark.parametrize("corruption", ["unknown_colour", "wrong_cohort", "missing_field"])
def test_import_rejects_changed_schema(corruption):
    frame = source_rows()
    cohort = "later_2013"
    if corruption == "unknown_colour":
        frame.loc[0, "triage"] = "1"
    elif corruption == "wrong_cohort":
        cohort = "future_unknown"
    else:
        frame = frame.drop(columns="sat")
    with pytest.raises(ValueError):
        normalize_cohort(frame, cohort)


def native_rows():
    rng = np.random.default_rng(11)
    frame = pd.DataFrame({"age": np.arange(64)+16., "spo2": rng.uniform(90, 100, 64),
        "respiratory_rate": rng.uniform(12, 30, 64), "heart_rate": rng.uniform(60, 120, 64),
        "systolic": rng.uniform(90, 170, 64)})
    frame.loc[::7, "heart_rate"] = np.nan
    frame[TARGET] = TRAIN_LABELS * 16
    frame["cohort"] = "primary_2009_2010"
    frame["label_scale"] = "HAPT"
    frame["release_row_id"] = [f"p:{i}" for i in range(64)]
    return frame


def temporal_rows():
    earlier = native_rows()
    later = earlier.iloc[:5].copy()
    later["cohort"], later["label_scale"] = "later_2013", "DEPT"
    later["release_row_id"] = [f"l:{i}" for i in range(5)]
    later[TARGET] = LABELS
    return pd.concat([earlier, later], ignore_index=True)


def test_temporal_partition_purges_past_only_and_keeps_unseen_blue():
    data = temporal_rows()
    train, test, audit = temporal_partitions(data)
    assert len(train) == 59 and len(test) == 5 and "blue" in set(test[TARGET])
    assert audit["earlier_rows_purged"] == 5 and audit["exact_input_signature_overlap_after_purge"] == 0
    # Changing future colours must not change the train/purge decision.
    data.loc[data.cohort.eq("later_2013"), TARGET] = list(reversed(LABELS))
    changed_train, _, changed_audit = temporal_partitions(data)
    pd.testing.assert_frame_equal(train, changed_train)
    assert audit == changed_audit


def test_temporal_partition_rejects_duplicate_release_row_ids():
    data = temporal_rows()
    data.loc[len(data)-1, "release_row_id"] = data.release_row_id.iloc[0]
    with pytest.raises(ValueError, match="unique"):
        temporal_partitions(data)


def test_all_grouped_cv_folds_are_disjoint_and_cover_every_earlier_row():
    data = pd.concat([native_rows(), native_rows()], ignore_index=True)
    folds = grouped_folds(data, 42)
    groups = signatures(data)
    assert sorted(np.concatenate([va for _, va in folds]).tolist()) == list(range(len(data)))
    for tr, va in folds:
        assert not set(groups[tr]) & set(groups[va])


def test_metrics_use_colour_urgency_and_include_unseen_blue():
    actual = np.array(["red", "orange", "green", "blue"])
    predicted = np.array(["orange", "yellow", "red", "green"])
    scores = native_metrics(actual, predicted)
    assert scores["accuracy"] == 0
    assert scores["red_or_orange_recall"] == .5
    assert scores["less_urgent_prediction_rate"] == .5
    assert scores["per_class"]["blue"]["recall"] == 0


def test_probability_alignment_preserves_four_class_scores_with_zero_for_blue():
    class Classifier:
        classes_ = np.array(["green", "orange", "red", "yellow"])
    class Model:
        named_steps = {"clf": Classifier()}
        def predict_proba(self, X):
            return np.tile([.1, .2, .3, .4], (len(X), 1))
    probabilities = aligned_probabilities(Model(), native_rows())
    np.testing.assert_allclose(probabilities[0], [.3, .2, .4, .1, 0.])


def test_neural_preprocessing_and_stopping_exclude_validation_and_duplicate_groups(monkeypatch):
    frame = pd.concat([native_rows(), native_rows()], ignore_index=True)
    transformers = []
    factory = danish_models.build_numeric_preprocessor
    def record(*args, **kwargs):
        transformer = factory(*args, **kwargs)
        transformers.append(transformer)
        return transformer
    monkeypatch.setattr(danish_models, "build_numeric_preprocessor", record)
    model = danish_models.DanishNeuralClassifier(hidden_layer_sizes=(8,), max_epochs=3, patience=1,
        balance_strength=0., group_early_stopping=True, random_state=42).fit(frame[FEATURES], frame[TARGET])
    inner = frame.iloc[model.selection_train_indices_]
    np.testing.assert_allclose(transformers[0].named_steps["impute"].statistics_, inner[FEATURES].median())
    groups = signatures(frame)
    assert not set(groups[model.selection_train_indices_]) & set(groups[model.validation_indices_])
    assert model.training_details()["output_class_names"] == sorted(TRAIN_LABELS)
    assert model.training_details()["architecture"][-1] == 4
    assert model.predict_proba(frame[FEATURES]).shape == (len(frame), 4)


@pytest.mark.parametrize("family", ["logistic", "hist_gradient_boosting", "neural"])
def test_model_refuses_outcome_or_target_predictor_columns(family):
    spec = next(s for s in danish_models.SPECS if s["family"] == family)
    frame = native_rows()
    with pytest.raises(ValueError, match="exactly"):
        danish_models.build_model(spec).fit(frame[FEATURES + [TARGET]], frame[TARGET])


def test_native_network_rejects_numeric_ktas_labels():
    frame = native_rows()
    with pytest.raises(ValueError, match="native colours"):
        danish_models.DanishNeuralClassifier().fit(frame[FEATURES], ["1", "2", "3", "4"]*16)
