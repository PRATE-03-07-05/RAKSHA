import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.schemas import TriageRequest
from app.services.clinical_guardrails import adult_guardrails
from app.services.triage import assess, assess_with_fallback

CASES = json.loads(Path(__file__).with_name("triage_guard_cases.json").read_text())
LEVELS = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


@pytest.mark.parametrize("case", CASES)
def test_guard_boundaries_and_workflow_floors(case):
    result = assess(TriageRequest(**case["input"]))
    codes = {f.code for f in result.contributing_factors}
    if "code" in case:
        assert case["code"] in codes
        assert LEVELS.index(result.risk_level) >= LEVELS.index(case["minimum"])
    if "absent" in case:
        assert case["absent"] not in codes
    if "absent_prefix" in case:
        assert not any(c.startswith(case["absent_prefix"]) for c in codes)


def test_guard_respects_config_and_does_not_double_count_same_vital():
    settings = Settings(triage_hr_red_low=45)
    req = TriageRequest(age=30, heart_rate=49)
    assert adult_guardrails(req, settings)[0].code == "IITT_HR_REVIEW"
    result = assess(TriageRequest(age=30, heart_rate=151, temperature=39.8))
    assert not {"HR_HIGH", "TEMP_HIGH", "TEMP_CRITICAL"} & {f.code for f in result.contributing_factors}


def test_low_urgency_model_cannot_override_guard_floor(monkeypatch):
    import ml.inference as inference
    monkeypatch.setattr(inference, "is_ml_available", lambda: True)
    monkeypatch.setattr(inference, "predict_record", lambda _: SimpleNamespace(confidence=.99,
        model_name="test", model_family="test", model_version="test", ktas_level=5,
        probabilities={str(i): float(i == 5) for i in range(1, 6)}, feature_names=[], missing_features=[], contributing_features=[]))
    result = assess_with_fallback(TriageRequest(age=30, heart_rate=151))
    assert result.mode == "ML_MODEL"
    assert result.ktas_level == 5
    assert result.risk_level == "CRITICAL"
