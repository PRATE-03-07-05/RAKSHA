"""New learning approaches preserve input/target and fold boundaries."""
import joblib
import numpy as np
import pandas as pd
import pytest
from threadpoolctl import threadpool_limits

from ml.preprocessing.features import CLASS_NAMES, FEATURE_NAMES, NUMERIC_FEATURES, TARGET_NAME
from ml.training.alternative_models import (AdditiveIntakeClassifier, BinnedIntakeBayes,
    MixedIntakeNeighbours, SupportedSplineBasis, make_model)
from ml.training.alternative_experiments import AlternativeTrainer
from ml.training.experiments import row_groups


def rows():
    rng = np.random.default_rng(15)
    frame = pd.DataFrame({"age": np.arange(75)+20., "spo2": rng.uniform(85, 100, 75),
        "respiratory_rate": rng.uniform(12, 35, 75), "temperature": rng.uniform(36, 40, 75),
        "heart_rate": rng.uniform(50, 150, 75), "systolic": rng.uniform(90, 180, 75),
        "diastolic": rng.uniform(60, 100, 75), "pain_score": np.arange(75)%11,
        "mental_status": ["ALERT", "VOICE", "ALERT"]*25, "injury": ["NO", "YES", "NO"]*25,
        "chief_complaint": ["chest pain", "abdominal pain", "fever cough", "leg injury", "dizziness"]*15})
    frame.loc[::7, "spo2"] = np.nan
    return frame[FEATURE_NAMES], np.asarray(CLASS_NAMES*15)


def test_splines_ignore_unsupported_values_and_constant_missingness():
    data = np.array([[np.nan, 7., 1., 1.], [np.nan, 7., 2., np.nan], [np.nan, 7., 3., 3.]])
    model = SupportedSplineBasis().fit(data)
    assert model.variable_.tolist() == [False, False, True, True]
    assert model.variable_missing_.tolist() == [False, False, False, True]
    changed = data.copy()
    changed[:, 0], changed[:, 1] = 98., -999.
    np.testing.assert_allclose(model.transform(data), model.transform(changed))
    assert model.imputer_.statistics_[2] == 2.


def test_splines_bound_extrapolation_and_accept_all_constant_columns():
    model = SupportedSplineBasis().fit(np.arange(10.)[:, None])
    np.testing.assert_allclose(model.transform([[-999.], [999.]]), model.transform([[0.], [9.]]))
    constant = SupportedSplineBasis().fit(np.ones((5, 2)))
    assert constant.transform(np.zeros((3, 2))).shape == (3, 0)


@pytest.mark.parametrize("family", ["spline", "hierarchical", "neighbours", "bayes"])
def test_models_refuse_target_predictor_column(family):
    frame, y = rows()
    frame[TARGET_NAME] = y
    spec = {"family": family, "C": 1., "balanced_gate": False, "k": 7, "text_weight": .6}
    with pytest.raises(ValueError, match="exactly"):
        make_model(spec).fit(frame, y)


@pytest.mark.parametrize("family", ["spline", "hierarchical", "neighbours", "bayes"])
def test_all_families_produce_native_probabilities_and_roundtrip(family, tmp_path):
    frame, y = rows()
    before = frame.copy(deep=True)
    spec = {"family": family, "C": 1., "balanced_gate": True, "k": 7, "text_weight": .6}
    with threadpool_limits(limits=1):
        model = make_model(spec).fit(frame, y)
        probabilities = model.predict_proba(frame)
        path = tmp_path / "model.joblib"
        joblib.dump(model, path)
        reloaded = joblib.load(path).predict_proba(frame)
    assert probabilities.shape == (75, 5) and model.classes_.tolist() == CLASS_NAMES
    assert np.isfinite(probabilities).all() and (probabilities >= 0).all()
    np.testing.assert_allclose(probabilities.sum(axis=1), 1.)
    np.testing.assert_array_equal(probabilities, reloaded)
    pd.testing.assert_frame_equal(frame, before)


def test_hierarchy_class_mass_equals_training_only_gate_probability():
    frame, y = rows()
    with threadpool_limits(limits=1):
        model = AdditiveIntakeClassifier(hierarchical=True).fit(frame, y)
        probabilities = model.predict_proba(frame)
        gate = model.gate_.predict_proba(model.preprocessor_.transform(frame))[:, 1]
    np.testing.assert_allclose(probabilities[:, :2].sum(axis=1), gate)
    np.testing.assert_allclose(probabilities[:, 2:].sum(axis=1), 1-gate)


def test_bayes_unseen_text_does_not_double_count_class_prior():
    frame, y = rows()
    # Unequal classes make a double-counted prior observable.
    extra = frame.iloc[:8].copy()
    training = pd.concat([frame, extra], ignore_index=True)
    labels = np.concatenate([y, ["1"]*8])
    model = BinnedIntakeBayes(text_weight=1.5).fit(training, labels)
    held = frame.iloc[:4].copy()
    held["chief_complaint"] = "unseenxyzabc"
    np.testing.assert_allclose(model.predict_proba(held), model.structured_.predict_proba(model._bins(held)))


def test_bayes_edges_and_text_dictionary_do_not_change_during_prediction():
    frame, y = rows()
    model = BinnedIntakeBayes().fit(frame, y)
    before = {k: v.copy() for k, v in model.edges_.items()}
    vocabulary = model.vocabulary_.vocabulary_.copy()
    held = frame.iloc[:3].copy()
    held[NUMERIC_FEATURES] = 999999.
    held["chief_complaint"] = "unseenwordzzzz"
    model.predict_proba(held)
    assert model.vocabulary_.vocabulary_ == vocabulary and "unseenwordzzzz" not in vocabulary
    for name, edges in before.items():
        np.testing.assert_array_equal(edges, model.edges_[name])


def test_neighbours_ignore_fields_without_training_support_and_keep_scaling_fixed():
    frame, y = rows()
    frame["spo2"] = np.nan
    model = MixedIntakeNeighbours(n_neighbors=7).fit(frame, y)
    scales = model.scale_.copy()
    held = frame.iloc[:5].copy()
    original = model.predict_proba(held)
    held["spo2"] = [80., 90., 95., 99., 100.]
    np.testing.assert_array_equal(original, model.predict_proba(held))
    np.testing.assert_array_equal(scales, model.scale_)
    assert not model.support_[NUMERIC_FEATURES.index("spo2")]


def test_neighbours_repeated_queries_are_deterministic_and_do_not_add_cases():
    frame, y = rows()
    model = MixedIntakeNeighbours(n_neighbors=999).fit(frame, y)
    size = len(model.y_)
    first = model.predict_proba(frame.iloc[:3])
    second = model.predict_proba(frame.iloc[:3])
    np.testing.assert_array_equal(first, second)
    assert len(model.y_) == size


def test_alternative_selection_never_passes_held_groups_to_training():
    frame, y = rows()
    data = pd.concat([frame, frame], ignore_index=True)
    data[TARGET_NAME] = np.concatenate([y, y])
    trainer = AlternativeTrainer(jobs=1)
    trainer.specs = [{"id": "dummy"}]
    trainer.policies = [{"id": "dummy", "members": ["dummy"]}]
    seen = []
    def fake_fits(training, held, retain):
        train_groups, held_groups = set(row_groups(training)), set(row_groups(held))
        assert not train_groups & held_groups
        seen.extend(held.index.tolist())
        return [{"id": "dummy", "probabilities": np.ones((len(held), 5))/5, "warnings": []}]
    trainer.fits = fake_fits
    ranking, audit = trainer.compare(data, 42, "test")
    assert len(audit) == 3 and sorted(seen) == list(range(len(data)))
    assert ranking[0]["metrics"]["rows"] == len(data)
