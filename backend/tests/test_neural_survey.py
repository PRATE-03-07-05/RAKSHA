"""Activation/optimizer execution, frozen math and Yale input-only conversion."""
from pathlib import Path
import sys

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone

from ml.data.ktas import load_dataset
from ml.data.prepare_yale_ed import ALLOWLIST, ENCODER_FEATURES, prepare, read_rdata_columns
from ml.preprocessing.transfer import FrozenTriageEncoder
from ml.training.external_transfer import freeze_hidden
from ml.training.neural_network import BalancedMLPClassifier
from ml.training.neural_survey import NEURAL_SPECS, group_limited_training


@pytest.mark.parametrize("activation", ["relu", "tanh", "logistic"])
@pytest.mark.parametrize("solver", ["adam", "sgd"])
def test_each_activation_optimizer_is_used_and_produces_probabilities(activation, solver):
    rng = np.random.default_rng(17)
    y = np.repeat(["1", "2", "3", "4", "5"], 10)
    X = rng.normal(size=(50, 7)) + y.astype(float)[:, None]
    X[::8, 1] = np.nan
    candidate = BalancedMLPClassifier(activation=activation, solver=solver,
        learning_rate_init=.01 if solver == "sgd" else .001, max_epochs=4, patience=2)
    model = clone(candidate).fit(X, y)
    assert model.network_.activation == activation and model.network_.solver == solver
    details = model.training_details()
    assert details["hidden_activation"] == activation and details["optimizer"] == solver
    assert details["output_activation"] == "softmax"
    assert details["momentum"] == (.9 if solver == "sgd" else None)
    assert len(model.loss_curve_) == details["selected_epoch"]
    assert not set(model.selection_train_indices_) & set(model.validation_indices_)
    proba = model.predict_proba(X)
    assert proba.shape == (50, 5) and np.isfinite(proba).all()
    np.testing.assert_allclose(proba.sum(axis=1), 1)


@pytest.mark.parametrize("activation", ["relu", "tanh", "logistic", "identity"])
def test_frozen_encoder_matches_source_hidden_activation(activation):
    from types import SimpleNamespace
    rng = np.random.default_rng(2)
    weights = [rng.normal(size=(7, 4)), rng.normal(size=(4, 2)), rng.normal(size=(2, 5))]
    biases = [rng.normal(size=4), rng.normal(size=2), rng.normal(size=5)]
    pre = SimpleNamespace(named_steps={"impute": SimpleNamespace(statistics_=np.zeros(7)),
        "scale": SimpleNamespace(mean_=np.zeros(7), scale_=np.ones(7))})
    model = SimpleNamespace(coefs_=weights, intercepts_=biases, activation=activation)
    encoder = freeze_hidden(pre, model, ENCODER_FEATURES)
    X = rng.normal(size=(12, 7))
    expected = X.copy()
    from scipy.special import expit
    transform = {"relu": lambda a: np.maximum(a, 0), "tanh": np.tanh,
                 "logistic": expit, "identity": lambda a: a}[activation]
    for w, b in zip(weights[:-1], biases[:-1]):
        expected = transform(expected @ w + b)
    np.testing.assert_allclose(clone(encoder).fit(X).transform(X), expected)
    assert encoder.activation == activation and encoder.weights[-1].shape == (4, 2)


def test_older_saved_models_restore_defaults_for_inference_and_cloning(tmp_path):
    rng = np.random.default_rng(2)
    X = rng.normal(size=(50, 7))
    y = np.repeat(["1", "2", "3", "4", "5"], 10)
    model = BalancedMLPClassifier(max_epochs=2, patience=1).fit(X, y)
    expected = model.predict_proba(X)
    for name in ["activation", "solver", "momentum", "nesterovs_momentum"]:
        delattr(model, name)
    path = tmp_path / "legacy.joblib"
    joblib.dump(model, path)
    loaded = joblib.load(path)
    np.testing.assert_allclose(loaded.predict_proba(X), expected)
    assert clone(loaded).activation == "relu" and loaded.solver == "adam"
    frozen = FrozenTriageEncoder(np.zeros(7), np.zeros(7), np.ones(7),
        (np.ones((7, 2)),), (np.zeros(2),), ENCODER_FEATURES)
    del frozen.activation
    joblib.dump(frozen, path)
    assert clone(joblib.load(path)).activation == "relu"


def test_group_training_cap_preserves_whole_groups_and_is_repeatable():
    groups = np.repeat(np.arange(10), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    indices = np.arange(len(groups))
    chosen = group_limited_training(indices, groups, 20, 42)
    assert len(chosen) <= 20
    for group in np.unique(groups[chosen]):
        assert set(indices[groups == group]) <= set(chosen)
    np.testing.assert_array_equal(chosen, group_limited_training(indices, groups, 20, 42))


def test_yale_conversion_uses_only_intake_and_keeps_native_esi(tmp_path):
    data = pd.DataFrame({"esi": [1, 2, None, 3], "dep_name": ["A", "B", "C", "A"],
        "age": [50, 60, 40, 8], "triage_vital_o2": [95, None, 97, 98],
        "triage_vital_rr": [18, 20, 22, 24], "triage_vital_temp": [98.6, 101.3, 100, 99],
        "triage_vital_hr": [80, 90, 100, 110], "triage_vital_sbp": [120, 130, 140, 100],
        "triage_vital_dbp": [80, 85, 90, 70], "disposition": ["OUTCOME_SENTINEL"]*4,
        "labs_last": ["OUTCOME_SENTINEL"]*4})
    source, output = tmp_path / "yale.csv", tmp_path / "esi.csv"
    data.to_csv(source, index=False)
    profile = prepare(source, output)
    actual = pd.read_csv(output)
    assert len(actual) == 2 and actual.esi_acuity.tolist() == [1, 2]
    assert actual.temperature.tolist() == pytest.approx([37, 38.5])
    assert actual.pain_score.isna().all() and actual.chief_complaint.isna().all()
    assert actual.mental_status.eq("UNKNOWN").all() and actual.injury.eq("UNKNOWN").all()
    assert "OUTCOME_SENTINEL" not in output.read_text()
    assert not {"disposition", "labs_last", "ktas_expert"} & set(actual)
    assert profile["excluded_missing_esi"] == 1 and profile["excluded_unsupported_age_with_label"] == 1
    with pytest.raises(ValueError, match="ESI"):
        load_dataset(output)


def test_optional_selective_rdata_reader_matches_known_values_and_ignores_other_columns(tmp_path):
    # Optional converter is kept outside serving dependencies.
    reader_dir = Path(__file__).resolve().parents[2] / "output" / "dataset_readers"
    if reader_dir.is_dir():
        sys.path.insert(0, str(reader_dir))
    pyreadr = pytest.importorskip("pyreadr")
    data = pd.DataFrame({"esi": ["1", "3", "5"], "dep_name": ["A", "B", "C"],
        "age": [30., 50., 70.], **{name: [1., np.nan, 3.] for name in ALLOWLIST if name not in {"esi", "dep_name", "age"}},
        "disposition": ["OUTCOME_SENTINEL"]*3})
    path = tmp_path / "small.RData"
    pyreadr.write_rdata(str(path), data, df_name="df")
    actual = read_rdata_columns(path, ALLOWLIST)
    assert list(actual) == ALLOWLIST and "disposition" not in actual
    assert actual.esi.tolist() == ["1", "3", "5"]
    np.testing.assert_allclose(actual.age, data.age)
    np.testing.assert_allclose(actual.triage_vital_hr, data.triage_vital_hr, equal_nan=True)
