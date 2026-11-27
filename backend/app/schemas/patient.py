from datetime import date
from uuid import UUID

from pydantic import BaseModel


class PatientCreate(BaseModel):
    profile_id: UUID | None = None
    full_name: str | None = None
    date_of_birth: date | None = None
    gender: str | None = None
    phone_number: str | None = None
    address: str | None = None
    blood_group: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    allergies: str | None = None
    known_allergies: str | None = None
    existing_medical_conditions: str | None = None
    current_medications: str | None = None
    medical_history: str | None = None


class PatientResponse(PatientCreate):
    id: UUID
