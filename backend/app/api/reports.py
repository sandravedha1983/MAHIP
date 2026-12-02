import logging
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.core.config import get_settings
from app.db.supabase import supabase
from app.services.report_service import extract_report_text
from app.agents.report_agent import analyze_report
from app.services.storage import StorageError, upload_file, download_file, delete_file, create_signed_url
from app.core.security import CurrentUser, get_current_user, require_patient_access, get_approved_doctor_id
from app.services.analysis_jobs import enqueue_analysis_job

settings = get_settings()
MAX_REPORT_BYTES = 10 * 1024 * 1024
logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/reports",
    tags=["Medical Reports"],
)


@router.get("/patient/{patient_id}")
def list_patient_reports(patient_id: UUID, user: CurrentUser = Depends(get_current_user)):
    require_patient_access(user, patient_id)
    return supabase.table("medical_reports").select("*").eq("patient_id", str(patient_id)).order("uploaded_at", desc=True).execute().data or []


@router.post("/upload")
async def upload_report(
    patient_id: str = Form(...),
    consultation_id: str | None = Form(default=None),
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
):
    try:
        require_patient_access(user, UUID(patient_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="patient_id must be a valid UUID.") from exc
    allowed_types = {
        "application/pdf",
        "text/plain",
        "image/png",
        "image/jpeg",
    }

    filename = file.filename or "medical_report.pdf"
    content_type = (file.content_type or "").lower()
    suffix_types = {
        ".pdf": "application/pdf",
        ".txt": "text/plain",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }
    expected_type = suffix_types.get(Path(filename).suffix.lower())
    if content_type not in allowed_types or content_type != expected_type:
        raise HTTPException(
            status_code=400,
            detail="Upload a PDF, UTF-8 TXT, PNG, or JPEG medical report using its matching media type.",
        )

    content = await file.read(MAX_REPORT_BYTES + 1)

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Uploaded report is empty.",
        )
    if len(content) > MAX_REPORT_BYTES:
        raise HTTPException(status_code=413, detail="Medical reports must be 10 MB or smaller.")

    try:
        extracted = extract_report_text(content, content_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    doctor_id = get_approved_doctor_id(user)
    if consultation_id:
        consultation = supabase.table("clinical_consultations").select("id,patient_id,doctor_id").eq("id", consultation_id).maybe_single().execute().data
        if not consultation or str(consultation.get("patient_id")) != patient_id or (doctor_id and str(consultation.get("doctor_id")) != doctor_id):
            raise HTTPException(status_code=403, detail="The consultation is not authorized for this patient.")

    try:
        path = upload_file(
            settings.reports_bucket,
            patient_id,
            filename,
            content,
            content_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    row = {
        "patient_id": patient_id,
        "file_name": filename,
        "file_url": path,
        "file_type": content_type,
        "extracted_text": extracted,
        "analysis_status": "pending",
        "doctor_id": doctor_id,
        "consultation_id": consultation_id,
    }

    try:
        result = supabase.table("medical_reports").insert(row).execute()
    except Exception as exc:
        delete_file(settings.reports_bucket, path)
        logger.error("Unable to persist uploaded report (%s).", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Unable to save the report record.") from exc

    if not result.data:
        delete_file(settings.reports_bucket, path)
        raise HTTPException(
            status_code=502,
            detail="Unable to save report.",
        )

    return result.data[0]


def _analyze_report_task(report_id: str) -> bool:
    try:
        supabase.table("medical_reports").update({"analysis_status": "processing"}).eq("id", report_id).execute()
        row = supabase.table("medical_reports").select("*").eq("id", report_id).maybe_single().execute().data
        if not row or not row.get("file_url"):
            raise ValueError("The stored report could not be found.")
        file_bytes = download_file(settings.reports_bucket, row["file_url"])
        extracted_text = extract_report_text(file_bytes, row.get("file_type") or "")
        if not extracted_text:
            raise ValueError("No readable text was found in the stored report.")

        analysis = analyze_report(extracted_text)
        if not isinstance(analysis, dict):
            raise RuntimeError("The report agent returned an invalid result.")
        supabase.table("medical_reports").update({
            "analysis_status": "completed",
            "extracted_text": extracted_text,
            "analysis_result": analysis,
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", report_id).execute()
        return True
    except ValueError as exc:
        _mark_report_failed(report_id, str(exc))
        return False
    except Exception as exc:
        logger.error("Report analysis failed (%s).", type(exc).__name__)
        _mark_report_failed(report_id, "Report analysis failed. Retry or contact support.")
        return False


def _mark_report_failed(report_id: str, message: str) -> None:
    try:
        supabase.table("medical_reports").update({
            "analysis_status": "failed",
            "analysis_result": {"status": "failed", "message": message},
        }).eq("id", report_id).execute()
    except Exception as exc:
        logger.error("Unable to persist failed report status (%s).", type(exc).__name__)


@router.post("/{report_id}/analyze", status_code=202)
def analyze_report_endpoint(
    report_id: str,
    user: CurrentUser = Depends(get_current_user),
):
    row = supabase.table("medical_reports").select("*").eq("id", report_id).maybe_single().execute().data
    if not row:
        raise HTTPException(status_code=404, detail="Medical report not found.")
    try:
        require_patient_access(user, UUID(row["patient_id"]))
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Report has an invalid patient reference.") from exc
    if row.get("analysis_status") == "processing":
        return {"report_id": report_id, "status": "processing"}
    if row.get("analysis_status") == "completed":
        return {"report_id": report_id, "status": "completed", "analysis": row.get("analysis_result"), "record": row}
    supabase.table("medical_reports").update({"analysis_status": "processing"}).eq("id", report_id).execute()
    try:
        job = enqueue_analysis_job("report", report_id, str(row["patient_id"]))
    except Exception as exc:
        supabase.table("medical_reports").update({"analysis_status": "failed"}).eq("id", report_id).execute()
        logger.error("Unable to enqueue report analysis (%s).", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Report analysis could not be queued. Please retry.") from exc
    return {"report_id": report_id, "job_id": job["id"], "status": job["status"]}


@router.get("/{report_id}")
def get_report(report_id: str, user: CurrentUser = Depends(get_current_user)):
    row = supabase.table("medical_reports").select("*").eq("id", report_id).maybe_single().execute().data
    if not row:
        raise HTTPException(status_code=404, detail="Medical report not found.")
    require_patient_access(user, UUID(row["patient_id"]))
    return row


@router.get("/{report_id}/download")
def download_report(report_id: str, user: CurrentUser = Depends(get_current_user)):
    result = supabase.table("medical_reports").select("patient_id,file_url").eq("id", report_id).maybe_single().execute()
    row = result.data
    if not row:
        raise HTTPException(status_code=404, detail="Medical report not found.")
    require_patient_access(user, UUID(row["patient_id"]))
    url = create_signed_url(settings.reports_bucket, row["file_url"])
    if not url:
        raise HTTPException(status_code=503, detail="Unable to create a secure report link.")
    return {"url": url, "expires_in": 3600}
