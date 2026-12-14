"""Authenticated patient lookup for previously issued QR codes."""
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..audit import AuditAction, log_action
from ..database import get_db
from ..security import CurrentUser
from .patients import assert_can_view, get_patient_or_404

router = APIRouter(prefix="/qr", tags=["qr"])


@router.get("/patient/{patient_id}", summary="Patient identity via QR code (authenticated)")
def get_patient_qr_info(patient_id: str, user: CurrentUser, response: Response,
                        db: Annotated[Session, Depends(get_db)]):
    patient = get_patient_or_404(db, patient_id)
    assert_can_view(user, patient)
    response.headers["Cache-Control"] = "no-store"
    result = {"id": patient.id, "rak_id": patient.rak_id, "name": patient.name,
              "age": patient.age, "gender": patient.gender.value, "village": patient.village}
    log_action(db, user, AuditAction.RECORD_VIEW, "patient", patient.id, patient_id=patient.id,
               detail={"purpose": "QR identification"})
    db.commit()
    return result
