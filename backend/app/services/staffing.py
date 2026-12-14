"""Recorded staffing (prototype), not verified real-time coverage."""
from sqlalchemy import select
from ..models import User, Role, Facility, FacilityType, Notification, NotificationChannel
from ..database import transaction_lock
from .notifications import notify

CLINICIANS = (Role.PHC_DOCTOR, Role.CHC_DOCTOR, Role.SPECIALIST)

def roster(db, facility_id):
    f = db.get(Facility, facility_id)
    if not f: return []
    roles = (Role.PHC_DOCTOR,) if f.facility_type == FacilityType.PHC else (Role.CHC_DOCTOR, Role.SPECIALIST) if f.facility_type in (FacilityType.CHC, FacilityType.RURAL_HOSPITAL) else (Role.SPECIALIST,) if f.facility_type in (FacilityType.DISTRICT_HOSPITAL, FacilityType.SPECIALIST_CENTER) else ()
    return list(db.scalars(select(User).where(User.facility_id == facility_id, User.role.in_(roles), User.is_active.is_(True))))

def counts(db, facility_id):
    doctors = roster(db, facility_id)
    return len(doctors), sum(bool(d.on_duty) for d in doctors)

def alert(db, actor, facility, priority="PRIORITY", referral=None):
    assigned, available = counts(db, facility.id)
    if available or facility.facility_type == FacilityType.SUB_CENTER: return False
    # One notification per recipient/facility/priority until read, or per referral.
    kind = "critical" if priority == "EMERGENCY" else "warning"
    ref_kind = "staffing-referral" if referral else "staffing"
    ref_id = referral.id if referral else facility.id
    transaction_lock(db, f"staffing:{ref_kind}:{ref_id}")
    for admin in db.scalars(select(User).where(User.role == Role.DISTRICT_ADMIN, User.is_active.is_(True), User.district == facility.district)):
        existing = db.scalar(select(Notification.id).where(Notification.user_id == admin.id, Notification.ref_kind == ref_kind, Notification.ref_id == ref_id, Notification.kind == kind, Notification.channel == NotificationChannel.IN_APP, Notification.read.is_(False)))
        if not existing:
            notify(db, admin.id, kind, f"Staffing alert · {facility.name}", ("No active clinician assigned." if not assigned else "No assigned clinician marked on duty.") + " Review staffing and arrange appropriate cover." + (f" Referral {referral.code}." if referral else ""), ref_kind=ref_kind, ref_id=ref_id, link="/app/users", actor=actor)
    return True


def resource_alert(db, actor, facility, needs, priority):
    """Notify on recorded capacity gaps, without claiming real-world availability."""
    from ..models import FacilityResource
    resources = db.get(FacilityResource, facility.id)
    missing = []
    if "oxygen" in needs and (not resources or not resources.oxygen_available):
        missing.append("oxygen supply not recorded as available")
    if "emergency" in needs and (not resources or not resources.emergency_available):
        missing.append("emergency service not recorded as available")
    if not missing: return []
    kind = "critical" if priority == "EMERGENCY" else "warning"
    transaction_lock(db, f"resource:{facility.id}")
    for admin in db.scalars(select(User).where(User.role == Role.DISTRICT_ADMIN, User.is_active.is_(True), User.district == facility.district)):
        title = f"Resource alert · {facility.name}"
        existing = db.scalar(select(Notification.id).where(Notification.user_id == admin.id, Notification.ref_kind == "resource", Notification.ref_id == facility.id, Notification.kind == kind, Notification.channel == NotificationChannel.IN_APP, Notification.read.is_(False)))
        if not existing:
            notify(db, admin.id, kind, title, "; ".join(missing) + ". Verify resources and arrange appropriate care.", ref_kind="resource", ref_id=facility.id, link="/app/facilities", actor=actor)
    return missing


def scan_district(db, admin):
    """Check recorded coverage and sent referrals when district operations are opened."""
    from datetime import datetime, timedelta, timezone
    from ..models import Referral, ReferralStatus, Priority
    if not admin.district: return
    facilities = list(db.scalars(select(Facility).where(Facility.district == admin.district, Facility.is_active.is_(True))))
    for f in facilities:
        alert(db, admin, f)
    ids = [f.id for f in facilities]
    now = datetime.now(timezone.utc)
    transaction_lock(db, f"delay-scan:{admin.id}")
    rows = db.scalars(select(Referral).where(Referral.to_facility_id.in_(ids), Referral.status == ReferralStatus.SENT, Referral.created_at < now - timedelta(hours=1)))
    for r in rows:
        # Prototype operational thresholds, not clinical triage thresholds.
        created = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
        threshold = timedelta(hours=1 if r.priority == Priority.EMERGENCY else 4 if r.priority == Priority.URGENT else 24)
        if now - created < threshold: continue
        existing = db.scalar(select(Notification.id).where(Notification.user_id == admin.id, Notification.ref_kind == "referral-delay", Notification.ref_id == r.id, Notification.channel == NotificationChannel.IN_APP))
        if not existing:
            notify(db, admin.id, "critical" if r.priority == Priority.EMERGENCY else "warning", f"Acknowledgment pending · {r.code}", "Receiving facility has not acknowledged the referral within the prototype monitoring window. Review the referral and contact the receiving team.", ref_kind="referral-delay", ref_id=r.id, link=f"/app/referrals/{r.id}", actor=admin)
