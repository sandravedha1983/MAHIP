import logging
import gc
from io import BytesIO
import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

from app.core.config import get_settings
from app.db.supabase import supabase
from app.services.storage import StorageError, upload_file, download_file, delete_file, create_signed_url
from app.agents.image_agent import analyze_image
from app.core.security import CurrentUser, get_current_user, require_patient_access, get_approved_doctor_id
from app.services.analysis_jobs import enqueue_analysis_job
from app.services.memory import log_memory

settings = get_settings()
MAX_IMAGE_BYTES = 10 * 1024 * 1024
logger = logging.getLogger(__name__)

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
    image_type: str = Form(default="chest_xray"),
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
):
    try:
        require_patient_access(user, UUID(patient_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="patient_id must be a valid UUID.") from exc
    if image_type != "chest_xray":
        raise HTTPException(status_code=400, detail="This classifier supports chest X-ray images only.")
    content_type = (file.content_type or "").lower()
    allowed = {
        "image/png",
        "image/jpeg",
        "image/jpg",
    }

    if content_type not in allowed:
        raise HTTPException(
            status_code=400,
            detail="Only PNG/JPEG images are supported.",
        )

    content = await file.read(MAX_IMAGE_BYTES + 1)

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Uploaded image is empty.",
        )
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Medical images must be 10 MB or smaller.")
    try:
        with Image.open(BytesIO(content)) as image:
            expected_format = "PNG" if content_type == "image/png" else "JPEG"
            if image.format != expected_format:
                raise HTTPException(status_code=400, detail="The image content does not match its declared PNG/JPEG type.")
            image.verify()
    except (UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid PNG/JPEG image.") from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail="The uploaded image is corrupted or unreadable.") from exc

    doctor_id = get_approved_doctor_id(user)
    if consultation_id:
        consultation = supabase.table("clinical_consultations").select("id,patient_id,doctor_id").eq("id", consultation_id).maybe_single().execute().data
        if not consultation or str(consultation.get("patient_id")) != patient_id or (doctor_id and str(consultation.get("doctor_id")) != doctor_id):
            raise HTTPException(status_code=403, detail="The consultation is not authorized for this patient.")

    try:
        path = upload_file(
            settings.images_bucket,
            patient_id,
            file.filename or "xray.png",
            content,
            content_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    row = {
        "patient_id": patient_id,
        "file_name": file.filename or "xray",
        "file_url": path,
        "image_type": image_type,
        "analysis_status": "pending",
        "doctor_id": doctor_id,
        "consultation_id": consultation_id,
    }

    try:
        result = supabase.table("medical_images").insert(row).execute()
    except Exception as exc:
        delete_file(settings.images_bucket, path)
        logger.error("Unable to persist uploaded image (%s).", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Unable to save the image record.") from exc

    if not result.data:
        delete_file(settings.images_bucket, path)
        raise HTTPException(
            status_code=502,
            detail="Unable to save image.",
        )

    return result.data[0]


def _analyze_image_task(image_id: str) -> bool:
    temp_path = None
    image_bytes = None
    try:
        log_memory("before_image_task")
        supabase.table("medical_images").update({"analysis_status": "processing"}).eq("id", image_id).execute()
        image_record = supabase.table("medical_images").select("*").eq("id", image_id).maybe_single().execute().data
        if not image_record:
            raise ValueError("The stored image record could not be found.")
        storage_path = image_record.get("file_url")
        if not storage_path:
            raise ValueError("The stored image path is missing.")
        log_memory("before_image_download")
        image_bytes = download_file(settings.images_bucket, storage_path)
        log_memory("after_image_download")
        suffix = Path(image_record.get("file_name") or "xray.jpg").suffix or ".jpg"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(image_bytes)
            temp_path = temp_file.name
        del image_bytes
        image_bytes = None
        gc.collect()

        log_memory("before_image_inference")
        analysis = analyze_image(temp_path)
        log_memory("after_image_inference")
        prediction = analysis.get("prediction")
        if analysis.get("model_status") == "failed" or prediction is None:
            raise ValueError("Image inference did not produce a valid model result.")
        update_data = {
            "analysis_status": "completed",
            "analysis_result": analysis,
            "prediction": analysis,
            "confidence": analysis.get("confidence"),
            "findings": str(prediction) if prediction is not None else None,
            "model_name": "DenseNet-121",
        }
        supabase.table("medical_images").update(update_data).eq("id", image_id).execute()
        return True
    except (MemoryError, RuntimeError) as exc:
        if isinstance(exc, MemoryError) or "out of memory" in str(exc).lower():
            _mark_image_failed(image_id, "Image analysis exceeded the worker memory limit and can be retried.")
            logger.error("X-ray analysis exceeded available memory (%s).", type(exc).__name__)
            return False
        _mark_image_failed(image_id, "Image analysis failed.")
        logger.error("X-ray analysis failed (%s).", type(exc).__name__)
        return False
    except ValueError as exc:
        _mark_image_failed(image_id, str(exc))
        return False
    except FileNotFoundError:
        _mark_image_failed(image_id, "The X-ray model is unavailable.")
        logger.error("X-ray model files are missing.")
        return False
    except StorageError as exc:
        _mark_image_failed(image_id, "The stored image could not be retrieved.")
        return False
    except Exception as exc:
        _mark_image_failed(image_id, "Image analysis failed.")
        logger.error("X-ray analysis failed (%s).", type(exc).__name__)
        return False
    finally:
        image_bytes = None
        if temp_path:
            Path(temp_path).unlink(missing_ok=True)
        gc.collect()
        log_memory("after_image_task")


def _mark_image_failed(image_id: str, message: str) -> None:
    try:
        supabase.table("medical_images").update({
            "analysis_status": "failed",
            "analysis_result": {
                "status": "failed",
                "message": message,
                "clinical_note": "No image classification was produced. Clinical review is required.",
            },
        }).eq("id", image_id).execute()
    except Exception as exc:
        logger.error("Unable to persist failed X-ray status (%s).", type(exc).__name__)


@router.post("/{image_id}/analyze", status_code=202)
def analyze_uploaded_image(
    image_id: str,
    user: CurrentUser = Depends(get_current_user),
):
    image_record = supabase.table("medical_images").select("*").eq("id", image_id).maybe_single().execute().data
    if not image_record:
        raise HTTPException(status_code=404, detail="Medical image not found.")
    try:
        require_patient_access(user, UUID(image_record["patient_id"]))
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Image has an invalid patient reference.") from exc
    if image_record.get("analysis_status") == "processing":
        return {"image_id": image_id, "status": "processing"}
    if image_record.get("analysis_status") == "completed":
        return {"image_id": image_id, "status": "completed", "analysis": image_record.get("analysis_result"), "record": image_record}
    supabase.table("medical_images").update({"analysis_status": "processing"}).eq("id", image_id).execute()
    try:
        job = enqueue_analysis_job("image", image_id, str(image_record["patient_id"]))
    except Exception as exc:
        supabase.table("medical_images").update({"analysis_status": "failed"}).eq("id", image_id).execute()
        logger.error("Unable to enqueue image analysis (%s).", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Image analysis could not be queued. Please retry.") from exc
    return {"image_id": image_id, "job_id": job["id"], "status": job["status"]}


@router.get("/{image_id}")
def get_image(image_id: str, user: CurrentUser = Depends(get_current_user)):
    image_record = supabase.table("medical_images").select("*").eq("id", image_id).maybe_single().execute().data
    if not image_record:
        raise HTTPException(status_code=404, detail="Medical image not found.")
    require_patient_access(user, UUID(image_record["patient_id"]))
    return image_record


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
