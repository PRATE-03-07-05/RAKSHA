"""Neural training isolation, balanced sampling, early stopping and reproducibility."""
import numpy as np
import pytest
from sklearn.base import clone

from ml.training import neural_network as nn


def observations():
    rng = np.random.default_rng(19)
    y = np.repeat(["1", "2", "3", "4", "5"], [8, 12, 30, 25, 10])
    X = rng.normal(size=(len(y), 5)) + y.astype(float)[:, None]
    X[::7, 1] = np.nan
    return X, y


def test_balancing_duplicates_only_available_training_rows():
    y = np.array(["1", "2", "2", "3", "3", "3"])
    rows = nn.balanced_indices(y, np.random.default_rng(42))
    assert set(rows) <= set(range(len(y)))
    assert np.unique(y[rows], return_counts=True)[1].tolist() == [3, 3, 3]


def test_validation_isolated_before_imputation_and_refit_uses_all_training(monkeypatch):
    X, y = observations()
    preprocessors = []
    factory = nn.build_numeric_preprocessor

    def track_preprocessor():
        pre = factory()
        preprocessors.append(pre)
        return pre

    monkeypatch.setattr(nn, "build_numeric_preprocessor", track_preprocessor)
    model = nn.BalancedMLPClassifier(max_epochs=6, patience=2).fit(X, y)
    assert not set(model.selection_train_indices_) & set(model.validation_indices_)
    assert len(model.selection_train_indices_) + len(model.validation_indices_) == len(y)
    np.testing.assert_allclose(preprocessors[0].named_steps["impute"].statistics_,
                               np.nanmedian(X[model.selection_train_indices_], axis=0))
    np.testing.assert_allclose(model.preprocessor_.named_steps["impute"].statistics_,
                               np.nanmedian(X, axis=0))
    details = model.training_details()
    assert details["architecture"] == [5, 16, 8, 5]
    assert details["parameter_count"] == 277
    assert details["output_activation"] == "softmax"
    assert details["refit_training_rows"] == len(y)
    assert len(details["full_training_refit_loss"]) == details["selected_epoch"]
    assert np.isfinite(details["validation_log_loss"]).all()


def test_early_stopping_selects_epoch_count_before_full_training_refit():
    X, y = observations()
    # A deliberately unattainable minimum improvement makes patience observable.
    model = nn.BalancedMLPClassifier(max_epochs=20, patience=2, tol=100).fit(X, y)
    assert model.epochs_searched_ == 3
    assert model.best_epoch_ == 1
    assert len(model.loss_curve_) == 1
    assert model.training_details()["stopped_early"] is True


def test_neural_training_is_repeatable_and_produces_five_probabilities():
    X, y = observations()
    candidate = nn.BalancedMLPClassifier(max_epochs=5, patience=2)
    first, second = clone(candidate).fit(X, y), clone(candidate).fit(X, y)
    probabilities = first.predict_proba(X)
    np.testing.assert_allclose(probabilities, second.predict_proba(X))
    assert probabilities.shape == (len(y), 5)
    np.testing.assert_allclose(probabilities.sum(axis=1), 1)
    assert set(first.predict(X)) <= {"1", "2", "3", "4", "5"}


def test_neural_network_rejects_inadequate_class_support():
    with pytest.raises(ValueError, match="two examples per class"):
        nn.BalancedMLPClassifier().fit(np.ones((4, 5)), np.array(["1", "2", "2", "2"]))
