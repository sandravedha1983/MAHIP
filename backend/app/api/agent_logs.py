from uuid import UUID

from fastapi import APIRouter, Depends

from app.db.supabase import supabase
from app.core.security import CurrentUser, get_current_user, require_patient_access, require_role

router = APIRouter(prefix="/agents", tags=["Agent Monitoring"])


@router.get("/logs/{case_id}")
def logs(case_id: str, user: CurrentUser = Depends(get_current_user)):
    require_role(user, "admin", "doctor")
    case = supabase.table("cases").select("patient_id").eq("id", case_id).single().execute().data
    if not case:
        return []
    require_patient_access(user, UUID(case["patient_id"]))
    return (
        supabase.table("agent_logs")
        .select("*")
        .eq("case_id", case_id)
        .order("created_at")
        .execute()
        .data
    )
