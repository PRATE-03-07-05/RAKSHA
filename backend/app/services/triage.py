"""Rule-based respiratory-risk decision support.

TRANSPARENT + DETERMINISTIC: every risk level is explained by weighted
contributing factors. This is decision support for healthcare workers —
it never claims a diagnosis. Thresholds are configurable via environment
(see app/config.py) so rules live in exactly one place.
"""
import logging
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..config import get_settings
from ..models import Assessment, Patient, RiskLevel, User
from ..schemas import TriageFactor, TriageRequest, TriageResponse
from .clinical_guardrails import adult_guardrails
from .patients import can_view

log = logging.getLogger("raksha.triage")

_CHRONIC = {"diabetes", "hypertension", "asthma", "copd", "tuberculosis", "tb", "cardiac", "heart"}
# Substring/alias matching so "Type 2 Diabetes" / "HTN" are not missed.
_CHRONIC_ALIASES = _CHRONIC | {"htn", "dm", "type 2 diabetes", "type 1 diabetes", "bp", "high bp",
                               "high blood pressure", "heart disease", "kidney", "cancer"}

ACTION_BY_LEVEL = {
    RiskLevel.LOW: "HOME_CARE_ADVICE",
    RiskLevel.MEDIUM: "PHC_EVALUATION",
    RiskLevel.HIGH: "URGENT_REFERRAL",
    RiskLevel.CRITICAL: "EMERGENCY_REFERRAL",
}


def assess(req: TriageRequest) -> TriageResponse:
    s = get_settings()
    score = 0
    factors: list[TriageFactor] = []
    red_flags: list[str] = []
    guards = adult_guardrails(req, s)
    guarded_vitals = {guard.vital for guard in guards}

    def add(code: str, label: str, weight: int, red_flag: bool = False) -> None:
        nonlocal score
        score += weight
        factors.append(TriageFactor(code=code, label=label, weight=weight))
        if red_flag:
            red_flags.append(label)

    # Oxygen saturation — strongest single signal
    for guard in guards:
        add(guard.code, guard.label, guard.weight, red_flag=True)
    if req.spo2 is not None:
        if req.spo2 < s.triage_spo2_critical:
            add("SPO2_CRITICAL", f"Severely low SpO₂ ({req.spo2}%)", 50, red_flag=True)
        elif req.spo2 < s.triage_spo2_high:
            add("SPO2_LOW", f"Low SpO₂ ({req.spo2}%)", 30, red_flag=req.spo2 < s.triage_spo2_high - 1)

    # Breathing
    if req.breathing_difficulty:
        add("BREATHING_DIFFICULTY", "Breathing difficulty reported", 20)
    if req.respiratory_rate is not None and "respiratory_rate" not in guarded_vitals:
        if req.respiratory_rate >= s.triage_rr_high + 6:
            add("RR_SEVERE", f"Very high respiratory rate ({req.respiratory_rate}/min)", 30, red_flag=True)
        elif req.respiratory_rate >= s.triage_rr_high:
            add("RR_HIGH", f"Elevated respiratory rate ({req.respiratory_rate}/min)", 20)

    # Temperature
    if req.temperature is not None and "temperature" not in guarded_vitals:
        if req.temperature >= s.triage_temp_critical:
            add("TEMP_CRITICAL", f"High fever ({req.temperature}°C)", 25, red_flag=True)
        elif req.temperature >= s.triage_temp_high:
            add("TEMP_HIGH", f"Elevated temperature ({req.temperature}°C)", 15)

    # Cardiac signals
    if req.heart_rate is not None and "heart_rate" not in guarded_vitals and req.heart_rate >= s.triage_hr_high:
        add("HR_HIGH", f"Elevated heart rate ({req.heart_rate}/min)", 15)
    if req.chest_pain:
        add("CHEST_PAIN", "Chest pain reported", 25, red_flag=True)

    # WHO/ICRC/MSF IITT: unresponsive is a red criterion; non-alert AVPU
    # warrants up-triage/immediate clinician review. These are independent
    # workflow guardrails, not a mapping of model-predicted KTAS levels.
    if req.mental_status == "UNRESPONSIVE":
        add("UNRESPONSIVE", "Unresponsive mental status recorded", 50, red_flag=True)
    elif req.mental_status in {"VOICE", "PAIN"}:
        add("ALTERED_CONSCIOUSNESS", "Responds only to voice/pain — clinician review required", 35, red_flag=True)

    # History & context
    if req.cough and (req.duration_days or 0) >= 7:
        add("PERSISTENT_COUGH", f"Cough for {req.duration_days}+ days", 10)
    if req.age >= 60:
        add("AGE_SENIOR", f"Age {req.age} — higher vulnerability", 10)
    if req.age < 5:
        add("AGE_CHILD", f"Age {req.age} — infant/child risk", 15, red_flag=True)
    if req.pregnant:
        add("PREGNANCY", "Pregnancy — treat with extra caution", 10)
    chronic = [c for c in req.conditions if any(k in c.lower() for k in _CHRONIC_ALIASES)]
    if chronic:
        add("CHRONIC_CONDITIONS", f"Known conditions: {', '.join(chronic)}", min(8 * len(chronic), 16))

    # Explainability guarantee: every assessment states what was observed,
    # including clean ones. These factors carry weight 0 — they document
    # the reasoning without changing the score or the risk level.
    if req.cough and not any(f.code == "PERSISTENT_COUGH" for f in factors):
        add("COUGH_NO_WARNING", "Cough reported — no prolonged duration or warning signs", 0)
    normal_checks: list[str] = []
    if req.spo2 is not None and req.spo2 >= s.triage_spo2_high:
        normal_checks.append(f"SpO₂ {req.spo2}%")
    if req.temperature is not None and s.triage_temp_review_low <= req.temperature < s.triage_temp_high:
        normal_checks.append(f"temperature {req.temperature}°C")
    if req.respiratory_rate is not None and s.triage_rr_review_low <= req.respiratory_rate < s.triage_rr_high:
        normal_checks.append(f"respiratory rate {req.respiratory_rate}/min")
    if normal_checks and not factors:
        factors.append(TriageFactor(
            code="VITALS_WITHIN_RANGE",
            label="Recorded observations within configured normal ranges: " + ", ".join(normal_checks),
            weight=0,
        ))
    if not factors:
        factors.append(TriageFactor(
            code="NO_RISK_SIGNALS",
            label="No red-flag symptoms or abnormal observations reported",
            weight=0,
        ))

    # Level from score, then hard escalations for red-flag combinations
    if score >= 60:
        level = RiskLevel.CRITICAL
    elif score >= 35:
        level = RiskLevel.HIGH
    elif score >= 15:
        level = RiskLevel.MEDIUM
    else:
        level = RiskLevel.LOW

    if req.mental_status == "UNRESPONSIVE" or (req.spo2 is not None and req.spo2 < s.triage_spo2_critical):
        level = RiskLevel.CRITICAL
    elif req.chest_pain and req.breathing_difficulty:
        level = max(level, RiskLevel.CRITICAL, key=list(RiskLevel).index)
    elif any(f.code in {"SPO2_LOW", "RR_SEVERE", "CHEST_PAIN", "TEMP_CRITICAL", "ALTERED_CONSCIOUSNESS"} for f in factors):
        level = max(level, RiskLevel.HIGH, key=list(RiskLevel).index)

    for guard in guards:
        level = max(level, guard.minimum, key=list(RiskLevel).index)

    factors.sort(key=lambda f: f.weight, reverse=True)
    return TriageResponse(
        risk_level=level.value,
        score=score,
        recommended_action=ACTION_BY_LEVEL[level],
        red_flags=red_flags,
        contributing_factors=factors,
        rule_version=s.triage_rule_version,
    )


# Metadata is stored independently of workflow score, factors and rule version.
MODEL_METADATA_FIELDS = ("mode", "confidence", "model_version", "model_name", "model_family", "ktas_level",
                         "ktas_probabilities", "model_features", "missing_features",
                         "model_factors", "workflow_risk_source", "fallback_reason", "esi")


def assess_with_fallback(req: TriageRequest) -> TriageResponse:
    """Keep research estimates separate from the RAKSHA workflow risk."""
    result = assess(req)
    result.mode = "RULE_BASED_FALLBACK"
    if req.research_model == "LAMPANG_ESI":
        from .lampang import assess_lampang

        result.esi = assess_lampang(req)
        if result.esi.status == "RESEARCH_ESTIMATE":
            result.mode = "ML_MODEL"
        return result
    if req.age <= 15:
        result.fallback_reason = "KTAS research data covers ages >15; workflow rules used."
        return result
    if req.pregnant:
        result.fallback_reason = "Pregnancy-specific KTAS performance is unvalidated; workflow rules used."
        return result
    try:
        from ml.inference import is_ml_available, predict_record
        from ml.preprocessing.features import request_to_record
        if not is_ml_available():
            result.fallback_reason = "No compatible KTAS model is available; workflow rules used."
            return result
        ml = predict_record(request_to_record(req))
        result.mode = "ML_MODEL"
        result.confidence = ml.confidence
        result.model_name = ml.model_name
        result.model_family = ml.model_family
        result.model_version = ml.model_version
        result.ktas_level = ml.ktas_level
        result.ktas_probabilities = ml.probabilities
        result.model_features = ml.feature_names
        result.missing_features = ml.missing_features
        result.model_factors = [TriageFactor(
            code=f["feature"].upper(),
            label=f"{f['label']}: {f['value'] if f['value'] is not None else 'not recorded (imputed)'}",
            weight=round(f["relative_weight"] * 100)) for f in ml.contributing_features]
    except Exception as exc:
        log.warning("KTAS inference unavailable (%s); workflow rules used", exc)
        result.fallback_reason = "KTAS estimate unavailable for these inputs; workflow rules used."
    return result


def patient_intake(db: Session, actor: User, req: TriageRequest) -> TriageRequest:
    if not req.patient_id:
        return req
    patient = db.get(Patient, req.patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    if not can_view(actor, patient):
        raise HTTPException(403, "Patient record access denied")
    return req.model_copy(update={
        "age": patient.age if req.research_model == "LAMPANG_ESI" or patient.age <= 15 else req.age,
        "pregnant": patient.pregnant or req.pregnant,
        "conditions": list(dict.fromkeys([*patient.conditions, *req.conditions])),
    })


def persist(db: Session, actor: User, req: TriageRequest, result: TriageResponse,
            visit_id: str | None = None, captured_at: datetime | None = None) -> Assessment:
    """Store the assessment in the longitudinal record with the rule version."""
    a = Assessment(
        id=str(req.submission_id) if req.submission_id else None,
        patient_id=req.patient_id or "",
        visit_id=visit_id,
        level=RiskLevel(result.risk_level),
        score=result.score,
        factors=[f.model_dump() for f in result.contributing_factors],
        red_flags=result.red_flags,
        recommendation=result.recommended_action,
        rule_version=result.rule_version,
        input_snapshot=req.model_dump(mode="json", exclude={"visit", "vitals", "submission_id"}),
        decision_support=result.model_dump(mode="json", include=set(MODEL_METADATA_FIELDS)),
        **({"created_at": captured_at} if captured_at else {}),
    )
    db.add(a)
    db.flush()
    log_action(db, actor, AuditAction.TRIAGE_ASSESS, "assessment", a.id,
               patient_id=req.patient_id, detail={"level": result.risk_level, "rule": result.rule_version})
    return a
