from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.security import CurrentUser, get_current_user, require_patient_access, require_role
from app.db.supabase import supabase
from app.schemas.doctor_patient import ConsultationCreate, LinkPatientCreate, WalkInPatientCreate

router = APIRouter(prefix="/doctor-patients", tags=["Doctor Patient Management"])


def _one(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _doctor(user: CurrentUser) -> dict:
    require_role(user, "doctor")
    result = (supabase.table("doctors").select("id,verification_status")
              .eq("profile_id", str(user.profile_id)).maybe_single().execute())
    doctor = _one(getattr(result, "data", None))
    if not doctor:
        raise HTTPException(status_code=403, detail="A doctor profile is required.")
    if doctor.get("verification_status") != "approved":
        raise HTTPException(status_code=403, detail="Doctor approval is required for patient management.")
    return doctor


def _relationship(doctor_id: str, patient_id: str) -> dict:
    result = (supabase.table("doctor_patient_relationships").select("*")
              .eq("doctor_id", doctor_id).eq("patient_id", patient_id)
              .eq("relationship_status", "active").maybe_single().execute())
    relationship = _one(getattr(result, "data", None))
    if not relationship:
        raise HTTPException(status_code=403, detail="This patient is not assigned to the doctor.")
    return relationship


def _assigned_patient_ids(doctor_id: str) -> list[str]:
    """Return relationship-assigned plus confirmed-appointment patients."""
    relationships = (
        supabase.table("doctor_patient_relationships")
        .select("patient_id")
        .eq("doctor_id", doctor_id)
        .eq("relationship_status", "active")
        .execute()
    ).data or []
    confirmed_appointments = (
        supabase.table("appointments")
        .select("patient_id")
        .eq("doctor_id", doctor_id)
        .eq("status", "confirmed")
        .execute()
    ).data or []
    return list({
        str(row["patient_id"])
        for row in [*relationships, *confirmed_appointments]
        if row.get("patient_id")
    })


@router.post("")
def create_walk_in_patient(payload: WalkInPatientCreate, user: CurrentUser = Depends(get_current_user)):
    doctor = _doctor(user)
    duplicate_query = (supabase.table("patients").select("id,record_number,full_name,contact_phone")
                       .eq("patient_type", "walk_in").ilike("full_name", payload.full_name.strip()))
    if payload.contact_phone:
        duplicate_query = duplicate_query.eq("contact_phone", payload.contact_phone.strip())
    duplicate_result = duplicate_query.limit(5).execute()
    duplicates = getattr(duplicate_result, "data", None) or []
    if duplicates and not payload.confirm_possible_duplicate:
        raise HTTPException(status_code=409, detail={"message": "A possible matching walk-in patient exists.", "matches": duplicates})

    patient_data = payload.model_dump(mode="json", exclude_none=True)
    patient_data.pop("confirm_possible_duplicate", None)
    patient_data.update({"patient_type": "walk_in", "profile_id": None, "full_name": payload.full_name.strip()})
    result = supabase.table("patients").insert(patient_data).execute()
    patient = _one(getattr(result, "data", None))
    if not patient:
        raise HTTPException(status_code=400, detail="Unable to create walk-in patient.")
    record_number = f"MAHIP-{str(patient['id']).split('-')[0].upper()}"
    updated = supabase.table("patients").update({"record_number": record_number}).eq("id", str(patient["id"])).execute()
    patient = _one(getattr(updated, "data", None)) or {**patient, "record_number": record_number}
    supabase.table("doctor_patient_relationships").upsert(
        {"doctor_id": doctor["id"], "patient_id": patient["id"], "relationship_status": "active"},
        on_conflict="doctor_id,patient_id",
    ).execute()
    return patient


@router.post("/link")
def link_registered_patient(payload: LinkPatientCreate, user: CurrentUser = Depends(get_current_user)):
    doctor = _doctor(user)
    try:
        patient_id = str(UUID(payload.patient_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="patient_id must be a valid UUID.") from exc
    patient = _one(supabase.table("patients").select("*").eq("id", patient_id).maybe_single().execute().data)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient record not found.")
    result = supabase.table("doctor_patient_relationships").upsert(
        {"doctor_id": doctor["id"], "patient_id": patient_id, "relationship_status": "active", "consent_note": payload.consent_note},
        on_conflict="doctor_id,patient_id",
    ).execute()
    return _one(getattr(result, "data", None)) or {"doctor_id": doctor["id"], "patient_id": patient_id, "relationship_status": "active"}


@router.get("")
def list_doctor_patients(
    search: str | None = Query(default=None, max_length=100),
    patient_type: str | None = Query(default=None),
    user: CurrentUser = Depends(get_current_user),
):
    doctor = _doctor(user)
    patient_ids = _assigned_patient_ids(doctor["id"])
    if not patient_ids:
        return []
    rows = supabase.table("patients").select("*").in_("id", patient_ids).order("created_at", desc=True).execute().data or []
    if patient_type:
        rows = [row for row in rows if row.get("patient_type") == patient_type]
    if search:
        term = search.lower()
        rows = [row for row in rows if term in str(row.get("full_name") or "").lower()
                or term in str(row.get("record_number") or "").lower()
                or term in str(row.get("contact_phone") or "").lower()]
    enriched = []
    for row in rows:
        patient_id = str(row["id"])
        reports = supabase.table("medical_reports").select("id").eq("patient_id", patient_id).execute().data or []
        images = supabase.table("medical_images").select("id").eq("patient_id", patient_id).execute().data or []
        consultations = (supabase.table("clinical_consultations").select("id,created_at")
                         .eq("patient_id", patient_id).eq("doctor_id", doctor["id"])
                         .order("created_at", desc=True).execute().data or [])
        cases = (supabase.table("cases").select("status,updated_at")
                 .eq("patient_id", patient_id).order("updated_at", desc=True).limit(1)
                 .execute().data or [])
        enriched.append({
            **row,
            "reports_count": len(reports),
            "images_count": len(images),
            "consultations_count": len(consultations),
            "last_consultation_at": consultations[0].get("created_at") if consultations else None,
            "latest_analysis_status": cases[0].get("status") if cases else None,
        })
    return enriched


@router.get("/{patient_id}/history")
def patient_history(patient_id: UUID, user: CurrentUser = Depends(get_current_user)):
    doctor = _doctor(user)
    require_patient_access(user, patient_id)
    patient = _one(supabase.table("patients").select("*").eq("id", str(patient_id)).maybe_single().execute().data)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient record not found.")
    consultations = supabase.table("clinical_consultations").select("*").eq("patient_id", str(patient_id)).eq("doctor_id", doctor["id"]).order("created_at", desc=True).execute().data or []
    reports = supabase.table("medical_reports").select("*").eq("patient_id", str(patient_id)).order("uploaded_at", desc=True).execute().data or []
    images = supabase.table("medical_images").select("*").eq("patient_id", str(patient_id)).order("uploaded_at", desc=True).execute().data or []
    cases = supabase.table("cases").select("*").eq("patient_id", str(patient_id)).order("created_at", desc=True).execute().data or []
    return {"patient": patient, "consultations": consultations, "reports": reports, "images": images, "cases": cases}


@router.post("/{patient_id}/consultations")
def create_consultation(patient_id: UUID, payload: ConsultationCreate, user: CurrentUser = Depends(get_current_user)):
    doctor = _doctor(user)
    require_patient_access(user, patient_id)
    row = {**payload.model_dump(mode="json", exclude_none=True), "patient_id": str(patient_id), "doctor_id": doctor["id"]}
    result = supabase.table("clinical_consultations").insert(row).execute()
    consultation = _one(getattr(result, "data", None))
    if not consultation:
        raise HTTPException(status_code=400, detail="Unable to save consultation.")
    return consultation
