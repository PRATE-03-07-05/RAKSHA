"""Full-batch neural optimization and ensemble inference safeguards."""
import inspect

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone
from sklearn.neural_network import MLPClassifier

from ml.preprocessing.features import FEATURE_NAMES, NUMERIC_FEATURES
from ml.preprocessing.pipeline import ComplaintVectorizer
from ml.training import neural_network as incremental
from ml.training.optimized_neural import (LBFGSIntakeClassifier,
                                          NeuralProbabilityEnsemble,
                                          candidate_model)

HAS_WEIGHTS = "sample_weight" in inspect.signature(MLPClassifier.fit).parameters


def intake_rows():
    """Small realistic inputs with five native classes and recorded unknowns."""
    rng = np.random.default_rng(29)
    count = 60
    frame = pd.DataFrame({
        "age": rng.integers(16, 85, count).astype(float),
        "spo2": rng.integers(90, 100, count).astype(float),
        "respiratory_rate": rng.integers(12, 32, count).astype(float),
        "temperature": rng.uniform(36, 40, count),
        "heart_rate": rng.integers(50, 150, count).astype(float),
        "systolic": rng.integers(90, 170, count).astype(float),
        "diastolic": rng.integers(50, 100, count).astype(float),
        "pain_score": rng.integers(0, 11, count).astype(float),
        "mental_status": ["ALERT", "VOICE", "UNKNOWN"] * 20,
        "injury": ["YES", "NO", "UNKNOWN"] * 20,
        "chief_complaint": ["breathing difficulty", "abdominal pain", "injured hand"] * 20,
    })[FEATURE_NAMES]
    frame.loc[::7, "spo2"] = np.nan
    frame.loc[::9, "pain_score"] = np.nan
    return frame, np.repeat(["1", "2", "3", "4", "5"], 12)


def tiny_lbfgs(**kwargs):
    parameters = {"hidden_layer_sizes": (4, 3), "max_iter": 12,
                  "text_components": 3, "text_max_features": 32}
    return LBFGSIntakeClassifier(**(parameters | kwargs))


def test_lbfgs_uses_full_fit_and_predict_does_not_refit(monkeypatch):
    frame, labels = intake_rows()

    def forbid_partial_fit(*args, **kwargs):
        raise AssertionError("L-BFGS must not enter incremental Adam training")

    monkeypatch.setattr(MLPClassifier, "partial_fit", forbid_partial_fit)
    model = tiny_lbfgs().fit(frame, labels)
    imputer = model.preprocessor_.named_transformers_["num"].named_steps["impute"]
    np.testing.assert_allclose(imputer.statistics_, frame[NUMERIC_FEATURES].median().to_numpy())
    fitted_statistics = imputer.statistics_.copy()
    vocabulary = model.preprocessor_.named_transformers_["text"].named_steps["tfidf"].vectorizer_.vocabulary_.copy()
    new_inputs = frame.iloc[:2].copy()
    new_inputs["chief_complaint"] = "zzzzholdoutonly"
    new_inputs["spo2"] = 50.

    def forbid_fit(*args, **kwargs):
        raise AssertionError("Inference must reuse fitted transformations and network")

    monkeypatch.setattr(model.preprocessor_, "fit", forbid_fit)
    monkeypatch.setattr(model.preprocessor_, "fit_transform", forbid_fit)
    monkeypatch.setattr(model.network_, "fit", forbid_fit)
    probabilities = model.predict_proba(new_inputs)
    assert probabilities.shape == (2, 5)
    np.testing.assert_allclose(probabilities.sum(axis=1), 1.)
    np.testing.assert_array_equal(imputer.statistics_, fitted_statistics)
    assert model.preprocessor_.named_transformers_["text"].named_steps["tfidf"].vectorizer_.vocabulary_ == vocabulary
    assert not any("zzz" in term for term in vocabulary)
    assert model.network_.solver == "lbfgs"


@pytest.mark.parametrize("extra", ["ktas_expert", "site", "source_row", "esi_acuity"])
def test_optimizer_rejects_non_intake_columns(extra):
    frame, labels = intake_rows()
    with pytest.raises(ValueError):
        tiny_lbfgs().fit(frame.assign(**{extra: labels}), labels)


def test_optimizer_rejects_missing_or_unnamed_intake():
    frame, labels = intake_rows()
    with pytest.raises(ValueError):
        tiny_lbfgs().fit(frame.drop(columns="spo2"), labels)
    with pytest.raises(ValueError):
        tiny_lbfgs().fit(frame.to_numpy(), labels)


def test_lbfgs_serialization_reproducibility_and_column_alignment(tmp_path):
    frame, labels = intake_rows()
    candidate = tiny_lbfgs()
    first, second = clone(candidate).fit(frame, labels), clone(candidate).fit(frame, labels)
    expected = first.predict_proba(frame)
    np.testing.assert_allclose(expected, second.predict_proba(frame))
    np.testing.assert_allclose(expected, first.predict_proba(frame[list(reversed(FEATURE_NAMES))]))
    path = tmp_path / "optimized_neural.joblib"
    joblib.dump(first, path)
    restored = joblib.load(path)
    np.testing.assert_allclose(expected, restored.predict_proba(frame))
    np.testing.assert_array_equal(first.predict(frame), restored.predict(frame))
    assert set(first.predict(frame)) <= set(labels)
    assert first.training_details()["optimizer"] == "lbfgs"


def test_lbfgs_does_not_claim_convergence_when_iteration_budget_exhausted():
    frame, labels = intake_rows()
    model = tiny_lbfgs(max_iter=1).fit(frame, labels)
    details = model.training_details()
    assert model.network_.n_iter_ == 1
    assert model.converged_ is False
    assert model.convergence_warnings_
    assert details["converged"] is False
    assert details["convergence_warnings"]


@pytest.mark.skipif(not HAS_WEIGHTS, reason="MLP sample weights introduced in sklearn 1.7")
def test_lbfgs_weights_only_training_rows_and_normalizes_loss(monkeypatch):
    frame, labels = intake_rows()
    # Unequal observed class counts make accidental all-one weights observable.
    keep = np.r_[0:5, 12:20, 24:36, 36:48, 48:55]
    frame, labels = frame.iloc[keep], labels[keep]
    original_fit = MLPClassifier.fit
    supplied = []

    def track(self, X, y, sample_weight=None):
        supplied.append((np.asarray(y).copy(), np.asarray(sample_weight).copy()))
        return original_fit(self, X, y, sample_weight=sample_weight)

    monkeypatch.setattr(MLPClassifier, "fit", track)
    model = tiny_lbfgs(weight_power=.5).fit(frame, labels)
    assert len(supplied) == 1
    actual_labels, weights = supplied[0]
    np.testing.assert_array_equal(actual_labels, labels)
    assert weights.mean() == pytest.approx(1.)
    assert weights.max() <= model.weight_cap
    assert weights[0] > weights[-1] > weights[15]
    np.testing.assert_allclose(weights, [model.full_class_weights_[label] for label in labels])


class FixedProbabilityMember:
    def __init__(self, classes, probabilities):
        self.classes_ = np.array(classes)
        self.probabilities = np.array(probabilities)

    def predict_proba(self, frame):
        return np.tile(self.probabilities, (len(frame), 1))

    def fit(self, *args, **kwargs):
        raise AssertionError("Ensemble prediction must not train any member")


def test_ensemble_averages_probabilities_after_aligning_class_columns():
    frame, _ = intake_rows()
    model = NeuralProbabilityEnsemble()
    model.classes_ = np.array(["1", "2", "3", "4", "5"])
    model.models_ = [
        FixedProbabilityMember(["1", "2", "3", "4", "5"], [.6, .1, .1, .1, .1]),
        FixedProbabilityMember(["5", "4", "3", "2", "1"], [.1, .1, .1, .2, .5]),
    ]
    expected = np.tile([.55, .15, .1, .1, .1], (len(frame), 1))
    np.testing.assert_allclose(model.predict_proba(frame), expected)
    np.testing.assert_array_equal(model.predict(frame), np.full(len(frame), "1"))


def test_ensemble_retains_every_declared_seed_and_round_trips(tmp_path):
    frame, labels = intake_rows()
    model = NeuralProbabilityEnsemble(base_spec={"kind": "lbfgs", "layers": [4],
        "text_components": 3, "text_max_features": 24, "max_iter": 3}, seeds=(42, 73)).fit(frame, labels)
    assert model.seeds_ == (42, 73)
    assert len(model.models_) == 2
    assert [member.random_state for member in model.models_] == [42, 73]
    probabilities = model.predict_proba(frame)
    np.testing.assert_allclose(probabilities.sum(axis=1), 1.)
    path = tmp_path / "ensemble.joblib"
    joblib.dump(model, path)
    np.testing.assert_allclose(joblib.load(path).predict_proba(frame), probabilities)
    assert model.training_details()["ensemble_seeds"] == [42, 73]


@pytest.mark.parametrize("seeds", [(), (42, 42), (42, "73")])
def test_ensemble_rejects_empty_duplicate_and_noninteger_seeds(seeds):
    frame, labels = intake_rows()
    with pytest.raises(ValueError):
        NeuralProbabilityEnsemble(seeds=seeds).fit(frame, labels)


def test_ensemble_rejects_recursive_base_spec():
    frame, labels = intake_rows()
    with pytest.raises(ValueError, match="Recursive"):
        NeuralProbabilityEnsemble(base_spec={"kind": "ensemble"}).fit(frame, labels)


def test_grouped_early_stopping_separates_duplicate_intakes_and_text_fit(monkeypatch):
    frame, labels = intake_rows()
    frame = pd.concat([frame, frame], ignore_index=True)
    labels = np.tile(labels, 2)
    seen = []
    text_fit_rows = []
    original_factory = incremental.build_preprocessor
    original_text_fit = ComplaintVectorizer.fit

    def record(*args, **kwargs):
        transformer = original_factory(*args, **kwargs)
        seen.append(transformer)
        return transformer

    def record_text(self, X, y=None):
        text_fit_rows.append(X.index.to_numpy().copy())
        return original_text_fit(self, X, y)

    monkeypatch.setattr(incremental, "build_preprocessor", record)
    monkeypatch.setattr(ComplaintVectorizer, "fit", record_text)
    model = incremental.BalancedMLPClassifier(hidden_layer_sizes=(4, 3), max_epochs=2,
        patience=1, balance_strength=0., text_components=3, text_max_features=24,
        group_early_stopping=True).fit(frame, labels)
    signatures = pd.util.hash_pandas_object(frame.fillna("__MISSING__").astype(str), index=False).to_numpy()
    assert not set(signatures[model.selection_train_indices_]) & set(signatures[model.validation_indices_])
    assert model.inner_validation_group_overlap_ == 0
    inner = frame.iloc[model.selection_train_indices_]
    np.testing.assert_array_equal(text_fit_rows[0], inner.index.to_numpy())
    np.testing.assert_array_equal(text_fit_rows[1], frame.index.to_numpy())
    imputer = seen[0].named_transformers_["num"].named_steps["impute"]
    np.testing.assert_allclose(imputer.statistics_, inner[NUMERIC_FEATURES].median().to_numpy())
    vectorizer = seen[0].named_transformers_["text"].named_steps["tfidf"].vectorizer_
    assert len(vectorizer.vocabulary_) <= 24
    assert model.training_details()["group_early_stopping"] is True
    assert model.training_details()["text_max_features"] == 24


def test_candidate_factory_keeps_optimizer_and_seed_explicit():
    lbfgs = candidate_model({"kind": "lbfgs", "layers": [4, 3], "alpha": 2.}, seed=73)
    assert isinstance(lbfgs, LBFGSIntakeClassifier)
    assert lbfgs.random_state == 73
    assert lbfgs.hidden_layer_sizes == (4, 3)
    adam = candidate_model({"kind": "adam", "layers": [4, 3], "alpha": 1., "lr": .001,
                            "balance": 0., "max_epochs": 2}, seed=101)
    assert isinstance(adam, incremental.BalancedMLPClassifier)
    assert adam.random_state == 101
    assert candidate_model({"kind": "adam"}).balance_strength == .5
    weighted = candidate_model({"kind": "adam", "weight_power": .5})
    assert weighted.balance_strength == 0.
    assert weighted.weight_power == .5
    assert candidate_model({"kind": "adam", "urgent_weight": 1.5}).balance_strength == 0.
    incompatible = candidate_model({"kind": "adam", "weight_power": .5, "balance": .5})
    assert incompatible.balance_strength == .5
    frame, labels = intake_rows()
    with pytest.raises(ValueError, match="not both"):
        incompatible.fit(frame, labels)
