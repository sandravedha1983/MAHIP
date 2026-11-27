from datetime import date
from pydantic import BaseModel, Field


class WalkInPatientCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    date_of_birth: date | None = None
    gender: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    medical_history: str | None = None
    allergies: str | None = None
    existing_conditions: str | None = None
    current_medications: str | None = None
    initial_observations: str | None = None
    confirm_possible_duplicate: bool = False


class ConsultationCreate(BaseModel):
    symptoms: str = ""
    medical_history: str = ""
    clinical_notes: str = ""
    recommendations: str = ""
    follow_up_date: date | None = None
    case_id: str | None = None


class LinkPatientCreate(BaseModel):
    patient_id: str
    consent_note: str | None = None
