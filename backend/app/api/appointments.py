
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.security import (
    CurrentUser,
    get_approved_doctor_id,
    get_current_user,
    require_patient_access,
    require_role,
)
from app.db.supabase import supabase
from app.schemas.appointment import AppointmentCreate

router = APIRouter(prefix="/appointments", tags=["Appointments"])
logger = logging.getLogger(__name__)


class AppointmentStatusUpdate(BaseModel):
    status: Literal["confirmed", "cancelled"]


def _first_record(value):
    if value is None:
        return None
    if isinstance(value, list):
        return value[0] if value else None
    return value


@router.post("")
def create_appointment(
    payload: AppointmentCreate,
    user: CurrentUser = Depends(get_current_user),
):
    require_role(user, "patient")
    require_patient_access(user, payload.patient_id)

    try:
        doctor_result = (
            supabase.table("doctors")
            .select("id,profile_id,is_available,verification_status")
            .eq("id", str(payload.doctor_id))
            .maybe_single()
            .execute()
        )
        doctor = _first_record(getattr(doctor_result, "data", None))

    except Exception as exc:
        logger.exception("Unable to validate appointment doctor")
        raise HTTPException(
            status_code=500,
            detail="Unable to validate the selected doctor.",
        ) from exc

    if not doctor:
        raise HTTPException(
            status_code=404,
            detail="Selected doctor was not found.",
        )

    if doctor["profile_id"] == str(user.profile_id):
        raise HTTPException(
            status_code=422,
            detail="You cannot book an appointment with yourself.",
        )

    if (
        doctor.get("verification_status") != "approved"
        or not doctor.get("is_available")
    ):
        raise HTTPException(
            status_code=422,
            detail="Selected doctor is not currently available.",
        )

    try:
        result = (
            supabase.table("appointments")
            .insert(payload.model_dump(mode="json"))
            .execute()
        )

    except Exception as exc:
        logger.exception("Unable to create appointment")
        raise HTTPException(
            status_code=500,
            detail="Unable to create appointment.",
        ) from exc

    if not result.data:
        raise HTTPException(
            status_code=400,
            detail="Unable to create appointment.",
        )

    return result.data[0]


@router.get("/patient/{patient_id}")
def patient_appointments(
    patient_id: str,
    user: CurrentUser = Depends(get_current_user),
):
    require_patient_access(user, patient_id)

    try:
        result = (
            supabase.table("appointments")
            .select("*")
            .eq("patient_id", patient_id)
            .order("appointment_date")
            .execute()
        )
        return result.data or []

    except Exception as exc:
        logger.exception("Unable to load patient appointments")
        raise HTTPException(
            status_code=500,
            detail="Unable to load patient appointments.",
        ) from exc


@router.get("/doctor")
def doctor_appointments(
    user: CurrentUser = Depends(get_current_user),
):
    require_role(user, "doctor")
    doctor_id = get_approved_doctor_id(user)

    try:
        result = (
            supabase.table("appointments")
            .select("*")
            .eq("doctor_id", doctor_id)
            .order("appointment_date")
            .order("appointment_time")
            .execute()
        )

        appointments = result.data or []

        if not appointments:
            return []

        patient_ids = list({
            str(appointment["patient_id"])
            for appointment in appointments
        })

        # Retrieve patient records and their linked profile IDs.
        patient_result = (
            supabase.table("patients")
            .select("id,full_name,profile_id")
            .in_("id", patient_ids)
            .execute()
        )

        patients = patient_result.data or []

        # Retrieve names from profiles where patients.full_name is empty.
        profile_ids = list({
            str(patient["profile_id"])
            for patient in patients
            if patient.get("profile_id")
        })

        profile_names = {}

        if profile_ids:
            profile_result = (
                supabase.table("profiles")
                .select("id,full_name")
                .in_("id", profile_ids)
                .execute()
            )

            profile_names = {
                str(profile["id"]): profile.get("full_name") or "Patient"
                for profile in (profile_result.data or [])
            }

        # Prefer patients.full_name; fall back to profiles.full_name.
        patient_names = {
            str(patient["id"]): (
                patient.get("full_name")
                or profile_names.get(
                    str(patient.get("profile_id")),
                    "Patient",
                )
            )
            for patient in patients
        }

        return [
            {
                **appointment,
                "patient_name": patient_names.get(
                    str(appointment["patient_id"]),
                    "Patient",
                ),
            }
            for appointment in appointments
        ]

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception(
            "Unable to load appointments for approved doctor"
        )
        raise HTTPException(
            status_code=500,
            detail="Unable to load your appointments.",
        ) from exc


@router.patch("/{appointment_id}/status")
def update_appointment_status(
    appointment_id: str,
    payload: AppointmentStatusUpdate,
    user: CurrentUser = Depends(get_current_user),
):
    require_role(user, "doctor")
    doctor_id = get_approved_doctor_id(user)

    try:
        existing_result = (
            supabase.table("appointments")
            .select("id,status")
            .eq("id", appointment_id)
            .eq("doctor_id", doctor_id)
            .maybe_single()
            .execute()
        )

        appointment = _first_record(
            getattr(existing_result, "data", None)
        )

        if not appointment:
            raise HTTPException(
                status_code=404,
                detail="Appointment not found for this doctor.",
            )

        current_status = appointment.get("status")

        if current_status not in {"scheduled", "confirmed"}:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Cannot change an appointment with "
                    f"status '{current_status}'."
                ),
            )

        if current_status == payload.status:
            return {
                "id": appointment_id,
                "status": current_status,
                "message": "Appointment already has this status.",
            }

        update_result = (
            supabase.table("appointments")
            .update({"status": payload.status})
            .eq("id", appointment_id)
            .eq("doctor_id", doctor_id)
            .eq("status", current_status)
            .execute()
        )

        if not update_result.data:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Appointment changed before the update. "
                    "Refresh and try again."
                ),
            )

        return update_result.data[0]

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception("Unable to update appointment status")
        raise HTTPException(
            status_code=500,
            detail="Unable to update appointment status.",
        ) from exc
