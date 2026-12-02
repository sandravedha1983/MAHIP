import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.agents.orchestrator import run_case
from app.db.supabase import supabase
from app.schemas.case import OrchestratorRequest
from app.core.security import CurrentUser, get_current_user, require_patient_access, require_role
from app.services.analysis_jobs import enqueue_analysis_job

router = APIRouter(prefix="/orchestrator", tags=["Multi-Agent Orchestrator"])
logger = logging.getLogger(__name__)


def _run_case_background(case_id: str, payload: OrchestratorRequest) -> bool:
    try:
        run_case(
            case_id=case_id,
            patient_id=payload.patient_id,
            symptoms_text=payload.symptoms,
            report_id=payload.report_id,
            image_id=payload.image_id,
            medical_history=payload.medical_history,
            clinical_observations=payload.clinical_observations,
            symptom_duration=payload.symptom_duration,
            symptom_severity=payload.symptom_severity,
            medication_history=payload.medication_history,
            allergies=payload.allergies,
        )
        return True
    except Exception as exc:
        supabase.table("cases").update({
            "status": "failed",
            "failure_reason": "Clinical analysis failed. Retry or contact support.",
        }).eq("id", case_id).execute()
        logger.error("Clinical orchestrator failed (%s).", type(exc).__name__)
        return False


@router.post("/analyze", status_code=202)
def analyze(
    payload: OrchestratorRequest,
    user: CurrentUser = Depends(get_current_user),
):
    try:
        require_patient_access(user, UUID(payload.patient_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="patient_id must be a valid UUID.") from exc
    case_data = {"patient_id": payload.patient_id, "status": "processing"}
    if payload.consultation_id:
        consultation = (supabase.table("clinical_consultations").select("id,patient_id,doctor_id")
                        .eq("id", payload.consultation_id).maybe_single().execute().data)
        if not consultation or consultation.get("patient_id") != payload.patient_id:
            raise HTTPException(status_code=404, detail="Consultation not found for this patient.")
        if user.role == "doctor" and str(consultation.get("doctor_id")) != str(_doctor_id(user)):
            raise HTTPException(status_code=403, detail="You are not authorized to use this consultation.")
        case_data["consultation_id"] = payload.consultation_id
    if user.role == "doctor":
        case_data["doctor_id"] = _doctor_id(user)

    for table_name, record_id, label in (("medical_reports", payload.report_id, "report"), ("medical_images", payload.image_id, "image")):
        if record_id:
            record = supabase.table(table_name).select("id,patient_id").eq("id", record_id).maybe_single().execute().data
            if not record:
                raise HTTPException(status_code=404, detail=f"Medical {label} not found.")
            if str(record.get("patient_id")) != payload.patient_id:
                raise HTTPException(status_code=403, detail=f"The selected {label} does not belong to this patient.")

    created_result = supabase.table("cases").insert(case_data).execute()
    if not created_result.data:
        raise HTTPException(status_code=400, detail="Unable to create analysis case.")
    created = created_result.data[0]

    try:
        job = enqueue_analysis_job("orchestrator", created["id"], payload.patient_id, payload.model_dump(mode="json"))
    except Exception as exc:
        supabase.table("cases").update({"status": "failed", "failure_reason": "The analysis job could not be queued."}).eq("id", created["id"]).execute()
        logger.error("Unable to enqueue clinical workflow (%s).", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Clinical analysis could not be queued. Please retry.") from exc
    return {"case_id": created["id"], "job_id": job["id"], "patient_id": payload.patient_id, "status": job["status"]}


def _doctor_id(user: CurrentUser) -> str:
    require_role(user, "doctor")
    result = supabase.table("doctors").select("id,verification_status").eq("profile_id", str(user.profile_id)).maybe_single().execute()
    doctor = result.data
    if isinstance(doctor, list):
        doctor = doctor[0] if doctor else None
    if not doctor or doctor.get("verification_status") != "approved":
        raise HTTPException(status_code=403, detail="Doctor approval is required for clinical analysis.")
    return doctor["id"]
