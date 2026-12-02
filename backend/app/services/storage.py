
import logging
from pathlib import Path
from uuid import uuid4

from app.db.supabase import supabase

logger = logging.getLogger(__name__)

CONTENT_TYPES = {
    "application/pdf": "application/pdf",
    "text/plain": "text/plain",
    "image/png": "image/png",
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
}


class StorageError(RuntimeError):
    """A private Supabase Storage operation failed."""


def upload_file(
    bucket: str,
    patient_id: str,
    filename: str,
    content: bytes,
    content_type: str,
) -> str:
    safe_name = Path(filename.replace("\\", "/")).name.replace(" ", "_")
    path = f"{patient_id}/{uuid4()}_{safe_name}"

    normalized_type = CONTENT_TYPES.get((content_type or "").lower())
    if not normalized_type:
        raise ValueError("Unsupported medical file type.")

    try:
        supabase.storage.from_(bucket).upload(
            path,
            content,
            {
                "content-type": normalized_type,
                "upsert": "false",
            },
        )
    except Exception as exc:
        logger.error("Supabase storage upload failed (%s).", type(exc).__name__)
        raise StorageError("Unable to save the uploaded file.") from exc

    return path


def download_file(bucket: str, path: str) -> bytes:
    """Download a private-storage file using the server-side Supabase client."""
    try:
        content = supabase.storage.from_(bucket).download(path)
    except Exception as exc:
        logger.error("Supabase storage download failed (%s).", type(exc).__name__)
        raise StorageError("Unable to retrieve the stored file.") from exc
    if not isinstance(content, bytes) or not content:
        raise StorageError("The stored file is empty or invalid.")
    return content


def delete_file(bucket: str, path: str) -> None:
    """Remove a just-uploaded object when its database row cannot be saved."""
    try:
        supabase.storage.from_(bucket).remove([path])
    except Exception as exc:
        logger.error("Supabase storage cleanup failed (%s).", type(exc).__name__)


def create_signed_url(bucket: str, path: str, expires_in: int = 3600) -> str:
    result = supabase.storage.from_(bucket).create_signed_url(path, expires_in)
    return result.get("signedURL") or result.get("signed_url") or ""
