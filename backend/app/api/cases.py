from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.db.supabase import supabase
from app.core.security import CurrentUser, get_approved_doctor_id, get_current_user, require_patient_access
from app.schemas.case import CaseCreate

router = APIRouter(prefix="/cases", tags=["Cases"])


@router.post("")
def create_case(payload: CaseCreate, user: CurrentUser = Depends(get_current_user)):
    try:
        require_patient_access(user, UUID(payload.patient_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="patient_id must be a valid UUID.") from exc
    case_data = {
        "patient_id": payload.patient_id,
        "symptoms": payload.symptoms,
        "medical_history": payload.medical_history,
    }
    if user.role == "doctor":
        case_data["doctor_id"] = get_approved_doctor_id(user)
    result = supabase.table("cases").insert(case_data).execute()
    if not result.data:
        raise HTTPException(status_code=400, detail="Unable to create case.")
    return result.data[0]


@router.get("/{case_id}")
def get_case(case_id: str, user: CurrentUser = Depends(get_current_user)):
    result = (
        supabase.table("cases")
        .select("*")
        .eq("id", case_id)
        .single()
        .execute()
    )
    case = result.data
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")
    try:
        require_patient_access(user, UUID(case["patient_id"]))
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Case has an invalid patient reference.") from exc
    return case
