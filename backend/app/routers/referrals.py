"""Closed-loop referral APIs — the heart of RAKSHA.

Lifecycle: CREATED → SENT → ACKNOWLEDGED → ACCEPTED → ARRIVED →
IN_CONSULTATION → TREATMENT → COMPLETED (+ follow-up), CANCELLED early.

Who created it, why, where to, current status, acknowledgements, arrival,
treatment and outcome are all answerable from this resource + its history.
"""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (Patient, Referral,
                      ReferralEvent, ReferralStatus, Role, User)
from ..schemas import (FollowUpCreate, FollowUpOut, Page, ReferralCreate,
                       ReferralDetail, ReferralEventOut, ReferralOut,
                       ReferralTransition)
from ..security import CLINICAL, FIELD_WORKERS, CurrentUser, require_roles
from ..services import referrals as svc
from ..services.followups import schedule
from .patients import assert_can_view, get_patient_or_404

router = APIRouter(prefix="/referrals", tags=["referrals"])
DB = Annotated[Session, Depends(get_db)]
CREATORS = (*FIELD_WORKERS, *CLINICAL)


def _events(db: Session, r: Referral) -> list[ReferralEventOut]:
    outs: list[ReferralEventOut] = []
    for e in r.events:
        eo = ReferralEventOut.model_validate(e)
        actor = db.get(User, e.actor_id) if e.actor_id else None
        eo.actor_name = actor.name if actor else None
        outs.append(eo)
    return outs


def _links(db: Session, r: Referral, out):
    parent = db.get(Referral, r.parent_referral_id) if r.parent_referral_id else None
    child = db.scalar(select(Referral).where(Referral.parent_referral_id == r.id))
    if parent:
        out.parent_referral_code = parent.code
    if child:
        out.onward_referral_id = child.id
        out.onward_referral_code = child.code


def _out(db: Session, r: Referral) -> ReferralOut:
    out = ReferralOut.model_validate(r)
    _links(db, r, out)
    out.overdue = svc.is_overdue(r)
    creator = db.get(User, r.created_by_id) if r.created_by_id else None
    out.created_by_name = creator.name if creator else None
    out.created_by_role = creator.role.value if creator else None
    return out


def _detail(db: Session, r: Referral) -> ReferralDetail:
    d = ReferralDetail.model_validate(r)
    _links(db, r, d)
    d.overdue = svc.is_overdue(r)
    creator = db.get(User, r.created_by_id) if r.created_by_id else None
    d.created_by_name = creator.name if creator else None
    d.created_by_role = creator.role.value if creator else None
    d.events = _events(db, r)
    return d


def _assert_visible(user: User, r: Referral, db: Session) -> None:
    if user.role == Role.DISTRICT_ADMIN:
        return
    if r.created_by_id == user.id or user.facility_id in (r.from_facility_id, r.to_facility_id):
        return
    if user.role in (Role.PATIENT, Role.ASHA, Role.ANM):
        p = db.get(Patient, r.patient_id)
        if p and ((user.role == Role.PATIENT and p.user_id == user.id and not p.archived)
                  or (user.role in (Role.ASHA, Role.ANM) and p.asha_id == user.id and p.consent_granted)):
            return
    raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not a participant of this referral")


@router.post("", response_model=ReferralDetail, status_code=status.HTTP_201_CREATED,
             summary="Create a referral (starts as SENT with full audit trail)",
             dependencies=[Depends(require_roles(*CREATORS))])
def create_referral(body: ReferralCreate, user: CurrentUser, db: DB):
    r = svc.dispatch(db, user, body)
    db.commit()
    return _detail(db, r)


@router.get("", response_model=Page[ReferralOut], summary="List referrals (role/facility scoped)")
def list_referrals(
    user: CurrentUser, db: DB,
    status_filter: str | None = Query(None, alias="status"),
    direction: str = Query("all", pattern="^(incoming|outgoing|all)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    q = select(Referral)
    if user.role == Role.DISTRICT_ADMIN:
        pass
    elif user.role == Role.PATIENT:
        own = select(Patient.id).where(Patient.user_id == user.id, Patient.archived.is_(False))
        q = q.where(Referral.patient_id.in_(own))
    elif user.role in (Role.ASHA, Role.ANM):
        q = q.where((Referral.created_by_id == user.id) | (Referral.from_facility_id == user.facility_id)
                    | (Referral.to_facility_id == user.facility_id)
                    | Referral.patient_id.in_(select(Patient.id).where(Patient.asha_id == user.id, Patient.consent_granted.is_(True))))
    else:
        conds = []
        if direction in ("incoming", "all") and user.facility_id:
            conds.append(Referral.to_facility_id == user.facility_id)
        if direction in ("outgoing", "all") and user.facility_id:
            conds.append(Referral.from_facility_id == user.facility_id)
        conds.append(Referral.created_by_id == user.id)
        from sqlalchemy import or_
        q = q.where(or_(*conds))

    if status_filter:
        try:
            q = q.where(Referral.status == ReferralStatus(status_filter.upper()))
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                f"Unknown status '{status_filter}'")

    rows = list(db.execute(q.order_by(Referral.created_at.desc()).offset(offset).limit(limit)).scalars().all())
    # Efficient scoped total without loading all rows into memory:
    from sqlalchemy import func as _func
    # Re-apply the same scoping filters for an accurate total (cheap count query).
    # For simplicity and correctness, count the filtered query via subquery:
    total = db.execute(select(_func.count()).select_from(q.subquery())).scalar() or 0
    page = rows
    return Page(items=[_out(db, r) for r in page], total=total, limit=limit, offset=offset)


@router.get("/meta/flow", summary="Referral state machine (for UI rendering)")
def flow(_: CurrentUser):
    return {
        "flow": [s.value for s in (ReferralStatus.CREATED, ReferralStatus.SENT, ReferralStatus.ACKNOWLEDGED,
                                   ReferralStatus.ACCEPTED, ReferralStatus.ARRIVED,
                                   ReferralStatus.IN_CONSULTATION, ReferralStatus.TREATMENT,
                                   ReferralStatus.COMPLETED)],
        "terminal": [ReferralStatus.CANCELLED.value],
        "today": date.today().isoformat(),
    }


@router.get("/{referral_id}", response_model=ReferralDetail, summary="Referral with full event history")
def get_referral(referral_id: str, user: CurrentUser, db: DB):
    r = db.get(Referral, referral_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral not found")
    _assert_visible(user, r, db)
    return _detail(db, r)


@router.get("/{referral_id}/history", response_model=list[ReferralEventOut],
            summary="Immutable status-transition history")
def referral_history(referral_id: str, user: CurrentUser, db: DB):
    r = db.get(Referral, referral_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral not found")
    _assert_visible(user, r, db)
    return _events(db, r)


@router.post("/{referral_id}/transition", response_model=ReferralDetail,
             summary="Advance the referral lifecycle (validated + authorized)")
def transition(referral_id: str, body: ReferralTransition, user: CurrentUser, db: DB):
    # Row-level lock prevents concurrent transitions from both succeeding
    # (lost-update on status/version).
    try:
        r = db.get(Referral, referral_id, with_for_update=True)
    except TypeError:
        r = db.get(Referral, referral_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral not found")
    try:
        target = ReferralStatus(body.target.upper())
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unknown status '{body.target}'")
    if target == ReferralStatus.COMPLETED and body.outcome == "REFERRED_ONWARD" and user.role in svc.CLINICAL and user.facility_id == r.to_facility_id:
        if not db.scalar(select(Referral.id).where(Referral.parent_referral_id == r.id)):
            # Keep invalid-transition precedence for other states.
            if r.status == ReferralStatus.TREATMENT:
                raise HTTPException(422, "Use Complete & refer onward to create the receiving referral first")
    svc.apply_transition(db, user, r, target, notes=body.notes,
                         outcome=body.outcome, outcome_notes=body.outcome_notes)
    db.commit()
    db.refresh(r)
    return _detail(db, r)


@router.post("/{referral_id}/onward", response_model=ReferralDetail,
             status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_roles(*svc.CLINICAL))])
def refer_onward(referral_id: str, body: ReferralCreate, user: CurrentUser, db: DB):
    from ..models import Facility
    parent = db.get(Referral, referral_id, with_for_update=True)
    if parent is None:
        raise HTTPException(404, "Referral not found")
    if user.facility_id != parent.to_facility_id or body.from_facility_id != parent.to_facility_id or body.patient_id != parent.patient_id:
        raise HTTPException(403, "Only a receiving clinician may refer this patient onward")
    patient = db.get(Patient, parent.patient_id)
    if not patient or patient.archived or not svc.can_view(user, patient):
        raise HTTPException(403, "Patient record access denied")
    if parent.status == ReferralStatus.CANCELLED:
        raise HTTPException(409, "Cancelled referrals cannot be escalated")
    dest = db.get(Facility, body.to_facility_id)
    if not dest or not dest.is_active:
        raise HTTPException(422, "Choose an active receiving facility")
    existing = db.scalar(select(Referral).where(Referral.parent_referral_id == parent.id))
    if existing:
        if existing.to_facility_id != body.to_facility_id:
            raise HTTPException(409, "An onward referral already exists; open that referral")
        return _detail(db, existing)
    # The existing dispatch service retains validation, notifications, audit and follow-ups.
    # A fresh server-generated ID avoids collision with a previously submitted unrelated referral.
    child = svc.dispatch(db, user, body.model_copy(update={"submission_id": None}))
    child.parent_referral_id = parent.id
    if parent.status == ReferralStatus.TREATMENT:
        svc.apply_transition(db, user, parent, ReferralStatus.COMPLETED,
                             outcome="REFERRED_ONWARD", outcome_notes=f"{child.code}: {body.reason}")
    db.commit()
    return _detail(db, child)


@router.post("/{referral_id}/followup", response_model=FollowUpOut,
             status_code=status.HTTP_201_CREATED, summary="Schedule follow-up against a referral",
             dependencies=[Depends(require_roles(*CREATORS, Role.DISTRICT_ADMIN))])
def schedule_followup(referral_id: str, body: FollowUpCreate, user: CurrentUser, db: DB):
    r = db.get(Referral, referral_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Referral not found")
    _assert_visible(user, r, db)
    if body.referral_id and body.referral_id != referral_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Body referral_id must match URL referral id")
    patient = get_patient_or_404(db, r.patient_id)
    assert_can_view(user, patient)
    f = schedule(db, user, patient, body.model_copy(update={
        "referral_id": r.id, "notes": body.notes or "Post-referral review",
    }))
    db.commit()
    db.refresh(f)
    return f
