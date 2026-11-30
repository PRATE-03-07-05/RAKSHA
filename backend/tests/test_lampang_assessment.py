"""The app persists ESI decisions and replays the same intake on offline sync."""
from datetime import datetime, timezone
from functools import partial
import json
from types import SimpleNamespace

import httpx

from app.models import Role
from app.services import lampang
from ml.data.prepare_lampang import WORKFLOW

from .conftest import auth_headers, make_patient, make_user


def intake(patient_id):
    return {
        "patient_id": patient_id, "research_model": "LAMPANG_ESI", "age": 55,
        "spo2": 88, "respiratory_rate": 24, "temperature": 37.3, "heart_rate": 100,
        "pain_score": 0, "injury": "NO", "chief_complaint": "Retained in Raksha only",
        "esi_intake": {"gcs": 15, "sex": "female", "complaint_code": "5",
                       "carrier": "self", "transport": "walk", "shift": "morning"},
    }


def worker(monkeypatch, reply):
    requests = []

    def handler(req):
        assert req.headers["Authorization"] == "Bearer unit-test-worker-token"
        body = json.loads(req.content)
        assert set(body) == set(WORKFLOW)
        requests.append(body)
        return httpx.Response(200, json=reply)

    monkeypatch.setattr(lampang, "get_settings", lambda: SimpleNamespace(
        lampang_service_url="http://local-worker", lampang_service_token="unit-test-worker-token"))
    monkeypatch.setattr(lampang.httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(handler)))
    return requests


def test_lampang_estimate_stays_separate_from_workflow_and_survives_sync(client, db, monkeypatch):
    asha = make_user(db, Role.ASHA)
    patient = make_patient(db, asha_id=asha.id)
    headers = auth_headers(asha)
    sent = worker(monkeypatch, {"status": "RESEARCH_ESTIMATE", "level": 3, "confidence": .93})
    body = intake(patient.id)
    response = client.post("/triage/assess", headers=headers, json=body)
    assert response.status_code == 200
    result = response.json()
    assert result["mode"] == "ML_MODEL" and result["esi"]["level"] == 3
    assert result["risk_level"] == "CRITICAL" and result["ktas_level"] is None
    saved = client.get(f"/triage/assessments/{result['assessment_id']}", headers=headers).json()
    assert saved["decision_support"]["esi"] == result["esi"]
    assert saved["input_snapshot"]["esi_intake"] == body["esi_intake"]

    raw = {**body, "temp": body["temperature"], "rr": body["respiratory_rate"], "hr": body["heart_rate"]}
    sync = client.post("/sync/batch", headers=headers, json={"ops": [{
        "id": "test-offline-esi", "entity": "assessment", "operation": "create",
        "client_ts": datetime.now(timezone.utc).isoformat(),
        "payload": {"patient_id": patient.id, "input": raw},
    }]})
    assert sync.status_code == 200
    saved = sync.json()["results"][0]["result"]["assessment"]
    assert saved["decision_support"]["esi"] == result["esi"] and sent[0] == sent[1]


def test_lampang_review_withholds_the_level(client, db, monkeypatch):
    asha = make_user(db, Role.ASHA)
    body = intake(None)
    headers = auth_headers(asha)
    sent = worker(monkeypatch, {"status": "CLINICIAN_REVIEW", "confidence": .7,
                               "reason": "BELOW_CONFIDENCE_CUTOFF"})
    result = client.post("/triage/assess", headers=headers, json=body).json()
    assert result["esi"]["status"] == "CLINICIAN_REVIEW"
    assert result["esi"]["level"] is None and result["ktas_level"] is None
    assert result["risk_level"] == "CRITICAL"
    missing = client.post("/triage/assess", headers=headers, json={**body, "esi_intake": {}}).json()
    assert missing["esi"]["reason"] == "MISSING_INTAKE_FIELDS" and len(sent) == 1
    monkeypatch.setattr(lampang, "get_settings", lambda: SimpleNamespace(lampang_service_url="", lampang_service_token=""))
    unavailable = client.post("/triage/assess", headers=headers, json=body).json()
    assert unavailable["esi"]["reason"] == "MODEL_UNAVAILABLE" and unavailable["esi"]["level"] is None


def test_saved_lampang_intake_uses_patient_eligibility(client, db, monkeypatch):
    asha = make_user(db, Role.ASHA)
    patient = make_patient(db, asha_id=asha.id)
    patient.age = 15
    patient.pregnant = True
    db.commit()
    sent = worker(monkeypatch, {"status": "RESEARCH_ESTIMATE", "level": 3, "confidence": .93})
    response = client.post("/triage/assess", headers=auth_headers(asha),
                           json={**intake(patient.id), "pregnant": False})
    assert response.status_code == 200
    assert response.json()["esi"]["reason"] == "OUTSIDE_RESEARCH_SCOPE"
    assert not sent
