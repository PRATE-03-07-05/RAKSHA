from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..models import FollowUp, Patient, Referral, User
from ..schemas import FollowUpCreate
from .notifications import notify


def schedule(db: Session, user: User, patient: Patient, body: FollowUpCreate,
             *, record_id: str | None = None) -> FollowUp:
    referral = db.get(Referral, body.referral_id) if body.referral_id else None
    if body.referral_id and referral is None:
        raise HTTPException(404, "Referral not found")
    if referral is not None and referral.patient_id != patient.id:
        raise HTTPException(422, "Referral belongs to a different patient")
    followup = FollowUp(id=record_id, patient_id=patient.id, referral_id=body.referral_id,
                        scheduled_date=body.scheduled_date, notes=body.notes,
                        assignee_role=body.assignee_role)
    db.add(followup)
    if referral is not None:
        referral.follow_up_date = body.scheduled_date
    db.flush()
    log_action(db, user, AuditAction.FOLLOWUP_CREATE, "followup", followup.id,
               patient_id=patient.id, detail={"date": body.scheduled_date.isoformat()})
    if patient.asha_id and patient.asha_id != user.id:
        notify(db, patient.asha_id, "info", f"Follow-up scheduled — {patient.name}",
               f"Due {body.scheduled_date.isoformat()}.",
               patient_id=patient.id, ref_kind="followup", ref_id=followup.id,
               link="/app/followups", actor=user)
    return followup
