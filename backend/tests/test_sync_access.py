from datetime import datetime, timezone
from uuid import uuid4

from app.models import Role

from .conftest import auth_headers, make_patient, make_user, seed_facilities


def operation(entity, payload):
    return {"id": str(uuid4()), "entity": entity, "operation": "create",
            "client_ts": datetime.now(timezone.utc).isoformat(), "payload": payload}


def sync(client, user, op):
    response = client.post("/sync/batch", headers=auth_headers(user), json={"ops": [op]})
    assert response.status_code == 200
    return response.json()["results"][0]


def test_assessment_sync_replay_is_scoped_to_its_owner(client, db):
    asha = make_user(db, Role.ASHA)
    doctor = make_user(db, Role.PHC_DOCTOR)
    patient = make_patient(db, asha_id=asha.id)
    op = operation("assessment", {"patient_id": patient.id, "input": {"age": 40, "spo2": 94}})
    saved = sync(client, asha, op)
    assert saved["status"] == "APPLIED"
    assert sync(client, asha, op)["result"] == saved["result"]
    replay = sync(client, doctor, op)
    assert replay["status"] == "CONFLICT"
    assert "assessment" not in replay["result"]


def test_sync_validates_vitals_and_retries_a_missing_patient(client, db):
    phc, _, _ = seed_facilities(db)
    asha = make_user(db, Role.ASHA, facility_id=phc.id)
    patient_id = str(uuid4())
    visit = operation("visit", {"patient_id": patient_id, "complaint": "Test visit"})
    assert sync(client, asha, visit)["result"]["retryable"] is True
    patient = operation("patient", {"id": patient_id, "name": "Test patient", "age": 40, "gender": "OTHER"})
    assert sync(client, asha, patient)["status"] == "APPLIED"
    assert sync(client, asha, visit)["status"] == "APPLIED"
    vital = operation("vital", {"patient_id": patient_id, "spo2": 200})
    assert sync(client, asha, vital)["status"] == "CONFLICT"
    records = client.get(f"/patients/{patient_id}/records", headers=auth_headers(asha)).json()
    assert len(records["visits"]) == 1
    assert records["vitals"] == []
