"""Shared online and offline writes for append-only observations."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..models import Patient, User, Visit, VitalObservation
from ..schemas import VisitCreate, VitalCreate


def record_visit(db: Session, user: User, patient: Patient, body: VisitCreate, *,
                 record_id: str | None = None, captured_at: datetime | None = None) -> Visit:
    visit = Visit(id=record_id, patient_id=patient.id, worker_id=user.id,
                  facility_id=body.facility_id or user.facility_id, location=body.location,
                  symptoms=body.symptoms, complaint=body.complaint, observations=body.observations,
                  notes=body.notes, source="SYNCED" if captured_at else "FIELD",
                  created_at=captured_at or datetime.now(timezone.utc))
    db.add(visit)
    db.flush()
    log_action(db, user, AuditAction.VISIT_CREATE, "visit", visit.id, patient_id=patient.id)
    return visit


def record_vitals(db: Session, user: User, patient: Patient, body: VitalCreate, *,
                  record_id: str | None = None, captured_at: datetime | None = None) -> VitalObservation:
    values = body.model_dump(exclude={"facility_id", "recorded_at", "device"})
    if all(value is None for value in values.values()):
        raise HTTPException(422, "At least one vital measurement is required")
    vital = VitalObservation(id=record_id, patient_id=patient.id, recorded_by_id=user.id,
                             facility_id=body.facility_id or user.facility_id, **values,
                             device=body.device, recorded_at=body.recorded_at or captured_at or datetime.now(timezone.utc),
                             source="SYNCED" if captured_at else "MANUAL")
    db.add(vital)
    db.flush()
    log_action(db, user, AuditAction.VITALS_CREATE, "vital", vital.id, patient_id=patient.id,
               detail={"spo2": vital.spo2, "temp": vital.temperature})
    return vital
