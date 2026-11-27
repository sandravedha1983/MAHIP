import re
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    full_name: str
    role: Literal["patient", "doctor"] = "patient"


class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        email = value.strip()
        pattern = (
            r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+"
            r"@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
            r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+"
        )
        local_part = email.split("@", maxsplit=1)[0]
        if (
            not local_part
            or local_part.startswith(".")
            or local_part.endswith(".")
            or ".." in local_part
            or not re.fullmatch(pattern, email)
        ):
            raise ValueError("A valid email address is required.")
        return email


class AuthResponse(BaseModel):
    access_token: str | None = None
    refresh_token: str | None = None
    user_id: str | None = None
    role: str | None = None
    message: str


class OAuthCompleteRequest(BaseModel):
    role: Literal["patient", "doctor"] = "patient"
