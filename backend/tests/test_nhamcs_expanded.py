"""Expanded native source: intake-only import, time splits and reason encoding."""
from math import ceil

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.model_selection import train_test_split

from ml.data.ktas import load_dataset
from ml.data.prepare_nhamcs_expanded import FEATURES, NUMERIC, REASONS, TARGET, YEARS, normalize_expanded
from ml.training import nhamcs_expanded_models as models
from ml.training.nhamcs_expanded_benchmark import REGIMES, partition


def source_rows(year=2015):
    return pd.DataFrame({"AGE": [40., 50., 60., 8., 70., 30.], "AGEFL": [0, 1, -9, 0, 0, 0],
        "POPCT": [98, -9, 95, 97, 96, 0], "RESPR": [18, 0, 20, 22, 24, 0],
        "TEMPF": [981, 1004, 982, 983, 984, -9], "PULSE": [80, 0, 90, 100, 110, 998],
        "BPSYS": [120, 0, 130, 100, 140, -9], "BPDIAS": [80, 998, 90, 60, 100, -9],
        "PAINSCALE": [0, -8, 5, 4, 3, -9], "RFV1": [15451, 10100, 14400, 10050, 10400, -9],
        "RFV2": [-9]*6, "RFV3": [-9]*6, "RFV4": [15310, -9, 10050, -9, -9, 14500],
        "RFV5": [-9, 14500, -9, -9, -9, 99999], "IMMEDR": [1, 2, 3, 4, -8, 5],
        "YEAR": [year]*6, "HOSPCODE": [1, 1, 2, 2, 3, 3], "PATCODE": [1, 2, 1, 2, 1, 2],
        "PATWT": [100.]*6, "CPSUM": [1]*6, "CSTRATM": [1]*6,
        "DIAG1": ["FORBIDDEN_OUTCOME"]*6, "TEMPF2": [999]*6, "ADMIT": [1]*6})


@pytest.mark.parametrize("year", [2015, 2016, 2017, 2018])
def test_older_releases_preserve_native_targets_five_reasons_and_measurement_semantics(year, tmp_path):
    data, profile = normalize_expanded(source_rows(year), year)
    assert len(data) == 3 and data[TARGET].tolist() == ["1", "2", "5"]
    assert data.reason_4.tolist() == ["15310", "UNKNOWN", "14500"]
    assert data.reason_5.tolist() == ["UNKNOWN", "14500", "UNKNOWN"]
    assert data.temperature.iloc[:2].tolist() == pytest.approx([(98.1-32)*5/9, 38.])
    assert data.heart_rate.iloc[1] == 0 and data.spo2.iloc[2] == 0
    assert np.isnan(data.heart_rate.iloc[2]) and np.isnan(data.diastolic.iloc[1])
    assert not {"DIAG1", "TEMPF2", "ADMIT", "IMMEDR"} & set(data)
    assert profile["excluded_labelled_imputed_age"] == 1
    path = tmp_path / "native.csv"
    data.to_csv(path, index=False)
    assert "FORBIDDEN_OUTCOME" not in path.read_text()
    with pytest.raises(ValueError, match="NHAMCS"):
        load_dataset(path)


def test_expanded_import_rejects_unreviewed_year_or_missing_new_reason_field():
    with pytest.raises(ValueError):
        normalize_expanded(source_rows(2014), 2014)
    with pytest.raises(ValueError):
        normalize_expanded(source_rows().drop(columns="RFV5"), 2015)


def native_rows():
    rng = np.random.default_rng(17)
    data = pd.DataFrame(rng.normal(size=(75, 8)), columns=NUMERIC)
    data["age"] = np.arange(75)+16
    data.loc[::7, "heart_rate"] = np.nan
    for i, name in enumerate(REASONS):
        data[name] = ["15310", "14500", "UNKNOWN"]*25 if i < 3 else "UNKNOWN"
    return data, np.asarray(models.CLASSES*15)


def test_reason_bag_preserves_primary_role_and_repeated_secondary_reasons():
    data = pd.DataFrame([["15310", "15310", "15311", "UNKNOWN", "UNKNOWN"]], columns=REASONS)
    document = models.reason_documents(data)[0]
    assert document == {"primary:15310": 1., "secondary:15310": 1., "secondary:15311": 1., "prefix:153": 3.}


def test_reason_projection_handles_empty_training_vocabulary_and_ignores_future_tokens():
    blank = pd.DataFrame("UNKNOWN", index=range(10), columns=REASONS)
    encoder = models.ReasonProjection().fit(blank)
    held = blank.copy()
    held["reason_1"] = "89990"
    np.testing.assert_array_equal(encoder.transform(blank), encoder.transform(held))
    assert "primary:89990" not in encoder.vectorizer_.vocabulary_


def test_reason_vocabulary_and_idf_do_not_change_after_prediction():
    data, _ = native_rows()
    encoder = models.ReasonProjection().fit(data[REASONS])
    vocabulary, idf = encoder.vectorizer_.vocabulary_.copy(), encoder.tfidf_.idf_.copy()
    held = data[REASONS].iloc[:3].copy()
    held["reason_5"] = "89990"
    encoder.transform(held)
    assert encoder.vectorizer_.vocabulary_ == vocabulary
    np.testing.assert_array_equal(encoder.tfidf_.idf_, idf)


@pytest.mark.parametrize("metadata", [TARGET, "year", "hospital_group"])
def test_native_models_refuse_targets_and_metadata_as_inputs(metadata):
    data, y = native_rows()
    data[metadata] = 1
    with pytest.raises(ValueError, match="exactly"):
        models.ExpandedNHAMCSModel(models.SPECS[0]).fit(data, y)


def test_neural_reason_dictionary_and_numeric_medians_exclude_inner_validation(monkeypatch):
    data, y = native_rows()
    _, held = train_test_split(np.arange(len(y)), test_size=ceil(.15*len(y)), stratify=y, random_state=42)
    data.loc[held, "reason_5"] = "89990"
    fitted = []
    factory = models.embedded_preprocessor
    def record():
        transformer = factory()
        fitted.append(transformer)
        return transformer
    monkeypatch.setattr(models, "embedded_preprocessor", record)
    model = models.ExpandedNHAMCSNeural(hidden_layer_sizes=(8,), max_epochs=3, patience=1,
        balance_strength=0., group_early_stopping=True, random_state=42).fit(data, y)
    assert "secondary:89990" not in fitted[0].named_transformers_["reasons"].vectorizer_.vocabulary_
    assert "secondary:89990" in fitted[1].named_transformers_["reasons"].vectorizer_.vocabulary_
    medians = data.iloc[model.selection_train_indices_][NUMERIC].median().to_numpy()
    np.testing.assert_allclose(fitted[0].named_transformers_["numeric"].named_steps["impute"].statistics_, medians)
    assert model.inner_validation_group_overlap_ == 0


@pytest.mark.parametrize("reason_count", [3, 5])
def test_optional_xgboost_preserves_zero_vs_missing_and_reason_ablation(reason_count, tmp_path):
    pytest.importorskip("xgboost")
    data, y = native_rows()
    data.loc[0, "heart_rate"] = 0.
    data.loc[1, "heart_rate"] = np.nan
    spec = {"id": "test", "family": "xgboost", "iterations": 3, "depth": 2, "reason_count": reason_count}
    model = models.ExpandedNHAMCSModel(spec).fit(data, y)
    raw = model._tree_values(data)
    assert isinstance(raw, np.ndarray) and raw[0, NUMERIC.index("heart_rate")] == 0
    assert np.isnan(raw[1, NUMERIC.index("heart_rate")])
    changed = data.copy()
    changed["reason_5"] = "89990"
    if reason_count == 3:
        np.testing.assert_array_equal(model._tree_values(data), model._tree_values(changed))
    else:
        assert not np.array_equal(model._tree_values(data)[:, 8:], model._tree_values(changed)[:, 8:])
    path = tmp_path / "source.joblib"
    joblib.dump(model, path)
    p = model.predict_proba(data)
    assert p.shape == (75, 5)
    np.testing.assert_allclose(p.sum(axis=1), 1.)
    np.testing.assert_array_equal(p, joblib.load(path).predict_proba(data))


def temporal_rows():
    return pd.DataFrame({"year": np.repeat(YEARS, 5), TARGET: models.CLASSES*len(YEARS),
                         "encounter_id": [f"record:{i}" for i in range(5*len(YEARS))]})


@pytest.mark.parametrize("name", list(REGIMES))
def test_both_history_regimes_use_same_future_test_and_no_future_training(name):
    data = temporal_rows()
    training, validation, final, test = partition(data, REGIMES[name])
    assert set(validation.year) == {2021} and set(test.year) == {2022}
    assert training.year.max() == 2020 and final.year.max() == 2021
    assert not set(final.encounter_id) & set(test.encounter_id)
    assert len(test) == 5


def test_partition_rejects_duplicate_release_encounters():
    data = temporal_rows()
    data.loc[len(data)-1, "encounter_id"] = data.encounter_id.iloc[0]
    with pytest.raises(ValueError, match="unique"):
        partition(data, REGIMES["expanded_2015_2021"])
