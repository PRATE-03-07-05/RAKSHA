"""Closed-loop referral lifecycle.

State machine:
    CREATED → SENT → ACKNOWLEDGED → ACCEPTED → ARRIVED →
    IN_CONSULTATION → TREATMENT → COMPLETED  (+ scheduled FOLLOW-UP)
    CANCELLED is reachable from pre-arrival states.

Every transition appends an immutable ReferralEvent and is audited.
Invalid transitions → 409. Unauthorized actors → 403.
"""
from datetime import date, datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..database import transaction_lock
from ..models import (Facility, Patient, Priority, Referral, ReferralEvent, ReferralStatus,
                      Role, User)
from ..schemas import FollowUpCreate, ReferralCreate
from .followups import schedule
from .notifications import notify
from .patients import can_view

FIELD = {Role.ASHA, Role.ANM, Role.PHC_STAFF}
CLINICAL = {Role.PHC_DOCTOR, Role.CHC_DOCTOR, Role.SPECIALIST}

ALLOWED_TRANSITIONS: dict[ReferralStatus, list[ReferralStatus]] = {
    ReferralStatus.CREATED: [ReferralStatus.SENT, ReferralStatus.CANCELLED],
    ReferralStatus.SENT: [ReferralStatus.ACKNOWLEDGED, ReferralStatus.CANCELLED],
    ReferralStatus.ACKNOWLEDGED: [ReferralStatus.ACCEPTED, ReferralStatus.CANCELLED],
    ReferralStatus.ACCEPTED: [ReferralStatus.ARRIVED, ReferralStatus.CANCELLED],
    ReferralStatus.ARRIVED: [ReferralStatus.IN_CONSULTATION],
    ReferralStatus.IN_CONSULTATION: [ReferralStatus.TREATMENT],
    ReferralStatus.TREATMENT: [ReferralStatus.COMPLETED],
    ReferralStatus.COMPLETED: [],
    ReferralStatus.CANCELLED: [],
}

# Which roles may perform each incoming transition (capability gate).
# Loop closure (COMPLETED) is a participant capability — the outcome flows
# back to the originator — but the destination-facility scope check below
# still decides who may actually record it.
_TRANSITION_ROLES: dict[ReferralStatus, set[Role]] = {
    ReferralStatus.SENT: FIELD | CLINICAL,
    ReferralStatus.ACKNOWLEDGED: {Role.PHC_STAFF} | CLINICAL,
    ReferralStatus.ACCEPTED: CLINICAL,
    ReferralStatus.ARRIVED: FIELD | CLINICAL,
    ReferralStatus.IN_CONSULTATION: CLINICAL,
    ReferralStatus.TREATMENT: CLINICAL,
    ReferralStatus.COMPLETED: FIELD | CLINICAL,
    ReferralStatus.CANCELLED: FIELD | CLINICAL | {Role.DISTRICT_ADMIN},
}


def next_statuses(current: ReferralStatus) -> list[ReferralStatus]:
    return ALLOWED_TRANSITIONS.get(current, [])


def is_overdue(referral: Referral, today: date | None = None) -> bool:
    if referral.status in (ReferralStatus.COMPLETED, ReferralStatus.CANCELLED):
        return False
    if referral.expected_date is None:
        return False  # no SLA date set — never mark overdue
    exp = referral.expected_date
    return exp < (today or date.today())


def _authorize_role(user: User, target: ReferralStatus) -> None:
    """Capability gate: can this role EVER perform this transition kind?

    Checked before the state machine so an unauthorized actor receives 403
    even when the referral's current state would also reject the transition
    (which is a 409 for authorized actors)."""
    if user.role not in _TRANSITION_ROLES.get(target, set()):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"Role {user.role.value} cannot move a referral to {target.value}")


def _authorize_scope(user: User, referral: Referral, target: ReferralStatus) -> None:
    """Facility/actor scoping: may this specific user act on THIS referral?"""
    at_destination = user.facility_id and user.facility_id == referral.to_facility_id
    at_source = user.facility_id and user.facility_id == referral.from_facility_id
    is_creator = user.id == referral.created_by_id

    if target == ReferralStatus.CANCELLED:
        if not (is_creator or at_source or user.role == Role.DISTRICT_ADMIN):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the creator, source facility or admin can cancel")
        return
    if target == ReferralStatus.ACKNOWLEDGED:
        # Acknowledgement must come from the receiving facility.
        if not at_destination:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Acknowledgement requires the receiving facility")
    elif target in (ReferralStatus.ACCEPTED, ReferralStatus.IN_CONSULTATION,
                    ReferralStatus.TREATMENT, ReferralStatus.COMPLETED):
        if not at_destination:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Only staff of the receiving facility can perform this step")
    if target == ReferralStatus.ARRIVED:
        # Destination staff confirm — or the patient's ASHA/ANM confirms from the field.
        field_confirm = user.role in (Role.ASHA, Role.ANM) and (is_creator or at_source)
        if not (at_destination or field_confirm):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Arrival must be confirmed by the destination facility or the referring field worker")
    if target == ReferralStatus.SENT and not (is_creator or at_source):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the referring side can dispatch")


def apply_transition(
    db: Session,
    user: User,
    referral: Referral,
    target: ReferralStatus,
    notes: str | None = None,
    outcome: str | None = None,
    outcome_notes: str | None = None,
) -> Referral:
    """Validate + apply one transition, append event, audit, notify.

    Enforcement order (RAKSHA contract):
      1. role capability        -> 403 (unauthorized actor, any state)
      2. state-machine validity -> 409 (authorized actor, invalid transition)
      3. facility/actor scope   -> 403 (right role, wrong facility/referral)
      4. outcome requirement    -> 422 (closing the loop needs an outcome)
    """
    _authorize_role(user, target)
    if target not in ALLOWED_TRANSITIONS.get(referral.status, []):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Invalid transition {referral.status.value} → {target.value}. "
            f"Allowed: {[s.value for s in next_statuses(referral.status)]}",
        )
    _authorize_scope(user, referral, target)

    if target == ReferralStatus.COMPLETED and not outcome:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "An outcome (e.g. TREATED_AND_DISCHARGED) is required to complete a referral")

    previous = referral.status
    referral.status = target
    referral.version += 1
    if target == ReferralStatus.COMPLETED:
        referral.completed_at = datetime.now(timezone.utc)
        referral.outcome = outcome
        referral.outcome_notes = outcome_notes

    event = ReferralEvent(
        referral_id=referral.id,
        from_status=previous.value,
        to_status=target.value,
        actor_id=user.id,
        actor_role=user.role.value,
        facility_id=user.facility_id,
        notes=notes,
    )
    db.add(event)
    log_action(db, user, AuditAction.REFERRAL_TRANSITION, "referral", referral.id,
               patient_id=referral.patient_id,
               detail={"from": previous.value, "to": target.value, "notes": notes})

    _notify_transition(db, user, referral, previous, target)
    db.flush()
    return referral


def _notify_transition(db: Session, actor: User, referral: Referral,
                       previous: ReferralStatus, target: ReferralStatus) -> None:
    """Closed-loop messaging: both ends of the referral always hear the outcome."""
    p = db.get(Patient, referral.patient_id)
    if p and p.user_id and not p.archived:
        account = db.get(User, p.user_id)
        if account and account.is_active:
            notify(db, p.user_id, "success" if target == ReferralStatus.COMPLETED else "info",
                   f"Care update · {referral.code}", f"Referral status: {target.value.replace('_', ' ').lower()}.",
                   patient_id=p.id, ref_kind="referral", ref_id=referral.id, link="/app/referrals", actor=actor)
    if target == ReferralStatus.ACKNOWLEDGED:
        notify(db, referral.created_by_id, "info",
               f"Referral {referral.code} acknowledged",
               "The receiving facility has acknowledged the referral.",
               ref_kind="referral", ref_id=referral.id, link=f"/app/referrals/{referral.id}")
    elif target == ReferralStatus.ARRIVED:
        notify(db, referral.created_by_id, "success",
               f"Patient arrived — {referral.code}",
               "The referred patient has reached the destination facility.",
               ref_kind="referral", ref_id=referral.id, link=f"/app/referrals/{referral.id}")
    elif target == ReferralStatus.COMPLETED:
        notify(db, referral.created_by_id, "success",
               f"Referral loop closed — {referral.code}",
               f"Outcome recorded: {(referral.outcome or 'completed').replace('_', ' ').lower()}.",
               ref_kind="referral", ref_id=referral.id, link=f"/app/referrals/{referral.id}")
    elif target == ReferralStatus.CANCELLED:
        notify(db, referral.created_by_id, "warning",
               f"Referral {referral.code} cancelled",
               f"Cancelled by {actor.name}.",
               ref_kind="referral", ref_id=referral.id, link=f"/app/referrals/{referral.id}")


def generate_code(db: Session) -> str:
    transaction_lock(db, 52002)
    count = db.query(Referral).count()
    for _attempt in range(1, 50):
        n = count + _attempt
        candidate = f"REF-{date.today().year}-{n:05d}"
        exists = db.execute(select(Referral.id).where(Referral.code == candidate)).first()
        if not exists:
            return candidate
    import uuid as _uuid
    return f"REF-{date.today().year}-{_uuid.uuid4().hex[:5].upper()}"


def dispatch(db: Session, user: User, body: ReferralCreate, *, record_id: str | None = None) -> Referral:
    patient = db.get(Patient, body.patient_id)
    if patient is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found")
    if not can_view(user, patient):
        raise HTTPException(403, "Patient record access denied")
    assigned_field_worker = (user.role in (Role.ASHA, Role.ANM) and patient.asha_id == user.id
                             and patient.phc_id == body.from_facility_id)
    if user.facility_id != body.from_facility_id and not assigned_field_worker:
        raise HTTPException(403, "Only staff of the source facility can dispatch a referral")
    if body.submission_id:
        record_id = str(body.submission_id)
        transaction_lock(db, f"referral:{record_id}")
        saved = db.get(Referral, record_id)
        if saved is not None:
            if saved.created_by_id != user.id or saved.patient_id != body.patient_id:
                raise HTTPException(409, "This submission ID belongs to another referral")
            return saved
    for fid, label in ((body.from_facility_id, "Source"), (body.to_facility_id, "Destination")):
        if db.get(Facility, fid) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} facility not found")
    if body.from_facility_id == body.to_facility_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Source and destination must differ")

    r = Referral(
        id=record_id,
        code=generate_code(db),
        patient_id=patient.id,
        from_facility_id=body.from_facility_id,
        to_facility_id=body.to_facility_id,
        created_by_id=user.id,
        reason=body.reason,
        priority=Priority(body.priority.upper()) if isinstance(body.priority, str) else body.priority,
        status=ReferralStatus.SENT,
        clinical_summary=body.clinical_summary,
        vitals_snapshot=body.vitals_snapshot,
        expected_date=body.expected_date,
    )
    db.add(r)
    db.flush()
    for frm, to, note in ((None, ReferralStatus.CREATED, "Referral created"),
                          (ReferralStatus.CREATED, ReferralStatus.SENT, "Referral dispatched to destination")):
        db.add(ReferralEvent(referral_id=r.id, from_status=frm.value if frm else None, to_status=to.value,
                             actor_id=user.id, actor_role=user.role.value,
                             facility_id=user.facility_id or body.from_facility_id, notes=note))
    log_action(db, user, AuditAction.REFERRAL_CREATE, "referral", r.id, patient_id=patient.id,
               detail={"code": r.code, "to": body.to_facility_id, "priority": body.priority})

    if patient.user_id and not patient.archived:
        account = db.get(User, patient.user_id)
        if account and account.is_active:
            notify(db, patient.user_id, "info", f"New referral · {r.code}", "A referral has been dispatched. Track the status in your patient portal.",
                   patient_id=patient.id, ref_kind="referral", ref_id=r.id, link="/app/referrals", actor=user)
    # Notify every active user at the receiving facility — no silent truncation.
    dest_users = db.execute(select(User).where(User.facility_id == body.to_facility_id,
                                               User.is_active.is_(True))).scalars().all()
    for u in dest_users:
        notify(db, u.id, "warning" if body.priority in ("URGENT", "EMERGENCY") else "info",
               f"Incoming referral {r.code} — {body.priority}",
               f"{patient.name} referred from {body.from_facility_id}. Reason: {body.reason}",
               patient_id=patient.id, ref_kind="referral", ref_id=r.id,
               link=f"/app/referrals/{r.id}", sms=body.priority == "EMERGENCY", actor=user)
    from .staffing import alert
    alert(db, user, db.get(Facility, body.to_facility_id), r.priority.value, referral=r)
    if patient.asha_id and patient.asha_id != user.id:
        notify(db, patient.asha_id, "info", f"Referral {r.code} created",
               f"{patient.name} referred — you will be updated at every step.",
               patient_id=patient.id, ref_kind="referral", ref_id=r.id,
               link=f"/app/referrals/{r.id}", actor=user)
    if body.follow_up_date:
        schedule(db, user, patient, FollowUpCreate(
            referral_id=r.id, scheduled_date=body.follow_up_date,
            notes="Post-referral follow-up",
        ))
    return r
