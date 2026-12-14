"""Native KTAS data, inference, persistence and workflow-separation tests."""
import json
import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import RandomForestClassifier

from app.models import Assessment, Role
from ml.inference import loader
from ml.preprocessing.features import CLASS_NAMES, FEATURE_NAMES, SCHEMA_VERSION, TARGET_NAME
from ml.preprocessing.pipeline import build_pipeline
from .conftest import auth_headers, make_patient, make_user


@pytest.fixture(autouse=True)
def disable_ml(monkeypatch):
    monkeypatch.setenv("RAKSHA_ML_DISABLED", "1")
    loader._reset_cache()
    yield
    loader._reset_cache()


@pytest.fixture(params=["random_forest", "neural_network_mlp"])
def fitted_artifact(tmp_path, monkeypatch, request):
    import joblib
    rng = np.random.default_rng(7)
    n = 150
    X = pd.DataFrame({
        "age": rng.uniform(16, 90, n), "spo2": rng.integers(80, 101, n),
        "respiratory_rate": rng.integers(12, 40, n),
        "temperature": rng.normal(37.5, 1, n),
        "heart_rate": rng.integers(50, 150, n),
        "systolic": rng.integers(90, 170, n), "diastolic": rng.integers(60, 110, n),
        "pain_score": rng.integers(0, 11, n).astype(float),
        "mental_status": rng.choice(["ALERT", "VOICE", "PAIN", "UNRESPONSIVE"], n),
        "injury": rng.choice(["YES", "NO", "UNKNOWN"], n),
        "chief_complaint": rng.choice(["fever and cough", "chest discomfort", "arm injury"], n),
    })
    y = np.tile(CLASS_NAMES, n // 5)
    from ml.training.neural_network import BalancedMLPClassifier
    classifier = (BalancedMLPClassifier(max_epochs=6, patience=2, random_state=0)
                  if request.param == "neural_network_mlp"
                  else RandomForestClassifier(n_estimators=20, random_state=0))
    pipe = build_pipeline(classifier)
    pipe.fit(X, y)
    path = tmp_path / "model.joblib"
    joblib.dump({
        "pipeline": pipe, "classes": CLASS_NAMES, "feature_names": FEATURE_NAMES,
        "schema_version": SCHEMA_VERSION, "target_name": TARGET_NAME, "model_name": request.param,
        "model_family": "NEURAL_NETWORK" if request.param == "neural_network_mlp" else "CLASSICAL_ML",
        "neural_training": classifier.training_details() if request.param == "neural_network_mlp" else None,
        "model_version": "test-ktas", "global_feature_weights": {"age": 0.4, "temperature": 0.6},
    }, path)
    monkeypatch.setattr(loader, "ARTIFACT_PATH", path)
    monkeypatch.delenv("RAKSHA_ML_DISABLED")
    loader._reset_cache()
    return path


def _asha(db):
    return make_user(db, Role.ASHA, email="ml-asha@test.raksha")


def test_fallback_mode_labelled_when_model_disabled(client, db):
    response = client.post("/triage/assess", headers=auth_headers(_asha(db)),
                           json={"age": 40, "spo2": 88, "breathing_difficulty": True})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "RULE_BASED_FALLBACK"
    assert body["confidence"] is None and body["ktas_level"] is None
    assert body["risk_level"] == "CRITICAL"
    assert body["workflow_risk_source"] == "RULE_BASED"


def test_model_status_endpoint_reports_fallback(client, db):
    body = client.get("/triage/model", headers=auth_headers(_asha(db))).json()
    assert body["mode"] == "RULE_BASED_FALLBACK" and body["available"] is False


def test_inference_uses_native_labels_and_imputes_missing_measurements(fitted_artifact):
    result = loader.predict_record({"age": 67.5, "temperature": 38.2})
    assert result.ktas_level in range(1, 6)
    assert set(result.probabilities) == set(CLASS_NAMES)
    assert sum(result.probabilities.values()) == pytest.approx(1, abs=0.001)
    assert set(result.missing_features) == set(FEATURE_NAMES) - {"age", "temperature"}
    assert result.feature_names == FEATURE_NAMES
    assert result.contributing_features
    assert loader.model_info()["schema_version"] == SCHEMA_VERSION
    assert result.model_family in {"CLASSICAL_ML", "NEURAL_NETWORK"}


def test_schema_mismatch_rejects_legacy_artifact(fitted_artifact):
    import joblib
    artifact = joblib.load(fitted_artifact)
    artifact["schema_version"] = "old-four-class"
    joblib.dump(artifact, fitted_artifact)
    loader._reset_cache()
    assert loader.is_ml_available() is False


@pytest.mark.parametrize("foreign_target", ["esi_acuity", "iran_triage_grade", "nhamcs_immediacy"])
def test_foreign_target_rejected_even_if_class_numbers_and_schema_match(fitted_artifact, foreign_target):
    import joblib
    artifact = joblib.load(fitted_artifact)
    artifact["target_name"] = foreign_target
    joblib.dump(artifact, fitted_artifact)
    loader._reset_cache()
    assert loader.is_ml_available() is False


def test_no_vitals_yields_rule_fallback(client, db, fitted_artifact):
    body = client.post("/triage/assess", headers=auth_headers(_asha(db)),
                       json={"age": 40}).json()
    assert body["mode"] == "RULE_BASED_FALLBACK"
    assert body["ktas_level"] is None


@pytest.mark.parametrize("extra", [{"age": 12}, {"age": 30, "pregnant": True}])
def test_out_of_scope_patients_do_not_receive_ktas_estimate(client, db, fitted_artifact, extra):
    body = client.post("/triage/assess", headers=auth_headers(_asha(db)),
                       json={**extra, "spo2": 98, "temperature": 37}).json()
    assert body["mode"] == "RULE_BASED_FALLBACK"
    assert body["ktas_level"] is None and body["fallback_reason"]


def test_ktas_prediction_cannot_lower_workflow_risk(client, db, monkeypatch):
    import ml.inference as inference
    monkeypatch.setattr(inference, "is_ml_available", lambda: True)
    monkeypatch.setattr(inference, "predict_record", lambda record: loader.MLResult(
        ktas_level=5, confidence=0.99, probabilities={"5": 0.99},
        model_name="test", model_version="test", feature_names=FEATURE_NAMES))
    body = client.post("/triage/assess", headers=auth_headers(_asha(db)),
                       json={"age": 55, "spo2": 86}).json()
    assert body["ktas_level"] == 5 and body["mode"] == "ML_MODEL"
    assert body["risk_level"] == "CRITICAL"
    assert body["recommended_action"] == "EMERGENCY_REFERRAL"
    assert body["score"] != 99  # probability is never a workflow risk score
    assert not body["rule_version"].startswith("ml-")


def test_model_metadata_survives_record_reload_and_confirmation(client, db, fitted_artifact):
    asha = _asha(db)
    patient = make_patient(db, asha_id=asha.id)
    body = client.post("/triage/assess", headers=auth_headers(asha),
                       json={"patient_id": patient.id, "age": 67.5, "temperature": 38.2,
                             "chief_complaint": "Cough since yesterday", "systolic": 125,
                             "diastolic": 80, "pain_score": 3, "pain_present": "YES",
                             "mental_status": "ALERT", "injury": "NO"}).json()
    assert body["mode"] == "ML_MODEL"
    saved = db.get(Assessment, body["assessment_id"])
    assert saved.decision_support["ktas_level"] == body["ktas_level"]
    assert saved.decision_support["model_family"] == body["model_family"]
    assert saved.input_snapshot["chief_complaint"] == "Cough since yesterday"
    assert saved.input_snapshot["mental_status"] == "ALERT"
    assert saved.input_snapshot["pain_score"] == 3
    assert saved.input_snapshot["systolic"] == 125
    records = client.get(f"/patients/{patient.id}/records", headers=auth_headers(asha)).json()
    assert records["assessments"][0]["decision_support"]["ktas_level"] == body["ktas_level"]
    latest = client.get("/triage/assessments/latest", headers=auth_headers(asha)).json()
    assert latest[0]["decision_support"]["confidence"] == body["confidence"]
    doctor = make_user(db, Role.PHC_DOCTOR)
    confirmed = client.post(f"/triage/assessments/{saved.id}/confirm",
                            headers=auth_headers(doctor))
    assert confirmed.status_code == 200
    assert confirmed.json()["ktas_level"] == body["ktas_level"]


def test_offline_sync_reassesses_with_ktas_and_celsius(client, db, fitted_artifact):
    from datetime import datetime, timezone
    asha = _asha(db)
    patient = make_patient(db, asha_id=asha.id)
    response = client.post("/sync/batch", headers=auth_headers(asha), json={"ops": [{
        "id": "test-offline-ktas", "entity": "assessment", "operation": "create",
        "client_ts": datetime.now(timezone.utc).isoformat(),
        "payload": {"patient_id": patient.id, "input": {
            "age": 67.5, "temp": 38.2, "rr": 20, "hr": 90,
            "systolic": 125, "diastolic": 80, "pain_score": 3, "pain_present": "YES",
            "mental_status": "ALERT", "injury": "NO",
            "chief_complaint": "Fever", "symptoms": ["Fever"],
        }},
    }]})
    assert response.status_code == 200
    assert response.json()["applied"] == 1
    saved = db.query(Assessment).filter_by(patient_id=patient.id).one()
    assert saved.input_snapshot["temperature"] == 38.2
    assert saved.input_snapshot["age"] == 67.5
    assert saved.input_snapshot["pain_score"] == 3
    assert saved.input_snapshot["systolic"] == 125
    assert saved.decision_support["ktas_level"] in range(1, 6)


def test_public_dataset_preserves_native_target_and_excludes_leakage():
    from ml.data.ktas import load_dataset
    from ml.paths import DEFAULT_KTAS_CSV
    df = load_dataset(DEFAULT_KTAS_CSV)
    assert len(df) == 1267
    assert df["ktas_expert"].value_counts().to_dict() == {"1": 26, "2": 220, "3": 487, "4": 459, "5": 75}
    assert df["spo2"].isna().sum() == 697
    assert not set(FEATURE_NAMES) & {"ktas_expert", "KTAS_RN", "site", "source_row", "Disposition", "pain_present"}
    assert {"chief_complaint", "systolic", "diastolic", "pain_score", "mental_status", "injury"} <= set(FEATURE_NAMES)
    assert "UNKNOWN" in df["pain_present"].unique()
    assert df["age"].min() == 15.5


def test_offline_missing_age_uses_patient_record_and_preserves_child_scope(client, db, fitted_artifact):
    from datetime import datetime, timezone
    asha = _asha(db)
    patient = make_patient(db, asha_id=asha.id)
    patient.age = 12
    db.commit()
    response = client.post("/sync/batch", headers=auth_headers(asha), json={"ops": [{
        "id": "child-age-from-record", "entity": "assessment", "operation": "create",
        "client_ts": datetime.now(timezone.utc).isoformat(),
        "payload": {"patient_id": patient.id, "input": {"temp": 38.2}},
    }]})
    assert response.status_code == 200 and response.json()["applied"] == 1
    saved = db.query(Assessment).filter_by(patient_id=patient.id).one()
    assert saved.input_snapshot["age"] == 12
    assert saved.decision_support["mode"] == "RULE_BASED_FALLBACK"
    assert saved.decision_support["ktas_level"] is None


def test_loader_rejects_four_class_targets(tmp_path):
    from ml.data.ktas import load_dataset
    frame = pd.DataFrame([{**{f: 20 for f in FEATURE_NAMES}, "ktas_expert": "HIGH"}])
    path = tmp_path / "wrong.csv"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="original integer"):
        load_dataset(path)


def test_native_metrics_count_undertriage_in_correct_direction():
    from ml.evaluation.metrics import build_metrics
    metrics = build_metrics(["1", "2", "3", "4", "5"], ["2", "1", "3", "4", "5"], CLASS_NAMES)
    assert metrics["undertriage_rate"] == 0.2
    assert metrics["urgent_recall_levels_1_2"] == 1
    assert metrics["per_class"]["1"]["recall_95_ci"] is not None


def test_legacy_synthetic_generator_class_balance_is_corrected():
    from ml.data.generate import generate_dataset
    counts = generate_dataset(rows=1000)["level"].value_counts().to_dict()
    assert counts == {"LOW": 450, "MEDIUM": 300, "HIGH": 170, "CRITICAL": 80}
