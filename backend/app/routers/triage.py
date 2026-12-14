"""AI-assisted preliminary risk assessment — transparent rule-based
decision support. It assists healthcare workers; it never diagnoses."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..config import get_settings
from ..database import get_db, transaction_lock
from ..models import Assessment, Patient, User
from ..schemas import AssessmentOut, TriageFactor, TriageRequest, TriageResponse
from ..security import CLINICAL, FIELD_WORKERS, CurrentUser, require_roles
from ..services import triage as svc
from ..services.lampang import lampang_status
from ..services.patients import care_scope
from ..services.observations import record_visit, record_vitals
from .patients import assert_can_view, get_patient_or_404

router = APIRouter(prefix="/triage", tags=["triage"])
DB = Annotated[Session, Depends(get_db)]
ASSESSORS = (*FIELD_WORKERS, *CLINICAL)


def accessible_assessment(assessment_id: str, user: User, db: Session) -> Assessment:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found")
    assert_can_view(user, get_patient_or_404(db, assessment.patient_id))
    return assessment


def assessment_out(assessment: Assessment, db: Session) -> AssessmentOut:
    out = AssessmentOut.model_validate(assessment)
    if assessment.confirmed_by_id:
        reviewer = db.get(User, assessment.confirmed_by_id)
        out.confirmed_by_name = reviewer.name if reviewer else None
    return out


@router.post("/assess", response_model=TriageResponse,
             summary="Research triage estimate plus rule-based workflow risk",
             description="The assessment screen requests a Lampang ESI estimate or clinician review. "
                         "Workflow risk and actions come from the RAKSHA rules.",
             dependencies=[Depends(require_roles(*ASSESSORS))])
def assess(body: TriageRequest, user: CurrentUser, db: DB):
    body = svc.patient_intake(db, user, body)
    if body.submission_id:
        transaction_lock(db, f"assessment:{body.submission_id}")
        saved = db.get(Assessment, str(body.submission_id))
        if saved is not None:
            if saved.patient_id != body.patient_id:
                raise HTTPException(409, "This submission ID belongs to another intake")
            return saved_result(saved)
    result = svc.assess_with_fallback(body)
    if body.patient_id:
        patient = get_patient_or_404(db, body.patient_id)
        visit = record_visit(db, user, patient, body.visit) if body.visit is not None else None
        if body.vitals is not None:
            record_vitals(db, user, patient, body.vitals)
        a = svc.persist(db, user, body, result, visit_id=visit.id if visit else None)
        db.commit()
        result.assessment_id = a.id
    return result


@router.get("/model", summary="Decision-support engine status (ML vs rule fallback)")
def model_status(_: CurrentUser):
    from ml.inference import is_ml_available, model_info  # noqa: PLC0415

    ktas_available = is_ml_available()
    ktas = {**(model_info() or {}), "available": ktas_available} if ktas_available else {"available": False}
    lampang = lampang_status()
    return {**lampang, "mode": "ML_MODEL" if lampang["available"] else "RULE_BASED_FALLBACK",
            "assessment_screen_model": "LAMPANG_ESI", "workflow_risk_source": "RULE_BASED",
            "models": {"LAMPANG_ESI": lampang, "KTAS": ktas}}


@router.post("/respiratory-risk", response_model=TriageResponse,
             summary="Alias kept for compatibility with the original contract",
             dependencies=[Depends(require_roles(*ASSESSORS))])
def respiratory_risk(body: TriageRequest, user: CurrentUser, db: DB):
    return assess(body, user, db)


@router.post("/assessments/{assessment_id}/confirm", response_model=TriageResponse,
             summary="Clinician confirms an AI-assisted assessment",
             dependencies=[Depends(require_roles(*CLINICAL))])
def confirm_assessment(assessment_id: str, user: CurrentUser, db: DB):
    a = accessible_assessment(assessment_id, user, db)
    # A conditional write keeps the first confirmation if two clinicians act at once.
    changed = db.execute(update(Assessment)
                         .where(Assessment.id == a.id, Assessment.confirmed.is_(False))
                         .values(confirmed=True, confirmed_by_id=user.id,
                                 confirmed_at=datetime.now(timezone.utc)))
    if changed.rowcount != 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Assessment already confirmed")
    log_action(db, user, AuditAction.ASSESSMENT_CONFIRM, "assessment", a.id,
               patient_id=a.patient_id, detail={"level": a.level.value})
    db.commit()
    return saved_result(a)


def saved_result(a: Assessment) -> TriageResponse:
    return TriageResponse(
        risk_level=a.level.value,
        score=a.score,
        recommended_action=a.recommendation,
        red_flags=a.red_flags,
        contributing_factors=[TriageFactor(**{k: f[k] for k in ("code", "label", "weight") if k in f})
                              for f in a.factors],
        rule_version=a.rule_version,
        assessment_id=a.id,
        **(a.decision_support or {}),
    )


@router.get("/assessments/latest", response_model=list[AssessmentOut],
            summary="Latest assessment per patient (decision-support flags)")
def latest_assessments(user: CurrentUser, db: DB, patient_id: str | None = None,
                       limit: int = Query(100, ge=1, le=200)):
    scope = care_scope(user)
    if patient_id:
        assert_can_view(user, get_patient_or_404(db, patient_id))
        scope = scope & (Patient.id == patient_id)
    rank = func.row_number().over(partition_by=Assessment.patient_id,
                                  order_by=(Assessment.created_at.desc(), Assessment.id.desc()))
    sub = (select(Assessment.id, rank.label("rank")).join(Patient, Patient.id == Assessment.patient_id)
           .where(scope).subquery())
    q = (select(Assessment).join(sub, sub.c.id == Assessment.id).where(sub.c.rank == 1)
         .order_by(Assessment.created_at.desc(), Assessment.id.desc()).limit(limit))
    return [assessment_out(a, db) for a in db.execute(q).scalars()]


@router.get("/assessments/{assessment_id}", response_model=AssessmentOut,
            summary="Read a saved assessment and its clinician review status",
            dependencies=[Depends(require_roles(*ASSESSORS))])
def get_assessment(assessment_id: str, user: CurrentUser, db: DB):
    return assessment_out(accessible_assessment(assessment_id, user, db), db)


@router.get("/config", summary="Current rule thresholds (configurable via environment)")
def config(_: CurrentUser):
    s = get_settings()
    return {
        "rule_version": s.triage_rule_version,
        "thresholds": {
            "spo2_critical": s.triage_spo2_critical,
            "spo2_high": s.triage_spo2_high,
            "temp_high": s.triage_temp_high,
            "temp_critical": s.triage_temp_critical,
            "rr_high": s.triage_rr_high,
            "hr_high": s.triage_hr_high,
            **{key.removeprefix("triage_"): value for key, value in s.model_dump().items()
               if key.startswith(("triage_hr_red_", "triage_hr_review_", "triage_rr_review_",
                                  "triage_temp_review_", "triage_pregnancy_"))},
        },
        "disclaimer": ("Transparent rule-based decision support. Not a medical diagnosis — "
                       "a qualified clinician makes the final decision."),
    }
