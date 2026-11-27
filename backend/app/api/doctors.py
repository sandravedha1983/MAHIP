import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.security import CurrentUser, get_current_user, require_role
from app.db.supabase import supabase

router = APIRouter(prefix="/doctors", tags=["Doctors"])
logger = logging.getLogger(__name__)


class DoctorApplicationPayload(BaseModel):
    specialization: str | None = None
    qualification: str | None = None
    experience_years: int | None = None
    license_number: str | None = None
    consultation_fee: float | None = None
    bio: str | None = None


def _as_record(value):
    if value is None:
        return None
    if isinstance(value, list):
        return value[0] if value else None
    return value


@router.get("/me")
def get_my_doctor_profile(user: CurrentUser = Depends(get_current_user)):
    require_role(user, "doctor")
    user_id = str(user.profile_id)
    print("AUTH USER ID:", user_id)

    try:
        profile_result = (
            supabase.table("profiles")
            .select("id,role,full_name,email")
            .eq("id", user_id)
            .maybe_single()
            .execute()
        )
        profile = _as_record(getattr(profile_result, "data", None))
        print("PROFILE:", profile)
    except Exception as exc:
        print("PROFILE LOOKUP ERROR:", repr(exc))
        raise

    try:
        result = (
            supabase.table("doctors")
            .select(
                "id,profile_id,specialization,qualification,experience_years,license_number,"
                "consultation_fee,bio,is_available,verification_status,"
                "profiles(full_name,email)"
            )
            .eq("profile_id", user_id)
            .maybe_single()
            .execute()
        )
        doctor = _as_record(getattr(result, "data", None))
        print("DOCTOR:", doctor)
    except Exception as exc:
        print("GET /doctors/me ERROR:", repr(exc))
        raise

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor profile has not been created yet.")

    profiles = doctor.get("profiles") or {}
    if isinstance(profiles, list):
        profiles = profiles[0] if profiles else {}

    payload = {
        "id": doctor["id"],
        "profile_id": doctor["profile_id"],
        "name": profiles.get("full_name"),
        "email": profiles.get("email"),
        "specialization": doctor.get("specialization"),
        "qualification": doctor.get("qualification"),
        "experience_years": doctor.get("experience_years"),
        "license_number": doctor.get("license_number"),
        "consultation_fee": doctor.get("consultation_fee"),
        "bio": doctor.get("bio"),
        "is_available": doctor.get("is_available"),
        "verification_status": doctor.get("verification_status", "pending"),
    }
    if "review_notes" in doctor:
        payload["review_notes"] = doctor.get("review_notes")
    return payload


@router.post("")
def apply_as_doctor(payload: DoctorApplicationPayload, user: CurrentUser = Depends(get_current_user)):
    require_role(user, "doctor")

    specialization = (payload.specialization or '').strip()
    if not specialization:
        raise HTTPException(status_code=422, detail="Specialization is required.")

    if payload.experience_years is not None and payload.experience_years < 0:
        raise HTTPException(status_code=422, detail="Experience years cannot be negative.")

    if payload.consultation_fee is not None and payload.consultation_fee < 0:
        raise HTTPException(status_code=422, detail="Consultation fee cannot be negative.")

    profile_id = str(user.profile_id)
    doctor_data = {
        "profile_id": profile_id,
        "specialization": specialization,
        "qualification": payload.qualification.strip() if payload.qualification else None,
        "experience_years": payload.experience_years,
        "license_number": payload.license_number.strip() if payload.license_number else None,
        "consultation_fee": payload.consultation_fee,
        "bio": payload.bio.strip() if payload.bio else None,
        "verification_status": "pending",
        "is_available": False,
    }

    try:
        existing = (
            supabase.table("doctors")
            .select("id,verification_status,is_available")
            .eq("profile_id", profile_id)
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        logger.exception("Unable to load existing doctor profile")
        raise HTTPException(status_code=500, detail="Unable to verify your doctor profile.") from exc

    existing_record = _as_record(getattr(existing, "data", None))
    if existing_record:
        doctor_data["verification_status"] = "pending" if existing_record.get("verification_status") != "approved" else "approved"
        doctor_data["is_available"] = doctor_data["verification_status"] == "approved"
        try:
            result = (
                supabase.table("doctors")
                .update(doctor_data)
                .eq("profile_id", profile_id)
                .execute()
            )
        except Exception as exc:
            logger.exception("Unable to update doctor application")
            raise HTTPException(status_code=500, detail="Unable to update your doctor profile.") from exc
        data = _as_record(result.data)
        if data:
            return data
    else:
        try:
            result = supabase.table("doctors").insert(doctor_data).execute()
        except Exception as exc:
            logger.exception("Unable to create doctor application")
            raise HTTPException(status_code=500, detail="Unable to create your doctor profile.") from exc
        data = _as_record(result.data)
        if data:
            return data

    raise HTTPException(status_code=400, detail="Unable to save doctor profile.")


@router.get("")
def list_doctors(specialization: str | None = None):
    try:
        query = supabase.table("doctors").select(
            "id,profile_id,specialization,qualification,experience_years,"
            "consultation_fee,bio,is_available,verification_status,profiles(full_name,email)"
        )
        if specialization:
            query = query.ilike("specialization", f"%{specialization}%")
        result = query.execute()
    except Exception as exc:
        logger.exception("Unable to retrieve doctor directory")
        raise HTTPException(status_code=500, detail="Unable to load doctors.") from exc

    doctors = result.data or []
    visible = [
        doctor for doctor in doctors
        if doctor.get("verification_status") == "approved" and doctor.get("is_available") is True
    ]

    return [
        {
            "id": doctor["id"],
            "profile_id": doctor["profile_id"],
            "name": (doctor.get("profiles") or {}).get("full_name"),
            "email": (doctor.get("profiles") or {}).get("email"),
            "specialization": doctor.get("specialization"),
            "qualification": doctor.get("qualification"),
            "experience_years": doctor.get("experience_years"),
            "consultation_fee": doctor.get("consultation_fee"),
            "bio": doctor.get("bio"),
            "is_available": doctor.get("is_available", False),
        }
        for doctor in visible
    ]
