"""Optional boosted research models: intake schema, fold transforms and fusion."""
import joblib
import numpy as np
import pandas as pd
import pytest
import warnings

from ml.preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from ml.training.boosted_intake import (SPECS, BoostedIntakeClassifier, FittedBoostedFusion,
                                        aligned_probabilities, fuse, native_cat_frame)


def rows():
    rng = np.random.default_rng(12)
    data = pd.DataFrame({"age": np.arange(50)+20, "spo2": rng.uniform(85, 100, 50),
        "respiratory_rate": rng.uniform(12, 35, 50), "temperature": rng.uniform(36, 40, 50),
        "heart_rate": rng.uniform(50, 150, 50), "systolic": rng.uniform(90, 180, 50),
        "diastolic": rng.uniform(60, 100, 50), "pain_score": np.arange(50)%11,
        "mental_status": ["ALERT"]*50, "injury": ["NO", "YES"]*25,
        "chief_complaint": ["chest pain", "abdominal pain", "fever cough", "leg injury", "dizziness"]*10})
    data.loc[::7, "spo2"] = np.nan
    return data[FEATURE_NAMES], np.asarray(CLASS_NAMES*10)


def optional_packages():
    pytest.importorskip("catboost")
    pytest.importorskip("xgboost")


@pytest.mark.parametrize("column", [TARGET_NAME, "site", "source_row"])
def test_boosters_reject_labels_and_metadata_in_features(column):
    data, labels = rows()
    data[column] = 1
    with pytest.raises(ValueError, match="exactly"):
        BoostedIntakeClassifier(SPECS[1]).fit(data, labels)


def test_native_transform_preserves_unknowns_zero_and_negation():
    data, _ = rows()
    data.loc[0, ["spo2", "chief_complaint", "mental_status"]] = [0, "Denies chest PAIN!", None]
    data.loc[1, "chief_complaint"] = ""
    native = native_cat_frame(data)
    assert native.loc[0, "spo2"] == 0
    assert native.loc[0, "chief_complaint"] == "denies chest pain"
    assert native.loc[0, "mental_status"] == "UNKNOWN"
    assert native.loc[1, "chief_complaint"] == "missingcomplaint"
    assert pd.isna(native.loc[7, "spo2"])
    assert not {TARGET_NAME, "site", "source_row"} & set(native)


@pytest.mark.parametrize("spec_id", ["cat_ordered_text_d4", "cat_ordered_projection_d4", "xgb_shallow_d2"])
def test_optional_boosters_roundtrip_all_native_classes_without_changing_inputs(spec_id, tmp_path):
    optional_packages()
    data, labels = rows()
    original = data.copy(deep=True)
    spec = {**next(s for s in SPECS if s["id"] == spec_id), "iterations": 3}
    model = BoostedIntakeClassifier(spec).fit(data, labels)
    probs = aligned_probabilities(model, data)
    assert probs.shape == (50, 5) and np.isfinite(probs).all()
    np.testing.assert_allclose(probs.sum(axis=1), 1., atol=1e-6)
    assert model.classes_.tolist() == CLASS_NAMES
    pd.testing.assert_frame_equal(data, original)
    path = tmp_path / "research.joblib"
    joblib.dump(model, path)
    np.testing.assert_array_equal(probs, aligned_probabilities(joblib.load(path), data))


def test_projection_vocabulary_is_fitted_on_training_only():
    optional_packages()
    data, labels = rows()
    model = BoostedIntakeClassifier({**SPECS[4], "iterations": 2}).fit(data, labels)
    vocabulary = model.preprocessor_.named_transformers_["text"].named_steps["tfidf"].vectorizer_.vocabulary_.copy()
    held = data.iloc[:2].copy()
    held["chief_complaint"] = "uniquelyheldoutzzzz"
    held["heart_rate"] = 9999
    model.predict_proba(held)
    assert vocabulary == model.preprocessor_.named_transformers_["text"].named_steps["tfidf"].vectorizer_.vocabulary_
    assert not any("zzzz" in term for term in vocabulary)
    medians = model.preprocessor_.named_transformers_["num"].named_steps["impute"].statistics_
    assert medians[4] == pytest.approx(data.heart_rate.median())


def test_probability_alignment_and_fusion_use_class_names():
    data, _ = rows()
    class ReversedModel:
        classes_ = np.array(list(reversed(CLASS_NAMES)))
        def predict_proba(self, X):
            return np.tile([.1, .1, .1, .2, .5], (len(X), 1))
    p = aligned_probabilities(ReversedModel(), data)
    np.testing.assert_allclose(p[0], [.5, .2, .1, .1, .1])
    predictor = FittedBoostedFusion({"first": ReversedModel(), "second": ReversedModel()},
                                   {"id": "fixed", "members": ["first", "second"]})
    np.testing.assert_allclose(predictor.predict_proba(data), p)
    assert predictor.predict(data).tolist() == ["1"]*50


@pytest.mark.parametrize("members", [[], ["first", "first"]])
def test_invalid_fusion_members_are_rejected(members):
    with pytest.raises(ValueError, match="distinct"):
        fuse({"members": members}, {"first": np.ones((2, 5))/5})


def test_boosting_rejects_incomplete_target_classes():
    data, _ = rows()
    with pytest.raises(ValueError, match="five native"):
        BoostedIntakeClassifier(SPECS[1]).fit(data, ["1"]*len(data))


def test_float32_roundoff_is_normalized_for_probability_diagnostics():
    from ml.training.boosting_experiments import metrics
    probabilities = np.array([[.6, .1, .1, .1, .1]], dtype=np.float32).astype(float)
    original = probabilities.copy()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = metrics(np.array(["1"]), probabilities)
    assert not any("sum to one" in str(w.message) for w in caught)
    assert result["correct"] == 1 and result["accuracy_exact"] == 1.
    np.testing.assert_array_equal(original, probabilities)
