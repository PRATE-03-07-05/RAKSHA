"""Patient portal provisioning and legacy assisted activation."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..models import Patient, Role, User
from ..schemas import PortalActivationRequest, PortalInviteOut
from ..security import hash_password


def issue_invite(db: Session, actor: User, patient_id: str) -> PortalInviteOut:
    p = db.get(Patient, patient_id, with_for_update=True)
    if p is None:
        raise HTTPException(404, "Patient not found")
    permitted = (actor.role == Role.DISTRICT_ADMIN or
                 (actor.role in (Role.ASHA, Role.ANM) and p.asha_id == actor.id) or
                 (actor.role == Role.PHC_STAFF and actor.facility_id is not None and p.phc_id == actor.facility_id))
    if not permitted or not p.consent_granted or p.archived:
        raise HTTPException(403, "Only the assigned worker or PHC staff may issue an activation code with patient consent")
    if p.user_id is not None:
        raise HTTPException(409, "Patient portal already linked. Contact administrator for account recovery.")
    code = token_urlsafe(18)  # 144 random bits; safe to copy or write privately
    expires = datetime.now(timezone.utc) + timedelta(hours=24)
    p.portal_invite_hash = sha256(code.encode()).hexdigest()
    p.portal_invite_expires_at = expires
    log_action(db, actor, "PORTAL_INVITE_ISSUED", "patient", p.id, patient_id=p.id,
               detail={"expires_at": expires.isoformat()})
    return PortalInviteOut(patient_id=p.rak_id, code=code, expires_at=expires)


def activate(db: Session, body: PortalActivationRequest) -> None:
    p = db.execute(select(Patient).where(Patient.rak_id == body.patient_id.strip().upper()).with_for_update()).scalar_one_or_none()
    invalid = HTTPException(400, "Invalid or expired activation code. Ask your assigned worker for a new code.")
    if not p or p.archived or p.user_id is not None or not p.consent_granted or not p.portal_invite_hash or not p.portal_invite_expires_at:
        raise invalid
    expires = p.portal_invite_expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc) or not compare_digest(p.portal_invite_hash, sha256(body.code.strip().encode()).hexdigest()):
        raise invalid
    if len(body.password.encode('utf-8')) > 72:
        raise HTTPException(422, "Password must be at most 72 UTF-8 bytes")
    # A generated, non-deliverable internal login address is only a DB identifier.
    # The patient signs in with their public RAKSHA ID, not this address.
    account = User(email=f"patient-{uuid4().hex}@portal.raksha.invalid", name=p.name,
                   phone=p.phone, password_hash=hash_password(body.password), role=Role.PATIENT,
                   district=p.district, village=p.village, facility_id=None, is_active=True)
    db.add(account)
    db.flush()
    p.user_id = account.id
    p.portal_invite_hash = None
    p.portal_invite_expires_at = None
    log_action(db, account, AuditAction.USER_CREATE, "user", account.id, patient_id=p.id,
               detail={"role": "PATIENT", "method": "assisted_activation"})
    log_action(db, account, "PORTAL_ACTIVATED", "patient", p.id, patient_id=p.id)


def provision_account(db: Session, actor: User, patient_id: str, email: str | None = None):
    from ..schemas import PortalCredentials
    from ..database import transaction_lock
    p = db.get(Patient, patient_id, with_for_update=True)
    if not p:
        raise HTTPException(404, "Patient not found")
    permitted = actor.role == Role.DISTRICT_ADMIN or (actor.role in (Role.ASHA, Role.ANM) and p.asha_id == actor.id) or (actor.role == Role.PHC_STAFF and actor.facility_id and p.phc_id == actor.facility_id)
    if not permitted or not p.consent_granted or p.archived:
        raise HTTPException(403, "Patient consent and assigned registration authority required")
    if p.user_id:
        raise HTTPException(409, "Portal already exists. Ask district admin for account recovery.")
    email = (email or f"{p.rak_id.lower()}-{uuid4().hex[:8]}@raksha.demo").strip().lower()
    transaction_lock(db, f"email:{email}")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "This login email is already in use. Use another or leave it blank.")
    temporary = token_urlsafe(18)
    account = User(email=email, name=p.name, phone=p.phone, password_hash=hash_password(temporary), role=Role.PATIENT,
                   district=p.district, village=p.village, is_active=True, must_change_password=True)
    db.add(account)
    db.flush()
    p.user_id = account.id
    p.portal_invite_hash = None
    p.portal_invite_expires_at = None
    log_action(db, actor, AuditAction.USER_CREATE, "user", account.id, patient_id=p.id, detail={"method": "assisted_provisioning", "role": "PATIENT"})
    return PortalCredentials(email=email, temporary_password=temporary)
