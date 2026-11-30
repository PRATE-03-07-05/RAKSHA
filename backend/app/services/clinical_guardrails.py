"""Selected IITT vital-sign guardrails for ages >=12, independent of KTAS.

Source: https://www.who.int/tools/triage (adult/older-child poster).
HIGH/CRITICAL floors and point weights are RAKSHA workflow policy, not an
IITT-to-KTAS crosswalk or a validated clinical score. This is a subset of IITT.
"""
from dataclasses import dataclass

from ..config import Settings
from ..models import RiskLevel
from ..schemas import TriageRequest


@dataclass(frozen=True)
class Guardrail:
    code: str
    label: str
    vital: str
    minimum: RiskLevel = RiskLevel.HIGH

    @property
    def weight(self):
        return 50 if self.minimum == RiskLevel.CRITICAL else 35


def adult_guardrails(req: TriageRequest, s: Settings) -> list[Guardrail]:
    if req.age < 12:
        return []
    guards = []
    hr = req.heart_rate
    if hr is not None:
        if hr < s.triage_hr_red_low or hr > s.triage_hr_red_high:
            guards.append(Guardrail("IITT_HR_RED", f"Danger-range heart rate ({hr}/min)", "heart_rate", RiskLevel.CRITICAL))
        elif hr < s.triage_hr_review_low or hr > s.triage_hr_review_high:
            guards.append(Guardrail("IITT_HR_REVIEW", f"Abnormal heart rate ({hr}/min) — immediate clinician review", "heart_rate"))
    rr = req.respiratory_rate
    if rr is not None and (rr < s.triage_rr_review_low or rr > s.triage_rr_review_high):
        guards.append(Guardrail("IITT_RR_REVIEW", f"Abnormal respiratory rate ({rr}/min) — immediate clinician review", "respiratory_rate"))
    temp = req.temperature
    if temp is not None and (temp < s.triage_temp_review_low or temp > s.triage_temp_review_high):
        guards.append(Guardrail("IITT_TEMP_REVIEW", f"Abnormal temperature / fever ({temp}°C) — immediate clinician review", "temperature"))
    if req.pregnant and ((req.systolic is not None and req.systolic >= s.triage_pregnancy_systolic_red)
                         or (req.diastolic is not None and req.diastolic >= s.triage_pregnancy_diastolic_red)):
        guards.append(Guardrail("IITT_PREGNANCY_BP_RED", "Severe blood pressure in pregnancy — emergency obstetric review", "blood_pressure", RiskLevel.CRITICAL))
    return guards
