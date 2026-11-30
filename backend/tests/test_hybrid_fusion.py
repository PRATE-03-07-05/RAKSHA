"""Cross-fitting isolation, blend constraints and frozen hybrid inference."""
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
import pytest

from ml.preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from ml.training import hybrid_fusion as fusion
from .test_hybrid_models import intake_rows


def labelled_rows(duplicates=False):
    frame, labels = intake_rows()
    frame[TARGET_NAME] = labels
    if duplicates:
        frame = pd.concat([frame, frame.iloc[::5]], ignore_index=True)
    frame["source_row"] = np.arange(len(frame))
    return frame


def signatures(frame):
    return set(pd.util.hash_pandas_object(frame[FEATURE_NAMES].fillna("__MISSING__").astype(str), index=False))


class TrackingExpert:
    """Fast expert records every fitting/prediction boundary without learning."""
    def __init__(self, name, calls=None):
        self.name = name
        self.calls = [] if calls is None else calls
        self.classes_ = np.array(["5", "3", "1", "4", "2"])

    def fit(self, X, y):
        self.fit_signatures_ = signatures(X)
        self.calls.append({"event": "fit", "name": self.name, "rows": set(X.index), "labels": np.asarray(y).copy()})
        return self

    def predict_proba(self, X):
        # Every invocation in OOF/held-out evaluation must exclude fitted groups.
        assert not self.fit_signatures_ & signatures(X)
        self.calls.append({"event": "predict", "name": self.name, "rows": set(X.index)})
        preferred = (X["age"].to_numpy().astype(int) % 5) + 1
        values = np.full((len(X), 5), .05)
        for column, cls in enumerate(self.classes_):
            values[preferred == int(cls), column] = .8
        return values

    def training_details(self):
        return {"kind": self.name}


def install_experts(monkeypatch, calls):
    monkeypatch.setattr(fusion, "make_base_model", lambda spec, seed=42: TrackingExpert(spec["id"], calls))
    monkeypatch.setattr(fusion, "OrdinalNeuralClassifier", lambda **kwargs: TrackingExpert("ordinal_neural", calls))


def tensor_rows(rows=25, experts=6):
    rng = np.random.default_rng(31)
    return rng.dirichlet(np.ones(5), size=(rows, experts))


def test_blend_is_training_fitted_nonnegative_normalized_and_repeatable():
    y = np.array(CLASS_NAMES * 5)
    correct = np.full((len(y), 5), .05)
    correct[np.arange(len(y)), y.astype(int) - 1] = .8
    wrong = np.roll(correct, 1, axis=1)
    tensor = np.stack([correct, np.full_like(correct, .2), wrong], axis=1)
    weights, diagnostics = fusion.fit_blend_weights(tensor, y)
    repeated, _ = fusion.fit_blend_weights(tensor, y)
    assert (weights >= 0).all() and weights.sum() == pytest.approx(1.)
    assert weights[0] > weights[1] and weights[0] > weights[2]
    np.testing.assert_allclose(weights, repeated)
    assert diagnostics["optimizer_success"] and not diagnostics["used_uniform_fallback"]


@pytest.mark.parametrize("success,values", [(False, [np.nan, np.nan]), (True, [1.1, -.1])])
def test_failed_or_invalid_blend_optimization_has_explicit_uniform_fallback(monkeypatch, success, values):
    monkeypatch.setattr(fusion, "minimize", lambda *args, **kwargs:
        SimpleNamespace(success=success, x=np.asarray(values), message="test optimizer result"))
    weights, diagnostics = fusion.fit_blend_weights(tensor_rows(experts=2), CLASS_NAMES * 5)
    np.testing.assert_allclose(weights, [.5, .5])
    assert diagnostics["used_uniform_fallback"] is True
    assert diagnostics["message"] == "test optimizer result"


@pytest.mark.parametrize("bad", [np.zeros((0, 2, 5)), np.zeros((5, 0, 5)), np.zeros((5, 2, 5)), np.ones((5, 5)),
    np.full((5, 2, 5), np.nan), np.array([[[1., 0., 0., 1., -1.]]])])
def test_invalid_expert_probability_tensors_rejected(bad):
    with pytest.raises(ValueError):
        fusion.validate_tensor(bad)


def test_blend_rejects_different_label_and_score_row_counts():
    with pytest.raises(ValueError, match="row counts"):
        fusion.fit_blend_weights(tensor_rows(), CLASS_NAMES * 4)


def test_alignment_uses_class_labels_and_rejects_foreign_target():
    model = SimpleNamespace(classes_=np.array(["5", "3", "1", "4", "2"]),
        predict_proba=lambda X: np.array([[.1, .2, .3, .15, .25]]))
    np.testing.assert_allclose(fusion.aligned_probabilities(model, None), [[.3, .25, .2, .15, .1]])
    model.classes_ = np.array(["LOW", "MEDIUM", "HIGH", "CRITICAL"])
    with pytest.raises(ValueError, match="original five KTAS"):
        fusion.aligned_probabilities(model, None)


def test_crossfit_withholds_duplicate_groups_and_covers_every_row_once(monkeypatch):
    calls = []
    install_experts(monkeypatch, calls)
    data = labelled_rows(duplicates=True)
    trainer = fusion.HybridTrainer(seed=42, folds=3)
    oof, audit = trainer.crossfit(data, 42)
    assert oof.shape == (len(data), 6, 5)
    np.testing.assert_allclose(oof.sum(axis=2), 1.)
    assert all(row["group_overlap"] == 0 for row in audit)
    held_calls = [row for row in calls if row["event"] == "predict" and row["name"] == "rich_lr"]
    held_rows = [index for call in held_calls for index in call["rows"]]
    assert sorted(held_rows) == list(data.index)
    assert len(held_calls) == 3


def test_prediction_cache_uses_training_labels_but_never_validation_labels(monkeypatch):
    calls = []
    install_experts(monkeypatch, calls)
    training = labelled_rows()
    validation = training.iloc[:10].copy()
    validation.index += 1000
    validation["age"] += 1000
    trainer = fusion.HybridTrainer()
    first, _, _ = trainer.base_predictions(training, validation)
    fit_count = sum(row["event"] == "fit" for row in calls)
    changed_validation = validation.copy()
    changed_validation[TARGET_NAME] = "5"
    cached, _, _ = trainer.base_predictions(training, changed_validation)
    assert sum(row["event"] == "fit" for row in calls) == fit_count
    np.testing.assert_allclose(first, cached)
    changed_training = training.copy()
    changed_training[TARGET_NAME] = np.roll(changed_training[TARGET_NAME].to_numpy(), 10)
    trainer.base_predictions(changed_training, validation)
    assert sum(row["event"] == "fit" for row in calls) == fit_count + len(fusion.BASE_SPECS)
    changed_values = validation.copy()
    changed_values["age"] += 1000
    trainer.base_predictions(training, changed_values)
    assert sum(row["event"] == "fit" for row in calls) == fit_count + 2 * len(fusion.BASE_SPECS)


def test_evaluation_labels_never_enter_blend_stacking_or_expert_fit(monkeypatch):
    calls, meta_labels = [], []
    install_experts(monkeypatch, calls)
    original_fit = fusion.FusionState.fit

    def record(self, oof, y):
        meta_labels.append(np.asarray(y).copy())
        return original_fit(self, oof, y)

    monkeypatch.setattr(fusion.FusionState, "fit", record)
    training = labelled_rows()
    validation = training.copy()
    validation.index += 1000
    validation["age"] += 1000
    trainer = fusion.HybridTrainer()
    first, _, _, _ = trainer.evaluate_policies(training, validation, 42)
    changed = validation.copy()
    changed[TARGET_NAME] = np.roll(changed[TARGET_NAME].to_numpy(), 10)
    second, _, _, _ = trainer.evaluate_policies(training, changed, 42)
    assert len(meta_labels) == 2
    for labels in meta_labels:
        np.testing.assert_array_equal(labels, training[TARGET_NAME].to_numpy())
    for row in calls:
        if row["event"] == "fit":
            assert row["rows"] <= set(training.index)
            assert not row["rows"] & set(validation.index)
    for left, right in zip(first, second):
        np.testing.assert_allclose(left["probabilities"], right["probabilities"])


def test_selection_refits_fusion_inside_each_training_partition(monkeypatch):
    calls, contexts, current = [], [], {}
    install_experts(monkeypatch, calls)
    trainer = fusion.HybridTrainer()
    original_evaluate, original_fit = trainer.evaluate_policies, fusion.FusionState.fit

    def evaluate(training, validation, seed, retain_models=False):
        current["train"] = set(training.index)
        current["held"] = set(validation.index)
        current["labels"] = training[TARGET_NAME].to_numpy()
        start = len(calls)
        result = original_evaluate(training, validation, seed, retain_models)
        for row in calls[start:]:
            if row["event"] == "fit":
                assert row["rows"] <= current["train"]
                assert not row["rows"] & current["held"]
        return result

    def fit(self, oof, y):
        assert len(oof) == len(current["train"])
        np.testing.assert_array_equal(y, current["labels"])
        contexts.append((current["train"].copy(), current["held"].copy()))
        return original_fit(self, oof, y)

    monkeypatch.setattr(trainer, "evaluate_policies", evaluate)
    monkeypatch.setattr(fusion.FusionState, "fit", fit)
    data = labelled_rows()
    ranking, audit = trainer.compare(data, 42, "test")
    assert len(contexts) == 3 and len(ranking) == len(fusion.POLICIES)
    assert len(audit) == 3 and all(row["group_overlap"] == 0 for row in audit)
    assert sorted(index for _, held in contexts for index in held) == list(data.index)


def test_fitted_hybrid_roundtrip_reuses_frozen_experts_and_meta_model(tmp_path, monkeypatch):
    training = labelled_rows()
    validation = training.iloc[:10].copy()
    validation.index += 1000
    validation["age"] += 1000
    models = [TrackingExpert(spec["id"]).fit(training[FEATURE_NAMES], training[TARGET_NAME])
              for spec in fusion.BASE_SPECS]
    state = fusion.FusionState().fit(tensor_rows(rows=len(training)), training[TARGET_NAME].to_numpy())
    policy = next(spec for spec in fusion.POLICIES if spec["id"] == "oof_stacking_c03")
    predictor = fusion.FittedHybridPredictor(models, state, policy)
    expected = predictor.predict_proba(validation[FEATURE_NAMES])
    path = tmp_path / "hybrid_predictor.joblib"
    joblib.dump(predictor, path)
    restored = joblib.load(path)

    def forbid_fit(*args, **kwargs):
        raise AssertionError("Inference must use frozen experts and fusion state")

    for model in restored.models:
        monkeypatch.setattr(model, "fit", forbid_fit)
    monkeypatch.setattr(restored.state, "fit", forbid_fit)
    for stacker in restored.state.stackers_.values():
        monkeypatch.setattr(stacker, "fit", forbid_fit)
    actual = restored.predict_proba(validation[FEATURE_NAMES])
    np.testing.assert_allclose(actual, expected)
    np.testing.assert_allclose(actual.sum(axis=1), 1.)
    assert set(restored.predict(validation[FEATURE_NAMES])) <= set(CLASS_NAMES)
