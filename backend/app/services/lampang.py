"""Get the native ESI research result from the local inference worker."""
import logging

import httpx
from pydantic import ValidationError

from ml.lampang_contract import LAMPANG_VERSION, LampangDecision, LampangObservation

from ..config import get_settings
from ..schemas import TriageRequest


log = logging.getLogger("raksha.lampang")


def review(reason: str) -> LampangDecision:
    return LampangDecision(status="CLINICIAN_REVIEW", reason=reason)


def lampang_status() -> dict:
    settings = get_settings()
    available = False
    if settings.lampang_service_url and settings.lampang_service_token:
        try:
            response = httpx.get(settings.lampang_service_url.rstrip("/") + "/health",
                                 timeout=2, trust_env=False)
            payload = response.json() if response.is_success else None
            available = isinstance(payload, dict) and payload.get("status") == "ready"
        except (httpx.HTTPError, ValueError):
            pass
    return {"available": available, "model_name": "Lampang ESI", "model_version": LAMPANG_VERSION}


def assess_lampang(req: TriageRequest) -> LampangDecision:
    if req.age < 16 or req.pregnant or req.injury != "NO":
        return review("OUTSIDE_RESEARCH_SCOPE")
    if req.esi_intake is None:
        return review("MISSING_INTAKE_FIELDS")
    values = req.esi_intake.model_dump()
    for field in ("age", "spo2", "respiratory_rate", "temperature", "heart_rate", "systolic", "diastolic", "pain_score"):
        values[field] = getattr(req, field)
    if any(value is None for field, value in values.items() if field not in {"systolic", "diastolic"}):
        return review("MISSING_INTAKE_FIELDS")
    systolic, diastolic = values["systolic"], values["diastolic"]
    if (systolic is None) != (diastolic is None) or (systolic is not None and systolic < diastolic):
        return review("INVALID_BLOOD_PRESSURE_PAIR")
    request = LampangObservation.model_validate(values)
    settings = get_settings()
    if not settings.lampang_service_url or not settings.lampang_service_token:
        return review("MODEL_UNAVAILABLE")
    try:
        with httpx.Client(timeout=httpx.Timeout(12, connect=2), trust_env=False) as client:
            response = client.post(settings.lampang_service_url.rstrip("/") + "/predict",
                                   headers={"Authorization": f"Bearer {settings.lampang_service_token}"},
                                   json=request.model_dump())
            response.raise_for_status()
            return LampangDecision.model_validate(response.json())
    except (httpx.HTTPError, ValidationError, ValueError) as exc:
        log.warning("Lampang inference unavailable (%s)", type(exc).__name__)
        return review("MODEL_UNAVAILABLE")
