"""Authentication: login + current user. JWT bearer everywhere else."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..database import get_db
from ..models import Patient, Role, User
from ..schemas import AccountUpdate, LoginRequest, PortalActivationRequest, TokenResponse, UserOut
from ..security import create_access_token, get_current_user, verify_password, hash_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse,
             summary="Exchange email + password for a JWT bearer token")
def login(body: LoginRequest, request: Request, db: Annotated[Session, Depends(get_db)]):
    identifier = body.email.lower() if body.email else body.patient_id.strip().upper()
    if body.email:
        user = db.execute(select(User).where(User.email == identifier)).scalar_one_or_none()
    else:
        user = db.execute(select(User).join(Patient, Patient.user_id == User.id).where(
            Patient.rak_id == identifier, User.role == Role.PATIENT)).scalar_one_or_none()
    ip = request.client.host if request.client else None

    # Generic message for all failures (bad email, bad password, disabled)
    # to avoid an account-validity oracle. Details go to audit log only.
    if user is None or not verify_password(body.password, user.password_hash) or not user.is_active:
        log_action(db, None, AuditAction.LOGIN_FAILED, "user", None,
                   detail={"identifier": identifier}, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    token = create_access_token(user.id, user.role.value, user.session_version)
    log_action(db, user, AuditAction.LOGIN, "user", user.id, ip=ip)
    db.commit()
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut, summary="Current authenticated user")
def me(user: Annotated[User, Depends(get_current_user)]):
    return user


@router.post("/activate-patient", status_code=201, summary="Activate a patient portal with a one-time code")
def activate_patient(body: PortalActivationRequest, db: Annotated[Session, Depends(get_db)]):
    from ..services.portal import activate
    activate(db, body)
    db.commit()
    return {"activated": True}


@router.patch("/account", response_model=TokenResponse)
def update_account(body: AccountUpdate, actor: Annotated[User, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    from ..database import transaction_lock
    user = db.get(User, actor.id, with_for_update=True)
    if user.role != Role.PATIENT:
        raise HTTPException(403, "Patient account settings only")
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(403, "Current password is incorrect")
    if user.must_change_password and not body.new_password:
        raise HTTPException(422, "Choose a new password first")
    if body.email and body.email.lower() != user.email:
        email = body.email.lower()
        transaction_lock(db, f"email:{email}")
        if db.scalar(select(User.id).where(User.email == email, User.id != user.id)):
            raise HTTPException(409, "Email already in use")
        user.email = email
    if body.new_password:
        if len(body.new_password.encode()) > 72 or verify_password(body.new_password, user.password_hash):
            raise HTTPException(422, "Choose a different password of at most 72 UTF-8 bytes")
        user.password_hash = hash_password(body.new_password)
        user.must_change_password = False
    p = db.scalar(select(Patient).where(Patient.user_id == user.id))
    if body.phone is not None:
        user.phone = body.phone
        if p: p.phone = body.phone
    if p and body.address is not None:
        p.address = body.address
    if p and (body.phone is not None or body.address is not None): p.version += 1
    user.session_version += 1
    log_action(db, user, "ACCOUNT_UPDATE", "user", user.id, detail={"fields": sorted(body.model_fields_set - {"current_password"})})
    db.commit()
    db.refresh(user)
    return TokenResponse(access_token=create_access_token(user.id, user.role.value, user.session_version), user=UserOut.model_validate(user))
