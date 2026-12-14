"""Final demo route, linked episodes and authorization regressions."""
from app.models import Role, Facility, FacilityType
from .conftest import auth_headers, make_patient, make_user, seed_facilities


def test_demo_chain_atomic_onward(client, db):
    phc, chc, dh = seed_facilities(db)
    sub = Facility(id='F-SUB', code='F-SUB', name='Sub-centre', facility_type=FacilityType.SUB_CENTER, village='Testpur', district='Pune')
    db.add(sub); db.commit()
    asha = make_user(db, Role.ASHA, facility_id=sub.id)
    phcd = make_user(db, Role.PHC_DOCTOR, facility_id=phc.id)
    chcd = make_user(db, Role.CHC_DOCTOR, facility_id=chc.id)
    specialist = make_user(db, Role.SPECIALIST, facility_id=dh.id)
    account = make_user(db, Role.PATIENT)
    stranger = make_user(db, Role.PATIENT, name='Other patient')
    patient = make_patient(db, asha_id=asha.id, phc_id=phc.id, user_id=account.id)
    def payload(src,dest):
        return dict(patient_id=patient.id, from_facility_id=src, to_facility_id=dest, reason='Further clinician evaluation', priority='EMERGENCY')
    def progress(rid, doctor):
        for state in ('ACKNOWLEDGED','ACCEPTED','ARRIVED','IN_CONSULTATION','TREATMENT'):
            res=client.post(f'/referrals/{rid}/transition',headers=auth_headers(doctor),json={'target':state})
            assert res.status_code==200,res.text
    root=client.post('/referrals',headers=auth_headers(asha),json=payload(sub.id,phc.id))
    assert root.status_code==201,root.text
    rid=root.json()['id']; progress(rid,phcd)
    path=f'/referrals/{rid}/onward'; body=payload(phc.id,chc.id)
    assert client.post(path,headers=auth_headers(asha),json=body).status_code==403
    assert client.post(path,headers=auth_headers(chcd),json=body).status_code==403
    assert client.post(f'/referrals/{rid}/transition',headers=auth_headers(phcd),json={'target':'COMPLETED','outcome':'REFERRED_ONWARD'}).status_code==422
    invalid=client.post(path,headers=auth_headers(phcd),json=payload(phc.id,phc.id))
    assert invalid.status_code==422
    assert client.get(f'/referrals/{rid}',headers=auth_headers(phcd)).json()['status']=='TREATMENT'
    child=client.post(path,headers=auth_headers(phcd),json=body)
    assert child.status_code==201,child.text
    cr=child.json(); cid=cr['id']; assert cr['parent_referral_id']==rid and cr['status']=='SENT'
    old=client.get(f'/referrals/{rid}',headers=auth_headers(phcd)).json()
    assert old['status']=='COMPLETED' and old['outcome']=='REFERRED_ONWARD' and old['onward_referral_id']==cid
    retry=client.post(path,headers=auth_headers(phcd),json=body)
    assert retry.status_code==201 and retry.json()['id']==cid
    assert client.post(path,headers=auth_headers(phcd),json=payload(phc.id,dh.id)).status_code==409
    progress(cid,chcd)
    closed=client.post(f'/referrals/{cid}/transition',headers=auth_headers(chcd),json={'target':'COMPLETED','outcome':'TREATED_AND_DISCHARGED'})
    assert closed.status_code==200,closed.text
    third=client.post(f'/referrals/{cid}/onward',headers=auth_headers(chcd),json=payload(chc.id,dh.id))
    assert third.status_code==201,third.text
    tid=third.json()['id']; assert third.json()['parent_referral_id']==cid
    assert client.get(f'/referrals/{cid}',headers=auth_headers(chcd)).json()['outcome']=='TREATED_AND_DISCHARGED'
    for actor in (account,asha):
        data=client.get('/referrals',headers=auth_headers(actor)).json()['items']
        assert {rid,cid,tid} <= {r['id'] for r in data}
    assert client.get(f'/referrals/{tid}',headers=auth_headers(stranger)).status_code==403
    assert client.get(f'/referrals/{tid}',headers=auth_headers(specialist)).json()['status']=='SENT'
    directory=client.get('/facilities',headers=auth_headers(asha)).json()
    assert next(f for f in directory if f['id']==phc.id)['clinicians'][0]['name']==phcd.name
