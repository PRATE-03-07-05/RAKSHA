"""Hybrid base-model schema, training-only features and inference checks."""
import joblib
import numpy as np
import pandas as pd
import pytest
from scipy.special import softmax
from sklearn.base import clone

from ml.preprocessing.features import FEATURE_NAMES, NUMERIC_FEATURES
from ml.preprocessing.pipeline import ComplaintVectorizer
from ml.training.hybrid_models import (NumericInteractionsTransformer,
                                       WordComplaintVectorizer,
                                       make_base_model)


def intake_rows():
    rng = np.random.default_rng(31)
    rows = 50
    frame = pd.DataFrame({
        "age": rng.integers(16, 85, rows).astype(float),
        "spo2": rng.integers(90, 100, rows).astype(float),
        "respiratory_rate": rng.integers(12, 32, rows).astype(float),
        "temperature": rng.uniform(36, 40, rows),
        "heart_rate": rng.integers(50, 150, rows).astype(float),
        "systolic": rng.integers(90, 170, rows).astype(float),
        "diastolic": rng.integers(50, 100, rows).astype(float),
        "pain_score": rng.integers(0, 11, rows).astype(float),
        "mental_status": ["ALERT", "VOICE", "UNKNOWN", "PAIN", "ALERT"] * 10,
        "injury": ["YES", "NO", "UNKNOWN", "NO", "NO"] * 10,
        "chief_complaint": ["breathing difficulty", "abdominal pain", "injured hand", "fever", "weakness"] * 10,
    })[FEATURE_NAMES]
    frame.loc[::7, "spo2"] = np.nan
    frame.loc[::9, "pain_score"] = np.nan
    return frame, np.repeat(["1", "2", "3", "4", "5"], 10)


def tiny_spec(kind):
    return {"kind": kind, "n_estimators": 8, "max_iter": 5 if kind == "hgb" else 300,
            "text_components": 3, "text_max_features": 32, "word_max_features": 24}


@pytest.mark.parametrize("kind", ["rich_lr", "svm", "extra_trees", "hgb"])
def test_classical_families_return_native_probabilities_and_reordered_columns(kind):
    frame, labels = intake_rows()
    model = make_base_model(tiny_spec(kind), seed=73).fit(frame, labels)
    probabilities = model.predict_proba(frame)
    assert list(model.classes_) == ["1", "2", "3", "4", "5"]
    assert probabilities.shape == (len(frame), 5)
    assert np.isfinite(probabilities).all() and (probabilities >= 0).all()
    np.testing.assert_allclose(probabilities.sum(axis=1), 1.)
    np.testing.assert_allclose(probabilities, model.predict_proba(frame[list(reversed(FEATURE_NAMES))]))
    assert set(model.predict(frame)) <= set(labels)


@pytest.mark.parametrize("extra", ["ktas_expert", "site", "source_row", "esi_acuity"])
def test_hybrid_base_rejects_labels_and_metadata_in_predictors(extra):
    frame, labels = intake_rows()
    with pytest.raises(ValueError):
        make_base_model(tiny_spec("rich_lr")).fit(frame.assign(**{extra: labels}), labels)


def test_hybrid_base_rejects_missing_duplicate_and_unnamed_inputs():
    frame, labels = intake_rows()
    bad_inputs = [frame.drop(columns="spo2"), frame.to_numpy(), pd.concat([frame, frame[["age"]]], axis=1)]
    for bad in bad_inputs:
        with pytest.raises(ValueError):
            make_base_model(tiny_spec("rich_lr")).fit(bad, labels)


def test_numeric_interactions_keep_unknowns_and_do_not_divide_by_zero():
    frame = pd.DataFrame({"heart_rate": [100., 100., np.nan, 100.],
                          "systolic": [100., 0., 100., np.nan],
                          "diastolic": [60., 60., np.nan, 60.]})
    transformer = NumericInteractionsTransformer()
    values = transformer.fit_transform(frame)
    names = list(transformer.get_feature_names_out())
    assert len(names) == 3 and values.shape == (4, 3)
    np.testing.assert_allclose(values[0], [1., 40., (100 + 2 * 60) / 3])
    assert np.isnan(values[1, 0]) and not np.isinf(values).any()
    assert np.isnan(values[2]).all() and np.isnan(values[3]).all()


def test_rich_text_and_numeric_transforms_see_training_rows_only(monkeypatch):
    frame, labels = intake_rows()
    training_indices = np.flatnonzero(np.arange(len(frame)) % 10 < 8)
    validation_indices = np.flatnonzero(np.arange(len(frame)) % 10 >= 8)
    training, validation = frame.iloc[training_indices], frame.iloc[validation_indices].copy()
    validation["chief_complaint"] = "zzzzheldouttokens"
    validation["systolic"] = 280.
    fitted_text_rows = []
    original_char_fit, original_word_fit = ComplaintVectorizer.fit, WordComplaintVectorizer.fit

    def record_char(self, X, y=None):
        fitted_text_rows.append(set(X.index))
        return original_char_fit(self, X, y)

    def record_word(self, X, y=None):
        fitted_text_rows.append(set(X.index))
        return original_word_fit(self, X, y)

    monkeypatch.setattr(ComplaintVectorizer, "fit", record_char)
    monkeypatch.setattr(WordComplaintVectorizer, "fit", record_word)
    model = make_base_model(tiny_spec("rich_lr")).fit(training, labels[training_indices])
    assert fitted_text_rows and all(rows == set(training.index) for rows in fitted_text_rows)
    pre = model.model_.named_steps["pre"]
    imputer = pre.named_transformers_["num"].named_steps["impute"]
    np.testing.assert_allclose(imputer.statistics_, training[NUMERIC_FEATURES].median().to_numpy())
    stats = imputer.statistics_.copy()

    def forbid_fit(*args, **kwargs):
        raise AssertionError("Held-out prediction must not refit any component")

    monkeypatch.setattr(model.model_, "fit", forbid_fit)
    monkeypatch.setattr(pre, "fit", forbid_fit)
    monkeypatch.setattr(pre, "fit_transform", forbid_fit)
    monkeypatch.setattr(model.model_.named_steps["clf"], "fit", forbid_fit)
    output = model.predict_proba(validation)
    np.testing.assert_allclose(output.sum(axis=1), 1.)
    np.testing.assert_array_equal(imputer.statistics_, stats)
    assert len(fitted_text_rows) == 2


def test_svm_uses_uncalibrated_decision_softmax_without_calibration_split():
    frame, labels = intake_rows()
    model = make_base_model(tiny_spec("svm")).fit(frame, labels)
    svm = model.model_.named_steps["clf"]
    assert svm.probability is False
    expected = softmax(model.model_.decision_function(frame), axis=1)
    np.testing.assert_allclose(model.predict_proba(frame), expected)
    assert "uncalibrated" in str(model.training_details()).lower()


def test_hybrid_base_serialization_and_seed_reproducibility(tmp_path):
    frame, labels = intake_rows()
    spec = tiny_spec("extra_trees")
    candidate = make_base_model(spec, seed=73)
    first, second = clone(candidate).fit(frame, labels), clone(candidate).fit(frame, labels)
    expected = first.predict_proba(frame)
    np.testing.assert_allclose(expected, second.predict_proba(frame))
    path = tmp_path / "hybrid_base.joblib"
    joblib.dump(first, path)
    restored = joblib.load(path)
    np.testing.assert_allclose(expected, restored.predict_proba(frame))
    assert restored.training_details()["random_state"] == 73


def test_missing_complaints_have_a_stable_fold_fitted_representation():
    frame, labels = intake_rows()
    frame["chief_complaint"] = ""
    model = make_base_model(tiny_spec("rich_lr")).fit(frame, labels)
    assert np.isfinite(model.predict_proba(frame)).all()


def test_internal_feature_policy_cannot_reintroduce_excluded_inputs():
    frame, labels = intake_rows()
    spec = tiny_spec("hgb") | {"feature_names": [name for name in FEATURE_NAMES
        if name not in {"spo2", "chief_complaint"}], "use_interactions": True}
    model = make_base_model(spec).fit(frame, labels)
    changed = frame.copy()
    changed["spo2"] = 1.
    changed["chief_complaint"] = "unseen severe sentinel complaint"
    pre = model.model_.named_steps["pre"]
    np.testing.assert_allclose(pre.transform(frame), pre.transform(changed))
    np.testing.assert_allclose(model.predict_proba(frame), model.predict_proba(changed))
    with pytest.raises(ValueError):
        model.predict_proba(changed.drop(columns="spo2"))
