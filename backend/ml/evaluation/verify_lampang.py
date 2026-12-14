"""Recompute native test metrics and verify that source/serving artifacts stayed intact."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import joblib
import numpy as np

from ..data.prepare_lampang import CLASSES, FEATURE_SETS, SOURCE_SHA256, TARGET, digest
from ..training.lampang_benchmark import metrics, read_partition


def verify(folder, inputs, report, package_dir=None):
    if package_dir:
        sys.path.insert(0, str(Path(package_dir).resolve()))
    folder, inputs, report = Path(folder), Path(inputs), Path(report)
    root = Path(__file__).resolve().parents[3]
    r = json.loads((folder/'results.json').read_text(encoding='utf-8'))
    profile = json.loads((inputs/'import_profile.json').read_text(encoding='utf-8'))
    frames = {name: read_partition(inputs, name, profile) for name in ['train','validation','test']}
    for left, a in frames.items():
        for right, b in frames.items():
            if left != right:
                assert not set(a.encounter_id) & set(b.encounter_id)
                assert not set(a.input_group) & set(b.input_group)
    assert sum(len(f) for f in frames.values()) == 42474
    assert digest(root/'output/datasets/lampang_triage_2024/DatasetPredictTriage.xlsx') == SOURCE_SHA256
    assert digest(inputs/'native_intake.csv') == profile['native_csv_sha256']
    predictions = np.load(folder/'test_probabilities.npz', allow_pickle=False)
    test = frames['test']
    np.testing.assert_array_equal(predictions['actual'], test[TARGET].to_numpy())
    np.testing.assert_array_equal(predictions['encounter_ids'], test.encounter_id.to_numpy(dtype=str))
    for key in ['selected','best_neural','best_core']:
        p = predictions[key]
        assert p.shape == (len(test), 5) and np.isfinite(p).all() and (p >= 0).all()
        np.testing.assert_allclose(p.sum(axis=1), 1., rtol=0, atol=1e-12)
        actual = metrics(test[TARGET], p)
        for metric in ['accuracy','macro_f1','high_acuity_recall','undertriage_rate','log_loss','brier_multiclass','ece_10_bins']:
            assert abs(actual[metric] - r['test_metrics'][key][metric]) < 1e-12
        assert actual['confusion_matrix'] == r['test_metrics'][key]['confusion_matrix']
        assert actual['correct'] == r['test_metrics'][key]['correct']
    selection = json.loads((folder/'selection_before_test.json').read_text(encoding='utf-8'))
    assert selection['selected_policy'] == r['selection']['selected_policy']
    assert selection['protocol_sha256'] == digest(folder/'protocol_before_training.json')
    artifact_path = folder/'selected_esi_research.joblib'
    artifact = joblib.load(artifact_path)
    assert artifact['target_name'] == TARGET and artifact['label_scale'] == 'ESI' and artifact['research_only']
    assert artifact['selection_sha256'] == digest(folder/'selection_before_test.json')
    assert digest(artifact_path) == r['artifact_sha256']
    np.testing.assert_array_equal(artifact['pipeline'].predict_proba(test[FEATURE_SETS['workflow']]), predictions['selected'])
    expected = {
        'backend/ml/models/triage_model.joblib': 'ea4762c8eceba50cb470a78e5d29ef52a87e96ad3f58ef8dadaed127d5db35a8',
        'backend/ml/models/ktas_neural_network.joblib': 'e814a2d957fa5653ad73b10545b4fb3cb669d3a3febdcdfd5f8487d62f83c4df',
        'backend/ml/data/ktas_triage.csv': '0d06341273a5906e22eabaeefdf3444ce3974e38b6dc51388a903a8f62ad2c23'}
    hashes = {}
    for name, sha in expected.items():
        hashes[name] = digest(root/name)
        assert hashes[name] == sha
    required = int(np.ceil(.95*len(test)))
    reached = r['test_metrics']['selected']['correct'] >= required
    assert required == r['target_95_required_correct'] and reached == r['target_95_met']
    files = ['backend/ml/data/prepare_lampang.py', 'backend/ml/training/lampang_models.py',
             'backend/ml/training/lampang_benchmark.py', 'backend/ml/evaluation/report_lampang.py',
             'backend/ml/evaluation/verify_lampang.py', 'backend/tests/test_lampang.py']
    result = {'verified_at_utc': datetime.now(timezone.utc).isoformat(), 'source_sha256_matches': True,
        'partition_checksums_match': True, 'encounter_and_input_groups_disjoint': True,
        'all_eligible_test_records_scored': len(test), 'test_probabilities_valid': True,
        'all_reported_test_metrics_recomputed': True, 'reloaded_predictions_bitwise_equal': True,
        'frozen_selection_and_protocol_hashes_match': True, 'artifact_native_esi_and_research_only': True,
        'canonical_artifacts_unchanged': hashes, 'implementation_sha256': {f: digest(root/f) for f in files},
        'selected_correct': r['test_metrics']['selected']['correct'], 'required_correct_for_95': required,
        'target_95_met': reached, 'interpretation': 'Integrity/reproducibility checks, not external clinical validation'}
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, default=Path('../output/datasets/lampang_models_v1'))
    parser.add_argument('--inputs', type=Path, default=Path('../output/datasets/lampang_native_v1'))
    parser.add_argument('--report', type=Path, default=Path('../docs/LAMPANG_VERIFICATION.json'))
    parser.add_argument('--package-dir', type=Path)
    a = parser.parse_args()
    verify(a.models, a.inputs, a.report, a.package_dir)


if __name__ == '__main__':
    main()
