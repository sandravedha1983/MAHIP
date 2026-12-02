"""Small service-role client for the Supabase Postgres analysis queue."""

from app.db.supabase import supabase


def _one(data):
    if isinstance(data, list):
        return data[0] if data else None
    return data


def enqueue_analysis_job(job_type: str, target_id: str, patient_id: str, payload: dict | None = None) -> dict:
    result = supabase.rpc("enqueue_analysis_job", {
        "p_job_type": job_type,
        "p_target_id": target_id,
        "p_patient_id": patient_id,
        "p_payload": payload or {},
    }).execute()
    row = _one(getattr(result, "data", None))
    if not row:
        raise RuntimeError("The analysis job could not be queued.")
    return row


def update_job_progress(job_id: str, stage: str) -> None:
    supabase.rpc("update_analysis_job_progress", {
        "p_job_id": job_id,
        "p_progress": {"stage": stage},
    }).execute()


def finish_analysis_job(job_id: str, succeeded: bool, error: str | None = None) -> dict | None:
    result = supabase.rpc("finish_analysis_job", {
        "p_job_id": job_id,
        "p_succeeded": succeeded,
        "p_error": error,
    }).execute()
    return _one(getattr(result, "data", None))
