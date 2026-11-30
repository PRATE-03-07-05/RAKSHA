"""Types shared by the app and the local Lampang inference worker."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


LAMPANG_CUTOFF = 0.8073755186270583
LAMPANG_VERSION = "lampang-esi-v7-selective"


class LampangIntake(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gcs: int | None = Field(default=None, ge=3, le=15)
    sex: Literal["female", "male"] | None = None
    complaint_code: str | None = Field(default=None, pattern=r"^[0-9]{1,2}$")
    carrier: str | None = Field(default=None, max_length=16)
    transport: Literal["walk", "stretcher", "wheelchair", "carry"] | None = None
    shift: Literal["morning", "noon", "night"] | None = None


class LampangObservation(LampangIntake):
    age: float = Field(ge=16, le=120)
    spo2: int = Field(ge=1, le=100)
    respiratory_rate: int = Field(ge=4, le=80)
    temperature: float = Field(ge=30, le=45)
    heart_rate: int = Field(ge=20, le=250)
    systolic: int | None = Field(default=None, ge=40, le=300)
    diastolic: int | None = Field(default=None, ge=20, le=200)
    pain_score: float = Field(ge=0, le=10)


class LampangDecision(BaseModel):
    status: Literal["RESEARCH_ESTIMATE", "CLINICIAN_REVIEW"]
    level: int | None = Field(default=None, ge=1, le=5)
    confidence: float | None = Field(default=None, ge=0, le=1)
    reason: str | None = None
    version: Literal["lampang-esi-v7-selective"] = LAMPANG_VERSION

    @model_validator(mode="after")
    def respects_cutoff(self):
        if self.status == "RESEARCH_ESTIMATE":
            if self.level is None or self.confidence is None or self.confidence < LAMPANG_CUTOFF:
                raise ValueError("An ESI estimate requires a level and confidence at the frozen cutoff")
        elif self.level is not None or not self.reason:
            raise ValueError("A review result requires a reason and has no ESI level")
        return self
