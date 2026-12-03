import logging
from dataclasses import dataclass
from uuid import UUID

from fastapi import Header, HTTPException

from app.db import supabase as supabase_module

logger = logging.getLogger(__name__)


def _as_row(value):
    if value is None:
        return None
    if isinstance(value, list):
        return value[0] if value else None
    return value


@dataclass(frozen=True)
class CurrentUser:
    profile_id: UUID
    role: str


def get_current_user(authorization: str | None = Header(default=None)) -> CurrentUser:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authentication is required.")

    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Authentication is required.")

    try:
        auth_response = supabase_module.supabase.auth.get_user(token)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token.") from exc

    user = getattr(auth_response, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired access token.")

    try:
        profile_id = UUID(str(user.id))
        result = (
            supabase_module.supabase.table("profiles")
            .select("id,role")
            .eq("id", str(profile_id))
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        # Keep diagnostic context useful without logging the request, access
        # token, profile identifier, or any response payload.
        logger.error(
            "Unable to resolve authenticated profile "
            "(exception_type=%s, status=%s, code=%s).",
            type(exc).__name__,
            getattr(exc, "status_code", getattr(exc, "status", None)),
            getattr(exc, "code", None),
        )
        raise HTTPException(status_code=500, detail="Unable to resolve authenticated profile.") from exc

    profile = _as_row(getattr(result, "data", None))
    if not profile:
        raise HTTPException(status_code=403, detail="An active MAHIP profile is required.")

    role = profile.get("role")
    if role not in {"patient", "doctor", "admin"}:
        raise HTTPException(status_code=403, detail="The profile does not have an allowed role.")

    return CurrentUser(profile_id=profile_id, role=role)


def require_role(user: CurrentUser, *roles: str) -> None:
    if user.role not in roles:
        raise HTTPException(status_code=403, detail="You are not authorized to perform this action.")


def get_approved_doctor_id(user: CurrentUser) -> str | None:
    if user.role != "doctor":
        return None
    result = (supabase_module.supabase.table("doctors").select("id,verification_status")
              .eq("profile_id", str(user.profile_id)).maybe_single().execute())
    doctor = _as_row(getattr(result, "data", None))
    if not doctor or doctor.get("verification_status") != "approved":
        raise HTTPException(status_code=403, detail="Doctor approval is required for clinical records.")
    return str(doctor["id"])


def require_patient_access(user: CurrentUser, patient_id: UUID) -> dict:
    try:
        patient = _as_row(
            (
                supabase_module.supabase.table("patients")
                .select("id,profile_id")
                .eq("id", str(patient_id))
                .maybe_single()
                .execute()
            ).data
        )
    except Exception as exc:
        logger.error("Unable to validate patient access (%s).", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Unable to validate patient access.") from exc

    if not patient:
        raise HTTPException(status_code=404, detail="Patient record not found.")

    if user.role == "admin" or (user.role == "patient" and patient["profile_id"] == str(user.profile_id)):
        return patient

    if user.role == "doctor":
        try:
            doctor_result = (
                supabase_module.supabase.table("doctors")
                .select("id,verification_status")
                .eq("profile_id", str(user.profile_id))
                .maybe_single()
                .execute()
            )
            doctor = _as_row(getattr(doctor_result, "data", None))
            if doctor and doctor.get("verification_status") == "approved":
                appointments = (
                    supabase_module.supabase.table("appointments")
                    .select("id")
                    .eq("patient_id", str(patient_id))
                    .eq("doctor_id", doctor["id"])
                    .eq("status", "confirmed")
                    .limit(1)
                    .execute()
                    .data
                )
                cases = (
                    supabase_module.supabase.table("cases")
                    .select("id")
                    .eq("patient_id", str(patient_id))
                    .eq("doctor_id", doctor["id"])
                    .limit(1)
                    .execute()
                    .data
                )
                if appointments or cases:
                    return patient
                relationships = (
                    supabase_module.supabase.table("doctor_patient_relationships")
                    .select("id")
                    .eq("doctor_id", doctor["id"])
                    .eq("patient_id", str(patient_id))
                    .eq("relationship_status", "active")
                    .limit(1)
                    .execute()
                    .data
                )
                if relationships:
                    return patient
        except Exception as exc:
            logger.error("Unable to validate doctor patient assignment (%s).", type(exc).__name__)
            raise HTTPException(status_code=500, detail="Unable to validate patient access.") from exc

    raise HTTPException(status_code=403, detail="You are not authorized to access this patient.")
