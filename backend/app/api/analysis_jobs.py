from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.core.security import CurrentUser, get_current_user, require_patient_access
from app.db.supabase import supabase

router = APIRouter(prefix="/analysis-jobs", tags=["Analysis Jobs"])


@router.get("/{job_id}")
def get_analysis_job(job_id: UUID, user: CurrentUser = Depends(get_current_user)):
    row = supabase.table("analysis_jobs").select(
        "id,job_type,target_id,patient_id,status,progress,attempts,max_attempts,last_error,created_at,updated_at"
    ).eq("id", str(job_id)).maybe_single().execute().data
    if not row:
        raise HTTPException(status_code=404, detail="Analysis job not found.")
    require_patient_access(user, UUID(row["patient_id"]))
    return row
