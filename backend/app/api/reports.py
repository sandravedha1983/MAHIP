from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.core.config import get_settings
from app.db.supabase import supabase
from app.services.report_service import extract_pdf_text
from app.agents.report_agent import analyze_report
from app.services.storage import upload_file, create_signed_url
from app.core.security import CurrentUser, get_current_user, require_patient_access, get_approved_doctor_id

settings = get_settings()
MAX_REPORT_BYTES = 10 * 1024 * 1024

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
    }

    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400,
            detail="Only PDF or TXT medical reports are supported.",
        )

    content = await file.read()

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Uploaded report is empty.",
        )
    if len(content) > MAX_REPORT_BYTES:
        raise HTTPException(status_code=413, detail="Medical reports must be 10 MB or smaller.")

    filename = file.filename or "medical_report.pdf"

    path = upload_file(
        settings.reports_bucket,
        patient_id,
        filename,
        content,
    )

    extracted = ""

    if filename.lower().endswith(".pdf"):
        try:
            extracted = extract_pdf_text(content)
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Unable to extract PDF text: {exc}",
            )

    elif filename.lower().endswith(".txt"):
        extracted = content.decode(
            "utf-8",
            errors="ignore",
        ).strip()

    doctor_id = get_approved_doctor_id(user)
    if consultation_id:
        consultation = supabase.table("clinical_consultations").select("id,patient_id,doctor_id").eq("id", consultation_id).maybe_single().execute().data
        if not consultation or str(consultation.get("patient_id")) != patient_id or (doctor_id and str(consultation.get("doctor_id")) != doctor_id):
            raise HTTPException(status_code=403, detail="The consultation is not authorized for this patient.")
    row = {
        "patient_id": patient_id,
        "file_name": filename,
        "file_url": path,
        "file_type": file.content_type,
        "extracted_text": extracted,
        "analysis_status": "pending",
        "doctor_id": doctor_id,
        "consultation_id": consultation_id,
    }

    result = (
        supabase
        .table("medical_reports")
        .insert(row)
        .execute()
    )

    if not result.data:
        raise HTTPException(
            status_code=400,
            detail="Unable to save report.",
        )

    return result.data[0]


@router.post("/{report_id}/analyze")
def analyze_report_endpoint(report_id: str, user: CurrentUser = Depends(get_current_user)):

    result = (
        supabase
        .table("medical_reports")
        .select("*")
        .eq("id", report_id)
        .single()
        .execute()
    )

    if not result.data:
        raise HTTPException(
            status_code=404,
            detail="Medical report not found.",
        )

    row = result.data
    try:
        require_patient_access(user, UUID(row["patient_id"]))
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Report has an invalid patient reference.") from exc
    extracted_text = row.get("extracted_text", "")

    if not extracted_text.strip():
        raise HTTPException(
            status_code=400,
            detail="No extractable text found in this report.",
        )

    # Mark as processing
    supabase.table("medical_reports").update({
        "analysis_status": "processing"
    }).eq("id", report_id).execute()

    try:
        # Run the Medical Report Agent
        analysis = analyze_report(extracted_text)

        # Save the structured analysis
        updated = (
            supabase
            .table("medical_reports")
            .update({
                "analysis_status": "completed",
                "analysis_result": analysis,
            })
            .eq("id", report_id)
            .execute()
        )

        return {
            "report_id": report_id,
            "status": "completed",
            "analysis": analysis,
            "record": updated.data[0] if updated.data else None,
        }

    except Exception as exc:

        supabase.table("medical_reports").update({
            "analysis_status": "failed"
        }).eq("id", report_id).execute()

        raise HTTPException(status_code=500, detail="Report analysis failed. Please try again later.") from exc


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
