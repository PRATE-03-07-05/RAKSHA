"""Regression tests for sub-centre registration and urgent referral handoff."""
from datetime import date
from uuid import uuid4
from app.models import Facility, FacilityType, Role
from .conftest import auth_headers, make_user, seed_facilities
from .test_sync_access import operation, sync


def setup_workers(db):
    phc, chc, _ = seed_facilities(db)
    sub = Facility(id="F-TEST-SUB", code="F-TEST-SUB", name="Test sub-centre",
                   facility_type=FacilityType.SUB_CENTER, village="Testpur", district="Pune")
    db.add(sub)
    db.commit()
    asha = make_user(db, Role.ASHA, facility_id=sub.id)
    staff = make_user(db, Role.PHC_STAFF, facility_id=phc.id)
    doctor = make_user(db, Role.PHC_DOCTOR, facility_id=phc.id)
    return phc, chc, sub, asha, staff, doctor


def test_registration_and_critical_referral_before_review(client, db):
    phc, chc, sub, asha, staff, doctor = setup_workers(db)
    body = {"name": "Regression patient", "age": 40, "gender": "FEMALE", "village": "Testpur"}
    assert client.post("/patients", headers=auth_headers(asha), json={**body, "phc_id": sub.id}).status_code == 422
    r = client.post("/patients", headers=auth_headers(asha), json=body)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["phc_id"] == phc.id
    for actor in (asha, staff, doctor):
        assert client.get("/patients?q=Regression", headers=auth_headers(actor)).json()["items"][0]["id"] == p["id"]
    a = client.post("/triage/assess", headers=auth_headers(asha), json={"patient_id": p["id"], "age": 40, "spo2": 86})
    assert a.status_code == 200, a.text
    assert a.json()["risk_level"] == "CRITICAL"
    path = "/triage/assessments/" + a.json()["assessment_id"]
    r = client.post("/referrals", headers=auth_headers(asha), json={
        "patient_id": p["id"], "from_facility_id": phc.id, "to_facility_id": chc.id,
        "reason": "Critical risk; clinician review pending", "priority": "EMERGENCY",
        "expected_date": date.today().isoformat()})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "SENT"
    assert client.get(path, headers=auth_headers(asha)).json()["confirmed"] is False
    assert client.post(path + "/confirm", headers=auth_headers(asha)).status_code == 403
    assert client.post(path + "/confirm", headers=auth_headers(doctor)).status_code == 200


def test_offline_registration_preserves_selected_phc(client, db):
    phc, _, _, asha, staff, _ = setup_workers(db)
    patient_id = str(uuid4())
    op = operation("patient", {"id": patient_id, "name": "Offline registration", "age": 40,
                               "gender": "OTHER", "village": "Testpur", "phc_id": phc.id})
    assert sync(client, asha, op)["status"] == "APPLIED"
    result = client.get("/patients?q=Offline registration", headers=auth_headers(staff)).json()
    assert result["items"][0]["id"] == patient_id
    assert result["items"][0]["phc_id"] == phc.id


def test_ambiguous_mapping_requires_selection(client, db):
    phc, _, _, asha, _, _ = setup_workers(db)
    db.add(Facility(id="OTHER-PHC", code="OTHER-PHC", name="Other PHC", facility_type=FacilityType.PHC,
                    village="Testpur", district="Pune"))
    db.commit()
    data = {"name": "Ambiguous", "age": 25, "gender": "OTHER", "village": "Testpur"}
    assert client.post("/patients", headers=auth_headers(asha), json=data).status_code == 422
    r = client.post("/patients", headers=auth_headers(asha), json={**data, "phc_id": phc.id})
    assert r.status_code == 201, r.text
