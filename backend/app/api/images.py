import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.core.config import get_settings
from app.db.supabase import supabase
from app.services.storage import upload_file, download_file, create_signed_url
from app.agents.image_agent import analyze_image
from app.core.security import CurrentUser, get_current_user, require_patient_access, get_approved_doctor_id

settings = get_settings()
MAX_IMAGE_BYTES = 10 * 1024 * 1024

router = APIRouter(
    prefix="/images",
    tags=["Medical Images"],
)


@router.get("/patient/{patient_id}")
def list_patient_images(patient_id: UUID, user: CurrentUser = Depends(get_current_user)):
    require_patient_access(user, patient_id)
    return supabase.table("medical_images").select("*").eq("patient_id", str(patient_id)).order("uploaded_at", desc=True).execute().data or []


@router.post("/upload")
async def upload_image(
    patient_id: str = Form(...),
    consultation_id: str | None = Form(default=None),
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
):
    try:
        require_patient_access(user, UUID(patient_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="patient_id must be a valid UUID.") from exc
    allowed = {
        "image/png",
        "image/jpeg",
        "image/jpg",
    }

    if file.content_type not in allowed:
        raise HTTPException(
            status_code=400,
            detail="Only PNG/JPEG images are supported.",
        )

    content = await file.read()

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Uploaded image is empty.",
        )
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Medical images must be 10 MB or smaller.")

    path = upload_file(
    settings.images_bucket,
    patient_id,
    file.filename or "xray.png",
    content,
    file.content_type,
    )

    doctor_id = get_approved_doctor_id(user)
    if consultation_id:
        consultation = supabase.table("clinical_consultations").select("id,patient_id,doctor_id").eq("id", consultation_id).maybe_single().execute().data
        if not consultation or str(consultation.get("patient_id")) != patient_id or (doctor_id and str(consultation.get("doctor_id")) != doctor_id):
            raise HTTPException(status_code=403, detail="The consultation is not authorized for this patient.")
    row = {
        "patient_id": patient_id,
        "file_name": file.filename or "xray",
        "file_url": path,
        "image_type": "chest_xray",
        "analysis_status": "pending",
        "doctor_id": doctor_id,
        "consultation_id": consultation_id,
    }

    result = (
        supabase
        .table("medical_images")
        .insert(row)
        .execute()
    )

    if not result.data:
        raise HTTPException(
            status_code=400,
            detail="Unable to save image.",
        )

    return result.data[0]


@router.post("/{image_id}/analyze")
async def analyze_uploaded_image(image_id: str, user: CurrentUser = Depends(get_current_user)):
    # Get image record
    result = (
        supabase
        .table("medical_images")
        .select("*")
        .eq("id", image_id)
        .single()
        .execute()
    )

    if not result.data:
        raise HTTPException(
            status_code=404,
            detail="Medical image not found.",
        )

    image_record = result.data
    try:
        require_patient_access(user, UUID(image_record["patient_id"]))
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Image has an invalid patient reference.") from exc
    storage_path = image_record["file_url"]

    try:
        # Download from private Supabase Storage
        image_bytes = download_file(
            settings.images_bucket,
            storage_path,
        )

        # Create temporary local file
        suffix = Path(
            image_record.get("file_name", "xray.jpg")
        ).suffix or ".jpg"

        with tempfile.NamedTemporaryFile(
            delete=False,
            suffix=suffix,
        ) as temp_file:
            temp_file.write(image_bytes)
            temp_path = temp_file.name

        # Update status
        supabase.table("medical_images").update({
            "analysis_status": "processing"
        }).eq("id", image_id).execute()

        # Run AI image agent
        analysis = analyze_image(temp_path)

        # Save result
        update_data = {
            "analysis_status": "completed",
            "analysis_result": analysis,
        }

        updated = (
            supabase
            .table("medical_images")
            .update(update_data)
            .eq("id", image_id)
            .execute()
        )

        Path(temp_path).unlink(missing_ok=True)

        return {
            "image_id": image_id,
            "status": "completed",
            "analysis": analysis,
            "record": updated.data[0] if updated.data else None,
        }

    except FileNotFoundError as exc:
        supabase.table("medical_images").update({
            "analysis_status": "pending"
        }).eq("id", image_id).execute()

        raise HTTPException(
            status_code=503,
            detail="The stored image is unavailable for analysis.",
        )

    except Exception as exc:
        supabase.table("medical_images").update({
            "analysis_status": "failed"
        }).eq("id", image_id).execute()

        raise HTTPException(
            status_code=500,
            detail="Image analysis failed. Please try again later.",
        ) from exc


@router.get("/{image_id}/download")
def download_image(image_id: str, user: CurrentUser = Depends(get_current_user)):
    result = supabase.table("medical_images").select("patient_id,file_url").eq("id", image_id).maybe_single().execute()
    row = result.data
    if not row:
        raise HTTPException(status_code=404, detail="Medical image not found.")
    require_patient_access(user, UUID(row["patient_id"]))
    url = create_signed_url(settings.images_bucket, row["file_url"])
    if not url:
        raise HTTPException(status_code=503, detail="Unable to create a secure image link.")
    return {"url": url, "expires_in": 3600}
