"""Patient service: RAKSHA ID generation and role-scoped search."""
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import false, func, or_, select, true
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import transaction_lock
from ..models import Facility, FacilityType, Patient, Referral, Role, User
from ..schemas import PatientCreate, PatientUpdate


def generate_rak_id(db: Session) -> str:
    """Next sequential RAKSHA Patient ID, e.g. RAK-PAT-2026-00031.

    The ID carries no personal data — it is an opaque handle used across
    visits, referrals, prescriptions and emergency events.
    """
    prefix = get_settings().patient_id_prefix
    transaction_lock(db, 52001)
    count = db.query(Patient).count()
    for attempt in range(1, 50):
        n = count + attempt
        candidate = f"{prefix}-{n:05d}"
        if not db.execute(select(Patient.id).where(Patient.rak_id == candidate)).first():
            return candidate
    raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not allocate a patient ID")


def can_view(user: User, patient: Patient) -> bool:
    """Consent-aware access predicate (see also audit on RECORD_VIEW)."""
    if user.role == Role.PATIENT:
        return patient.user_id == user.id and not patient.archived          # own record only
    if user.role == Role.DISTRICT_ADMIN:
        return True
    if not patient.consent_granted:
        return False
    # Field workers and clinical staff of registered facilities may access
    # consented patients; every access is written to the audit log.
    return True


def resolve_phc(db: Session, user: User, body: PatientCreate) -> str | None:
    """Resolve a real PHC, rather than treating a sub-centre as a PHC.

    Legacy clients without a selection may use an unambiguous village match.
    Ambiguous catchments require explicit selection; never guess a district-wide PHC.
    """
    origin = db.get(Facility, user.facility_id) if user.facility_id else None
    district = user.district or (origin.district if origin else None) or body.district
    if body.phc_id:
        target = db.get(Facility, body.phc_id)
        if not target or not target.is_active or target.facility_type != FacilityType.PHC:
            raise HTTPException(422, "Select an active primary health centre (PHC)")
        if user.role != Role.DISTRICT_ADMIN and district and (target.district or "").strip().casefold() != district.strip().casefold():
            raise HTTPException(403, "Choose a PHC in your assigned district")
        if user.role == Role.PHC_STAFF and user.facility_id != target.id:
            raise HTTPException(403, "PHC staff must register patients at their own PHC")
        return target.id
    if origin and origin.facility_type == FacilityType.PHC and origin.is_active:
        return origin.id
    if user.role in (Role.ASHA, Role.ANM) and origin:
        village = (body.village or "").strip().lower()
        if district and village:
            matches = db.scalars(select(Facility.id).where(
                Facility.facility_type == FacilityType.PHC, Facility.is_active.is_(True),
                func.lower(func.trim(Facility.district)) == district.strip().lower(),
                func.lower(func.trim(Facility.village)) == village,
            )).all()
            if len(matches) == 1:
                return matches[0]
        raise HTTPException(422, "Select the patient's assigned PHC before registration")
    # Preserve legacy unassigned users and other registration roles.
    return user.facility_id


def register(db: Session, user: User, body: PatientCreate, *,
             record_id: str | None = None, captured_at: datetime | None = None) -> Patient:
    values = body.model_dump(exclude={"district", "asha_id", "phc_id", "login_email", "create_portal"})
    patient = Patient(id=record_id, rak_id=generate_rak_id(db), **values,
                      district=body.district or user.district,
                      asha_id=body.asha_id or (user.id if user.role in (Role.ASHA, Role.ANM) else None),
                      phc_id=resolve_phc(db, user, body),
                      consent_at=(captured_at or datetime.now(timezone.utc)) if body.consent_granted else None,
                      created_at=captured_at or datetime.now(timezone.utc))
    db.add(patient)
    db.flush()
    return patient


def update_record(patient: Patient, body: PatientUpdate) -> dict:
    changes = body.model_dump(exclude={"version"}, exclude_none=True)
    for field, value in changes.items():
        setattr(patient, field, value)
    if "consent_granted" in changes:
        patient.consent_at = datetime.now(timezone.utc) if patient.consent_granted else None
    if changes:
        patient.version += 1
    return changes


def care_scope(user: User):
    if user.role == Role.PATIENT:
        return (Patient.user_id == user.id) & Patient.archived.is_(False)
    if user.role == Role.DISTRICT_ADMIN:
        return true()
    facility_patients = Patient.phc_id == user.facility_id if user.facility_id else false()
    referred_patients = Patient.id.in_(select(Referral.patient_id).where(
        Referral.to_facility_id == user.facility_id)) if user.facility_id else false()
    return Patient.consent_granted.is_(True) & or_(Patient.asha_id == user.id, facility_patients, referred_patients)


def search(db: Session, user: User, q: str, limit: int, offset: int) -> tuple[list[Patient], int]:
    from sqlalchemy import func as _func
    base = select(Patient).where(care_scope(user))
    q = (q or "").strip()
    if q:
        like = f"%{q}%"
        base = base.where(or_(Patient.rak_id.ilike(like), Patient.name.ilike(like), Patient.phone.ilike(like)))
    total = db.execute(select(_func.count()).select_from(base.subquery())).scalar() or 0
    rows = db.execute(base.order_by(Patient.created_at.desc()).limit(limit).offset(offset)).scalars().all()
    return list(rows), total
