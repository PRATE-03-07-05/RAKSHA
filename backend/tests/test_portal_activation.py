from datetime import datetime, timedelta, timezone
from hashlib import sha256
from app.models import Role, User
from .conftest import auth_headers, make_user, make_patient, seed_facilities


def test_assisted_activation_and_patient_scope(client, db):
    phc, _, _ = seed_facilities(db)
    asha = make_user(db, Role.ASHA, 'Assigned ASHA', phc.id)
    other = make_user(db, Role.ASHA, 'Other ASHA', phc.id)
    doctor = make_user(db, Role.PHC_DOCTOR, 'Doctor', phc.id)
    p = make_patient(db, asha_id=asha.id, phc_id=phc.id)
    other_p = make_patient(db, asha_id=other.id, phc_id=phc.id, name='Other Patient')
    path = f'/patients/{p.id}/portal-invite'
    assert client.post(path, headers=auth_headers(other)).status_code == 403
    assert client.post(path, headers=auth_headers(doctor)).status_code == 403
    assert client.post(path).status_code == 401
    issued = client.post(path, headers=auth_headers(asha))
    assert issued.status_code == 200, issued.text
    first = issued.json()['code']
    assert issued.headers['cache-control'] == 'no-store'
    db.refresh(p)
    assert p.portal_invite_hash == sha256(first.encode()).hexdigest()
    assert p.user_id is None
    profile = client.get(f'/patients/{p.id}', headers=auth_headers(asha)).json()
    assert 'portal_invite_hash' not in profile and not profile['portal_active']
    second = client.post(path, headers=auth_headers(asha)).json()['code']
    assert first != second
    def activate(code):
        return client.post('/auth/activate-patient', json={'patient_id':p.rak_id, 'code':code, 'password':'private-pass123'})
    assert activate(first).status_code == 400
    assert activate('invalid-code-12345678').status_code == 400
    ok = activate(second)
    assert ok.status_code == 201, ok.text
    assert activate(second).status_code == 400
    assert client.post(path, headers=auth_headers(asha)).status_code == 409
    db.refresh(p)
    assert p.user_id and p.portal_invite_hash is None
    linked = db.get(User, p.user_id)
    assert linked.role == Role.PATIENT and linked.facility_id is None
    assert linked.password_hash != 'private-pass123'
    assert client.post('/auth/login', json={'patient_id':p.rak_id, 'password':'wrongpass'}).status_code == 401
    logged = client.post('/auth/login', json={'patient_id':p.rak_id.lower(), 'password':'private-pass123'})
    assert logged.status_code == 200, logged.text
    headers = {'Authorization':f"Bearer {logged.json()['access_token']}"}
    own = client.get('/patients', headers=headers).json()['items']
    assert [x['id'] for x in own] == [p.id]
    assert own[0]['portal_active']
    assert client.get(f'/patients/{other_p.id}', headers=headers).status_code == 403
    assert client.post(path, headers=headers).status_code == 403


def test_expired_invite_and_existing_account(client, db):
    phc, _, _ = seed_facilities(db)
    staff = make_user(db, Role.PHC_STAFF, 'PHC staff', phc.id)
    p = make_patient(db, phc_id=phc.id)
    path = f'/patients/{p.id}/portal-invite'
    code = client.post(path, headers=auth_headers(staff)).json()['code']
    db.refresh(p)
    p.portal_invite_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    assert client.post('/auth/activate-patient', json={'patient_id':p.rak_id,'code':code,'password':'private-pass123'}).status_code == 400
    existing = make_user(db, Role.PATIENT, 'Existing Patient', email='existing@test.raksha')
    p.user_id = existing.id
    db.commit()
    assert client.post(path, headers=auth_headers(staff)).status_code == 409
    assert client.post('/auth/login', json={'email':'existing@test.raksha','password':'testpass123'}).status_code == 200
    assert client.post('/auth/login', json={'patient_id':p.rak_id,'password':'testpass123'}).status_code == 200


def test_consent_required_and_facility_scope(client, db):
    phc, chc, _ = seed_facilities(db)
    staff = make_user(db, Role.PHC_STAFF, 'Other staff', chc.id)
    worker = make_user(db, Role.ANM, 'Assigned ANM', phc.id)
    p = make_patient(db, asha_id=worker.id, phc_id=phc.id)
    path = f'/patients/{p.id}/portal-invite'
    assert client.post(path, headers=auth_headers(staff)).status_code == 403
    p.consent_granted = False
    db.commit()
    assert client.post(path, headers=auth_headers(worker)).status_code == 403
