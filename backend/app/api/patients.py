import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException


def _first_record(value):
    if value is None:
        return None
    if isinstance(value, list):
        return value[0] if value else None
    return value

from app.db.supabase import supabase
from app.core.security import CurrentUser, get_current_user, require_patient_access, require_role
from app.schemas.patient import PatientCreate, PatientResponse

router = APIRouter(prefix="/patients", tags=["Patients"])
logger = logging.getLogger(__name__)


@router.post("", response_model=PatientResponse)
def create_patient(payload: PatientCreate, user: CurrentUser = Depends(get_current_user)):
    require_role(user, "patient")

    profile_id = payload.profile_id or user.profile_id
    if profile_id != user.profile_id:
        raise HTTPException(status_code=403, detail="Patient records can only be created for your own profile.")

    try:
        existing = (
            supabase.table("patients")
            .select("*")
            .eq("profile_id", str(user.profile_id))
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        logger.exception("Unable to look up existing patient profile")
        raise HTTPException(status_code=500, detail="Unable to verify patient profile.") from exc

    existing_record = _first_record(getattr(existing, "data", None))
    if existing_record:
        return existing_record

    payload_data = payload.model_dump(mode="json", exclude_none=True)
    patient_data = {"profile_id": str(user.profile_id)}

    if payload_data.get("date_of_birth") is not None:
        patient_data["date_of_birth"] = payload_data["date_of_birth"]
    if payload_data.get("gender") is not None:
        patient_data["gender"] = payload_data["gender"]
    if payload_data.get("blood_group") is not None:
        patient_data["blood_group"] = payload_data["blood_group"]

    allergies = payload_data.get("known_allergies") or payload_data.get("allergies")
    if allergies:
        patient_data["allergies"] = allergies

    history_bits = []
    if payload_data.get("medical_history"):
        history_bits.append(payload_data["medical_history"])
    if payload_data.get("existing_medical_conditions"):
        history_bits.append(f"Existing medical conditions: {payload_data['existing_medical_conditions']}")
    if payload_data.get("current_medications"):
        history_bits.append(f"Current medications: {payload_data['current_medications']}")
    if payload_data.get("address"):
        history_bits.append(f"Address: {payload_data['address']}")
    if history_bits:
        patient_data["medical_history"] = " | ".join(history_bits)

    if payload_data.get("emergency_contact_name"):
        patient_data["emergency_contact_name"] = payload_data["emergency_contact_name"]
    if payload_data.get("emergency_contact_phone"):
        patient_data["emergency_contact_phone"] = payload_data["emergency_contact_phone"]

    profile_updates = {}
    if payload_data.get("full_name"):
        profile_updates["full_name"] = payload_data["full_name"]
    if payload_data.get("phone_number"):
        profile_updates["phone"] = payload_data["phone_number"]
    if profile_updates:
        try:
            supabase.table("profiles").update(profile_updates).eq("id", str(user.profile_id)).execute()
        except Exception as exc:
            logger.exception("Unable to update profile metadata for patient")
            raise HTTPException(status_code=500, detail="Unable to update patient profile metadata.") from exc

    try:
        result = supabase.table("patients").upsert(patient_data, on_conflict="profile_id").execute()
    except Exception as exc:
        logger.exception("Unable to save patient profile")
        raise HTTPException(status_code=500, detail="Unable to save patient profile.") from exc

    if not result.data:
        raise HTTPException(status_code=400, detail="Unable to save patient profile.")
    return result.data[0]


@router.get("/me", response_model=PatientResponse)
def get_my_patient(user: CurrentUser = Depends(get_current_user)):
    require_role(user, "patient")
    result = (
        supabase.table("patients")
        .select("*")
        .eq("profile_id", str(user.profile_id))
        .maybe_single()
        .execute()
    )
    patient = _first_record(getattr(result, "data", None))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient record has not been created.")
    return patient


@router.get("/{patient_id}", response_model=PatientResponse)
def get_patient(patient_id: UUID, user: CurrentUser = Depends(get_current_user)):
    require_patient_access(user, patient_id)
    result = (
        supabase.table("patients")
        .select("*")
        .eq("id", str(patient_id))
        .single()
        .execute()
    )
    patient = _first_record(getattr(result, "data", None))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient record not found.")
    return patient
