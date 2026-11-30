"""Validate offline operations with the same rules as their online equivalents."""
import re

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..database import transaction_lock
from ..models import Assessment, Patient, Role, SyncOperation, SyncStatus, User
from ..schemas import (AssessmentOut, FollowUpCreate, PatientCreate, PatientUpdate,
                       ReferralCreate, SyncBatchIn, SyncOpIn, SyncOpOut, TriageRequest,
                       VisitCreate, VitalCreate)
from ..security import CLINICAL, FIELD_WORKERS
from .followups import schedule
from .observations import record_visit, record_vitals
from .patients import can_view, register, update_record
from .referrals import dispatch
from .triage import assess_with_fallback, patient_intake, persist


def _record_id(value):
    if isinstance(value, str) and re.fullmatch(r"[a-z]+-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value):
        return value.split("-", 1)[1]
    return value


def _apply_one(db: Session, user: User, op: SyncOpIn) -> dict:
    payload = dict(op.payload)
    for key in ("id", "patient_id", "referral_id"):
        if key in payload:
            payload[key] = _record_id(payload[key])
    record_id = payload.get("id")
    if record_id is not None and (not isinstance(record_id, str) or not 0 < len(record_id) <= 36):
        raise HTTPException(422, "Invalid record ID")
    if op.entity == "patient":
        allowed = (*FIELD_WORKERS, Role.DISTRICT_ADMIN) if op.operation == "create" else (
            *FIELD_WORKERS, *CLINICAL, Role.DISTRICT_ADMIN)
        if user.role not in allowed:
            raise HTTPException(403, "Role cannot write this patient record")
        if op.operation == "create":
            patient = register(db, user, PatientCreate.model_validate(payload),
                               record_id=record_id, captured_at=op.client_ts)
            log_action(db, user, AuditAction.PATIENT_CREATE, "patient", patient.id, patient_id=patient.id)
            return {"id": patient.id, "rak_id": patient.rak_id}
        patient = db.get(Patient, record_id, with_for_update=True) if record_id else None
        if patient is None:
            raise HTTPException(404, "Patient not found")
        if not can_view(user, patient):
            raise HTTPException(403, "Patient record access denied")
        body = PatientUpdate.model_validate(payload)
        if body.version != patient.version:
            return {"conflict": True, "server_version": patient.version,
                    "message": "Patient version has changed. Reload the record before making an update."}
        changes = update_record(patient, body)
        if changes:
            log_action(db, user, AuditAction.PATIENT_UPDATE, "patient", patient.id,
                       patient_id=patient.id, detail={"fields": sorted(changes)})
        return {"id": patient.id, "version": patient.version}

    if op.operation != "create" or user.role not in (*FIELD_WORKERS, *CLINICAL):
        raise HTTPException(403, "Role cannot perform this operation")
    patient_id = payload.get("patient_id")
    if not isinstance(patient_id, str) or not patient_id:
        raise HTTPException(422, "Patient ID is required")
    patient = db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    if not can_view(user, patient):
        raise HTTPException(403, "Patient record access denied")
    if op.entity == "visit":
        visit = record_visit(db, user, patient, VisitCreate.model_validate(payload),
                             record_id=record_id, captured_at=op.client_ts)
        return {"id": visit.id}
    if op.entity == "vital":
        vital = record_vitals(db, user, patient, VitalCreate.model_validate(payload),
                              record_id=record_id, captured_at=op.client_ts)
        return {"id": vital.id}
    if op.entity == "referral":
        return {"id": dispatch(db, user, ReferralCreate.model_validate(payload), record_id=record_id).id}
    if op.entity == "followup":
        followup = schedule(db, user, patient, FollowUpCreate.model_validate(payload), record_id=record_id)
        return {"id": followup.id}

    raw = payload.get("input") or payload.get("input_snapshot") or {}
    if not isinstance(raw, dict):
        raise HTTPException(422, "Invalid assessment inputs")
    intake = dict(raw)
    for canonical, alias in (("temperature", "temp"), ("heart_rate", "hr"), ("respiratory_rate", "rr"),
                             ("systolic", "sys"), ("diastolic", "dia"), ("severity_reported", "severity")):
        if canonical not in intake and alias in intake:
            intake[canonical] = intake[alias]
    intake["patient_id"] = patient.id
    if intake.get("age") in (None, ""):
        intake["age"] = patient.age
    body = patient_intake(db, user, TriageRequest.model_validate(intake))
    saved = None
    if body.submission_id:
        transaction_lock(db, f"assessment:{body.submission_id}")
        saved = db.get(Assessment, str(body.submission_id))
        if saved is not None and saved.patient_id != patient.id:
            raise HTTPException(409, "This submission ID belongs to another intake")
    if saved is None:
        result = assess_with_fallback(body)
        visit = record_visit(db, user, patient, body.visit, captured_at=op.client_ts) if body.visit is not None else None
        if body.vitals is not None:
            record_vitals(db, user, patient, body.vitals, captured_at=op.client_ts)
        saved = persist(db, user, body, result, visit_id=visit.id if visit else None, captured_at=op.client_ts)
    return {"id": saved.id, "level": saved.level.value,
            "mode": saved.decision_support.get("mode"),
            "assessment": AssessmentOut.model_validate(saved).model_dump(mode="json")}


def apply_batch(db: Session, user: User, batch: SyncBatchIn) -> tuple[list[SyncOpOut], int, int, int]:
    results: list[SyncOpOut] = []
    applied = conflicts = duplicates = 0

    # Serializes overlapping replay requests, including requests from two tabs.
    # Use one lock per batch to avoid opposite lock acquisition orders.
    transaction_lock(db, 52003)
    for op in batch.ops:
        row = db.get(SyncOperation, op.id)
        if row is not None:
            if row.user_id != user.id or (row.entity, row.operation, row.payload) != (op.entity, op.operation, op.payload):
                conflicts += 1
                results.append(SyncOpOut(id=op.id, entity=op.entity, operation=op.operation,
                                         status=SyncStatus.CONFLICT.value, created_at=op.client_ts,
                                         result={"error": "Operation ID belongs to a different submission"}))
                continue
            if row.status == SyncStatus.APPLIED:
                patient_id = _record_id(row.payload.get("patient_id"))
                if row.entity == "assessment" and patient_id:
                    patient = db.get(Patient, patient_id)
                    if patient is None or not can_view(user, patient):
                        duplicates += 1
                        results.append(SyncOpOut(id=row.id, entity=row.entity, operation=row.operation,
                                                 status=row.status.value, created_at=row.created_at))
                        continue
                duplicates += 1
                results.append(SyncOpOut.model_validate(row))
                continue
        else:
            row = SyncOperation(id=op.id, user_id=user.id, entity=op.entity,
                                operation=op.operation, payload=op.payload, client_ts=op.client_ts)

        try:
            with db.begin_nested():
                outcome = _apply_one(db, user, op)
        except HTTPException as exc:
            outcome = {"conflict": True, "error": exc.detail, "retryable": exc.status_code == 404}
        except ValidationError as exc:
            outcome = {"conflict": True, "error": "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in exc.errors(include_input=False, include_context=False))}
        except (DataError, IntegrityError):
            outcome = {"conflict": True, "error": "Record violates a database constraint"}
        row.result = outcome
        if outcome.get("conflict"):
            row.status = SyncStatus.CONFLICT
            conflicts += 1
        else:
            row.status = SyncStatus.APPLIED
            applied += 1
        db.add(row)
        db.flush()
        results.append(SyncOpOut.model_validate(row))

    log_action(db, user, AuditAction.SYNC_BATCH, "sync", None,
               detail={"ops": len(batch.ops), "applied": applied, "conflicts": conflicts,
                       "duplicates": duplicates})
    return results, applied, conflicts, duplicates
