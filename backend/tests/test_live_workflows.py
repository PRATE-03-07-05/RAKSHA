"""LIVE upgrade: credential issuance, password rotation, privacy, recorded staffing."""
from datetime import date
from app.models import User, Role, Patient, Notification
from app.security import verify_password
from .conftest import auth_headers, make_user, seed_facilities, make_patient
from .test_asha_registration_referral import setup_workers


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_automatic_portal_credentials_and_password_rotation(client, db):
    phc, _, _, asha, staff, doctor = setup_workers(db)
    p = client.post('/patients', headers=auth_headers(asha), json={"name":"New portal patient", "age":38,"gender":"OTHER","village":"Testpur","phc_id":phc.id,"create_portal":True})
    assert p.status_code == 201, p.text
    record = p.json(); creds = record['credentials']; assert record['portal_active']
    account = db.query(User).filter_by(email=creds['email']).one()
    assert account.password_hash != creds['temporary_password'] and verify_password(creds['temporary_password'], account.password_hash)
    assert account.must_change_password
    for actor in (asha, staff, doctor):
        rows = client.get('/patients?q=New portal patient', headers=auth_headers(actor)).json()['items']
        assert rows[0]['id']==record['id'] and rows[0]['credentials'] is None
    login = client.post('/auth/login', json={'email':creds['email'],'password':creds['temporary_password']})
    assert login.status_code==200, login.text
    token = bearer(login.json()['access_token'])
    assert client.get('/patients',headers=token).status_code==403
    assert client.patch('/auth/account',headers=token,json={'current_password':'wrong','new_password':'NewPassword123!'}).status_code==403
    changed=client.patch('/auth/account',headers=token,json={'current_password':creds['temporary_password'],'new_password':'NewPassword123!','email':'patient.changed@raksha.demo','phone':'9990009990','address':'Updated address'})
    assert changed.status_code==200, changed.text
    assert not changed.json()['user']['must_change_password']
    assert client.get('/patients',headers=token).status_code==401
    current=bearer(changed.json()['access_token'])
    own=client.get('/patients',headers=current).json()['items']
    assert len(own)==1 and own[0]['id']==record['id'] and own[0]['address']=='Updated address'
    assert client.post('/auth/login',json={'email':'patient.changed@raksha.demo','password':'NewPassword123!'}).status_code==200
    assert client.post('/auth/login',json={'email':creds['email'],'password':creds['temporary_password']}).status_code==401
    assert client.post(f"/patients/{record['id']}/portal-account",headers=auth_headers(asha)).status_code==409


def test_staffing_warnings_and_admin_management(client, db):
    phc,chc,dh,asha,staff,doctor=setup_workers(db)
    admin=make_user(db,Role.DISTRICT_ADMIN,name='District officer')
    patient=make_patient(db,asha_id=asha.id,phc_id=phc.id)
    headers=auth_headers(asha)
    check=client.post(f'/facilities/{chc.id}/staffing-check?priority=EMERGENCY',headers=headers)
    assert check.status_code==200, check.text
    assert check.json()['doctors_on_duty']==0
    assert client.post(f'/facilities/{chc.id}/staffing-check?priority=EMERGENCY',headers=headers).status_code==200
    notices=client.get('/notifications',headers=auth_headers(admin)).json()
    assert len([n for n in notices if n['title'].startswith('Staffing alert')])==1
    receiving=make_user(db,Role.CHC_DOCTOR,facility_id=chc.id)
    assert client.post(f'/facilities/{chc.id}/staffing-check',headers=headers).json()['doctors_on_duty']==1
    assert client.patch(f'/admin/users/{receiving.id}',headers=auth_headers(admin),json={'on_duty':False}).status_code==200
    assert client.post(f'/facilities/{chc.id}/staffing-check',headers=headers).json()['doctors_on_duty']==0
    referral=client.post('/referrals',headers=headers,json={'patient_id':patient.id,'from_facility_id':phc.id,'to_facility_id':chc.id,'reason':'Urgent clinical assessment','priority':'EMERGENCY','expected_date':date.today().isoformat()})
    assert referral.status_code==201, referral.text
    assert referral.json()['status']=='SENT'
    assert client.post(f'/patients/{patient.id}/archive?archived=true',headers=headers).status_code==403
    archived=client.post(f'/patients/{patient.id}/archive?archived=true',headers=auth_headers(admin))
    assert archived.status_code==200 and archived.json()['archived']
    restored=client.post(f'/patients/{patient.id}/archive?archived=false',headers=auth_headers(admin))
    assert restored.status_code==200 and not restored.json()['archived']
