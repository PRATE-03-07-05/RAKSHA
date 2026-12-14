"""Native source separation, excluded interventions, split isolation and prediction integrity."""
import joblib
import numpy as np
import pandas as pd
import pytest

from ml.data.prepare_lampang import CLASSES, CORE, FEATURE_SETS, SOURCE_COLUMNS, TARGET, normalize, split_indices
from ml.data.ktas import load_dataset
from ml.training.lampang_models import LampangModel, reviewed, apply_policy
from ml.training.lampang_benchmark import metrics, scaled


def source(n=150):
    data = pd.DataFrame({c: np.zeros(n) for c in SOURCE_COLUMNS})
    data['order'] = np.arange(n)+1
    data['triagelevel'] = np.resize(CLASSES, n)
    data['age'] = np.arange(n) % 70 + 16
    for key, value in {'bp_sys': 120., 'bp_di': 75., 'map': 90., 'pr': 80., 'rr': 18.,
                       'spo2': 98., 'temp': 37., 'gcs_sum': 15., 'pain scale': 2., 'cbd': 1}.items():
        data[key] = value
    data['pr'] += np.arange(n)*.01
    for key, value in {'sex': 'female', 'shift': 'morning', 'carrier': 'self', 'transport': 'walk',
                       'ett': 'FORBIDDEN_PROCEDURE', 'tt': 'FORBIDDEN_PROCEDURE'}.items():
        data[key] = value
    return data


def test_import_preserves_rows_zero_pulse_and_native_target_without_interventions(tmp_path):
    raw = source()
    raw.loc[0, 'age'] = 15
    raw.loc[1, 'pr'] = 0
    raw.loc[2, ['bp_sys', 'bp_di']] = [80, 120]
    data, profile = normalize(raw)
    assert len(data) == 149 and data.heart_rate.iloc[0] == 0
    assert data[['systolic', 'diastolic']].iloc[1].isna().all()
    assert profile['quality_counts']['contradictory_bp_pairs_to_missing'] == 1
    assert not {'ett', 'tt', 'map', 'order', 'triagelevel', 'ktas_expert'} & set(data)
    assert data[TARGET].tolist() == raw.triagelevel.iloc[1:].tolist()
    path = tmp_path/'esi.csv'; data.to_csv(path, index=False)
    assert 'FORBIDDEN_PROCEDURE' not in path.read_text()
    with pytest.raises(ValueError):
        load_dataset(path)


def test_split_groups_identical_core_intake_even_with_different_workflow():
    raw = source()
    raw.loc[1, [c for c in SOURCE_COLUMNS if c not in ['order', 'triagelevel', 'transport']]] = raw.loc[0, [c for c in SOURCE_COLUMNS if c not in ['order', 'triagelevel', 'transport']]]
    raw.loc[1, 'transport'] = 'stretcher'
    data, _ = normalize(raw)
    parts = split_indices(data)
    sets = {name: set(data.iloc[idx].input_group) for name, idx in parts.items()}
    assert sum(len(idx) for idx in parts.values()) == len(data)
    assert not sets['train'] & sets['validation'] and not sets['test'] & (sets['train'] | sets['validation'])
    assert any(0 in idx and 1 in idx for idx in parts.values())
    again = split_indices(data)
    for name in parts:
        np.testing.assert_array_equal(parts[name], again[name])


@pytest.mark.parametrize('forbidden', [TARGET, 'ett', 'tt', 'order', 'encounter_id'])
def test_model_input_allowlist_rejects_labels_procedures_and_metadata(forbidden):
    data, _ = normalize(source())
    X = data[CORE].copy(); X[forbidden] = 1
    with pytest.raises(ValueError, match='exactly'):
        reviewed(X, 'core')


def test_preprocessing_fits_only_training_and_checkpoint_reproduces(tmp_path):
    data, _ = normalize(source())
    names = FEATURE_SETS['clinical']
    training, held = data.iloc[:100].copy(), data.iloc[100:].copy()
    held['complaint_code'] = 'HELDOUT_ONLY'
    held['age'] = 110
    spec = {'id': 'tiny', 'family': 'neural', 'fields': 'clinical', 'layers': [8],
        'activation': 'relu', 'solver': 'adam', 'lr': .001, 'alpha': .1, 'weight_power': .35,
        'epochs': 3, 'patience': 2, 'batch_size': 32}
    model = LampangModel(spec, seed=17).fit(training[names], training[TARGET], (held[names], held[TARGET]))
    categories = model.preprocessor_.named_transformers_['categories'].categories_
    assert all('HELDOUT_ONLY' not in set(x) for x in categories)
    mean_age = model.preprocessor_.named_transformers_['numeric'].named_steps['scale'].mean_[0]
    assert mean_age == pytest.approx(training.age.mean())
    p = model.predict_proba(held[names])
    np.testing.assert_allclose(p.sum(axis=1), 1.)
    assert p.shape == (50, 5) and np.isfinite(p).all()
    path = tmp_path/'native.joblib'; joblib.dump(model, path)
    np.testing.assert_array_equal(p, joblib.load(path).predict_proba(held[names]))
    with pytest.raises(ValueError):
        model.predict_proba(held[names].assign(ktas_expert=1))


def test_metrics_distinguish_exact_within_one_and_urgent_misses():
    y = np.array([1, 2, 3, 4, 5])
    p = np.eye(5)[[0, 2, 3, 4, 4]]*.99 + .002
    m = metrics(y, p)
    assert m['accuracy'] == .4 and m['within_one_level_accuracy'] == 1.
    assert m['high_acuity_recall'] == .5 and m['high_acuity_missed'] == 1
    np.testing.assert_array_equal(scaled(p, 2.).argmax(axis=1), p.argmax(axis=1))
    policy = {'members': ['a', 'b'], 'weights': [.25, .75], 'class_multipliers': [1, 2, 1, 1, 1]}
    q = apply_policy(policy, {'a': p, 'b': np.full((5,5), .2)})
    np.testing.assert_allclose(q.sum(axis=1), 1.)


@pytest.mark.parametrize('family', ['xgb', 'lgb'])
def test_optional_boosters_fit_native_labels_and_refit_fixed_count(family):
    pytest.importorskip('xgboost' if family == 'xgb' else 'lightgbm')
    data, _ = normalize(source())
    spec = {'id': 'tiny_' + family, 'family': family, 'fields': 'core', 'trees': 3,
            'depth': 2, 'min_child': 2, 'lr': .1, 'leaves': 7, 'leaf': 5}
    X, y = data[CORE], data[TARGET]
    model = LampangModel(spec).fit(X.iloc[:100], y.iloc[:100], (X.iloc[100:], y.iloc[100:]))
    refit = LampangModel(spec).fit(X, y, fixed_iterations=model.iterations_)
    p = refit.predict_proba(X)
    assert p.shape == (150, 5)
    np.testing.assert_allclose(p.sum(axis=1), 1.)
