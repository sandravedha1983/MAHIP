import logging

from fastapi import APIRouter, Depends, HTTPException

from app.core.security import CurrentUser, get_current_user, require_role
from app.db.supabase import supabase

router = APIRouter(prefix="/admin", tags=["Admin"])
logger = logging.getLogger(__name__)


def _as_record(value):
    if value is None:
        return None
    if isinstance(value, list):
        return value[0] if value else None
    return value


@router.get("/dashboard")
def admin_dashboard(user: CurrentUser = Depends(get_current_user)):
    require_role(user, "admin")

    try:
        patients = supabase.table("patients").select("id").execute().data or []
        doctors = supabase.table("doctors").select("id").execute().data or []
        pending = supabase.table("doctors").select("id").eq("verification_status", "pending").execute().data or []
        approved = supabase.table("doctors").select("id").eq("verification_status", "approved").execute().data or []
        rejected = supabase.table("doctors").select("id").eq("verification_status", "rejected").execute().data or []
    except Exception as exc:
        logger.exception("Unable to load admin dashboard")
        raise HTTPException(status_code=500, detail="Unable to load admin dashboard.") from exc

    return {
        "stats": {
            "patients": len(patients),
            "doctors": len(doctors),
            "pending_doctors": len(pending),
            "approved_doctors": len(approved),
            "rejected_doctors": len(rejected),
        }
    }


@router.get("/doctors")
def list_doctor_applications(user: CurrentUser = Depends(get_current_user)):
    require_role(user, "admin")

    try:
        result = (
            supabase.table("doctors")
            .select(
                "id,profile_id,specialization,qualification,experience_years,license_number,"
                "consultation_fee,bio,is_available,verification_status,updated_at,"
                "profiles(full_name,email)"
            )
            .order("updated_at", desc=True)
            .execute()
        )
    except Exception as exc:
        logger.exception("Unable to load doctor applications")
        raise HTTPException(status_code=500, detail="Unable to load doctor applications.") from exc

    items = result.data or []
    doctor_items = []
    for doctor in items:
        payload = {
            "id": doctor["id"],
            "profile_id": doctor["profile_id"],
            "full_name": (doctor.get("profiles") or {}).get("full_name") or "Unknown doctor",
            "email": (doctor.get("profiles") or {}).get("email") or "No email",
            "specialization": doctor.get("specialization"),
            "qualification": doctor.get("qualification"),
            "experience_years": doctor.get("experience_years"),
            "license_number": doctor.get("license_number"),
            "consultation_fee": doctor.get("consultation_fee"),
            "bio": doctor.get("bio"),
            "is_available": doctor.get("is_available"),
            "verification_status": doctor.get("verification_status", "pending"),
            "updated_at": doctor.get("updated_at"),
        }
        if "review_notes" in doctor:
            payload["review_notes"] = doctor.get("review_notes")
        doctor_items.append(payload)

    return doctor_items


@router.post("/doctors/{doctor_id}/review")
def review_doctor_application(doctor_id: str, payload: dict, user: CurrentUser = Depends(get_current_user)):
    require_role(user, "admin")

    decision = str(payload.get("decision", "")).strip().lower()
    if decision not in {"approved", "rejected"}:
        raise HTTPException(status_code=422, detail="Decision must be 'approved' or 'rejected'.")

    notes = payload.get("notes")
    try:
        doctor_result = (
            supabase.table("doctors")
            .select("id,profile_id")
            .eq("id", doctor_id)
            .maybe_single()
            .execute()
        )
        doctor = _as_record(getattr(doctor_result, "data", None))
    except Exception as exc:
        logger.exception("Unable to resolve doctor record")
        raise HTTPException(status_code=500, detail="Unable to resolve doctor record.") from exc

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor record not found.")

    try:
        update_payload = {
            "verification_status": decision,
            "is_available": decision == "approved",
        }
        if notes is not None:
            update_payload["review_notes"] = notes
        result = supabase.table("doctors").update(update_payload).eq("id", doctor_id).execute()
    except Exception as exc:
        if "review_notes" in str(exc):
            logger.warning("Doctor review_notes column missing in live schema; continuing without notes update.")
            try:
                result = supabase.table("doctors").update({
                    "verification_status": decision,
                    "is_available": decision == "approved",
                }).eq("id", doctor_id).execute()
            except Exception as retry_exc:
                logger.exception("Unable to update doctor verification status")
                raise HTTPException(status_code=500, detail="Unable to update doctor verification status.") from retry_exc
        else:
            logger.exception("Unable to update doctor verification status")
            raise HTTPException(status_code=500, detail="Unable to update doctor verification status.") from exc

    result_data = getattr(result, "data", None)
    if not result_data:
        raise HTTPException(status_code=400, detail="Unable to update doctor verification status.")

    return _as_record(result_data)
