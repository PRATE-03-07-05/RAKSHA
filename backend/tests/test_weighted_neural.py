"""Loss-weight alignment/isolation, initializer semantics and clinical signals."""
import inspect

import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone
from sklearn.neural_network import MLPClassifier

from ml.preprocessing.clinical_signals import ClinicalSignalsTransformer
from ml.training.neural_network import BalancedMLPClassifier
from ml.training.weighting import HeInitializedMLPClassifier, class_loss_weights

HAS_WEIGHTS = "sample_weight" in inspect.signature(MLPClassifier.partial_fit).parameters


def observations():
    y = np.repeat(["1", "2", "3", "4", "5"], [8, 14, 42, 34, 10])
    return np.random.default_rng(17).normal(size=(len(y), 6)), y


def test_loss_weights_normalized_capped_and_native_urgent_preference():
    y = np.repeat(["1", "2", "3", "4", "5"], [1, 20, 800, 150, 29])
    weights, mapping = class_loss_weights(y, .5, 4., 1.5)
    assert weights.mean() == pytest.approx(1.)
    assert weights.max() <= 4.
    assert mapping["1"] == pytest.approx(4.)
    assert mapping["2"] > mapping["5"] > mapping["3"]
    np.testing.assert_array_equal(weights, [mapping[label] for label in y])
    unit, _ = class_loss_weights(y, 1., 1., 2.)
    np.testing.assert_allclose(unit, 1.)


@pytest.mark.parametrize("kwargs", [{"power": -1}, {"power": np.nan}, {"cap": .9},
                                      {"cap": np.inf}, {"urgent_multiplier": .5}])
def test_invalid_weights_rejected(kwargs):
    with pytest.raises(ValueError):
        class_loss_weights(["1", "2"], **kwargs)


@pytest.mark.skipif(not HAS_WEIGHTS, reason="weighted partial_fit introduced in sklearn 1.7")
def test_training_weights_match_shuffled_rows_and_inner_counts(monkeypatch):
    X, y = observations()
    calls = []
    original = MLPClassifier.partial_fit

    def track(self, X, y, classes=None, sample_weight=None):
        calls.append((y.copy(), sample_weight.copy()))
        return original(self, X, y, classes=classes, sample_weight=sample_weight)

    monkeypatch.setattr(MLPClassifier, "partial_fit", track)
    model = BalancedMLPClassifier(hidden_layer_sizes=(8, 4), balance_strength=0., weight_power=.5,
                                  urgent_weight=1.5, max_epochs=3, patience=2).fit(X, y)
    _, inner_map = class_loss_weights(y[model.selection_train_indices_], .5, 4., 1.5)
    _, full_map = class_loss_weights(y, .5, 4., 1.5)
    assert model.inner_class_weights_ == inner_map
    assert model.full_class_weights_ == full_map
    assert inner_map != full_map
    for labels, weights in calls:
        mapping = inner_map if len(labels) == len(model.selection_train_indices_) else full_map
        np.testing.assert_allclose(weights, [mapping[label] for label in labels])
        assert weights.mean() == pytest.approx(1.)


def test_no_double_balancing_and_clear_old_sklearn_error(monkeypatch):
    X, y = observations()
    with pytest.raises(ValueError, match="not both"):
        BalancedMLPClassifier(weight_power=.5).fit(X, y)
    monkeypatch.setattr(MLPClassifier, "partial_fit", lambda self, X, y, classes=None: None)
    with pytest.raises(ValueError, match=">=1.7"):
        BalancedMLPClassifier(weight_power=.5, balance_strength=0.).fit(X, y)


def test_he_hidden_variance_zero_bias_and_glorot_softmax_head():
    network = HeInitializedMLPClassifier(activation="relu")
    network.n_layers_ = 4
    network.coefs_ = []
    network._random_state = np.random.RandomState(42)
    hidden, bias = network._init_coef(1000, 128, np.float64)
    assert hidden.var() == pytest.approx(2 / 1000, rel=.03)
    np.testing.assert_array_equal(bias, 0.)
    network.coefs_ = [hidden, hidden]
    head, head_bias = network._init_coef(128, 5, np.float64)
    assert np.max(np.abs(head)) <= np.sqrt(6 / (128 + 5))
    assert np.any(head_bias != 0)


@pytest.mark.skipif(not HAS_WEIGHTS, reason="weighted partial_fit introduced in sklearn 1.7")
def test_weighted_he_fit_repeatable_and_probabilities_valid():
    X, y = observations()
    spec = BalancedMLPClassifier(hidden_layer_sizes=(16, 8), initialization="he_normal",
        balance_strength=0., weight_power=.5, max_epochs=4, patience=2)
    first, second = clone(spec).fit(X, y), clone(spec).fit(X, y)
    np.testing.assert_allclose(first.predict_proba(X), second.predict_proba(X))
    np.testing.assert_allclose(first.predict_proba(X).sum(axis=1), 1.)
    with pytest.raises(ValueError, match="requires ReLU"):
        clone(spec).set_params(activation="tanh").fit(X, y)


def test_clinical_signals_preserve_unknowns_and_threshold_boundaries():
    frame = pd.DataFrame({"age": [20, 20, 20, 11, 12], "heart_rate": [49, 50, 60, 49, 151],
        "respiratory_rate": [9, 10, 30, 9, 31], "temperature": [35.9, 36, 39, 35, 39.1],
        "spo2": [91, 92, np.nan, 90, 98], "mental_status": ["VOICE", "ALERT", "UNKNOWN", "PAIN", "UNRESPONSIVE"]})
    signals = ClinicalSignalsTransformer().fit_transform(frame)
    np.testing.assert_array_equal(signals[0], [1, 1, 1, 1, 1, 1])
    np.testing.assert_array_equal(signals[1], [0, 1, 0, 0, 0, 0])
    np.testing.assert_array_equal(signals[2, :4], [0, 0, 0, 0])
    assert np.isnan(signals[2, 4:]).all()
    assert np.isnan(signals[3]).all()
    np.testing.assert_array_equal(signals[4], [1, 1, 1, 1, 0, 1])
    assert np.isnan(ClinicalSignalsTransformer().transform(pd.DataFrame({"age": [20]}))).all()
