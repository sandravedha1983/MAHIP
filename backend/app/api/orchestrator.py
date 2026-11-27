from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.agents.orchestrator import run_case
from app.db.supabase import supabase
from app.schemas.case import OrchestratorRequest
from app.core.security import CurrentUser, get_current_user, require_patient_access

router = APIRouter(prefix="/orchestrator", tags=["Multi-Agent Orchestrator"])


@router.post("/analyze")
def analyze(payload: OrchestratorRequest, user: CurrentUser = Depends(get_current_user)):
    try:
        require_patient_access(user, UUID(payload.patient_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="patient_id must be a valid UUID.") from exc
    created = supabase.table("cases").insert({
        "patient_id": payload.patient_id,
        "status": "processing",
    }).execute().data[0]

    return run_case(
        case_id=created["id"],
        patient_id=payload.patient_id,
        symptoms_text=payload.symptoms,
        report_id=payload.report_id,
        image_id=payload.image_id,
    )
