from fastapi import APIRouter, Header, HTTPException
from supabase_auth.errors import AuthApiError

from app.db.supabase import supabase, supabase_public
from app.schemas.auth import AuthResponse, LoginRequest, OAuthCompleteRequest, SignupRequest

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _session_response(user_id: str, access_token: str | None, refresh_token: str | None, message: str):
    return AuthResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user_id=user_id,
        role=_profile_role(user_id),
        message=message,
    )


@router.post("/signup", response_model=AuthResponse)
def signup(payload: SignupRequest):
    try:
        response = supabase_public.auth.sign_up({
            "email": payload.email,
            "password": payload.password,
            "options": {
                "data": {
                    "full_name": payload.full_name,
                    "role": payload.role,
                }
            },
        })
    except AuthApiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not response.user:
        raise HTTPException(status_code=400, detail="Signup failed.")

    try:
        supabase.table("profiles").update(
            {"role": payload.role}
        ).eq("id", str(response.user.id)).execute()
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Unable to assign the requested account role.",
        ) from exc

    session = response.session
    role = _profile_role(response.user.id)
    return _session_response(
        str(response.user.id), session.access_token if session else None,
        session.refresh_token if session else None,
        "Signup successful. Confirm email if required.",
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest):
    try:
        response = supabase_public.auth.sign_in_with_password({
            "email": payload.email,
            "password": payload.password,
        })
    except AuthApiError as exc:
        raise HTTPException(status_code=401, detail="Invalid credentials.") from exc

    if not response.user or not response.session:
        raise HTTPException(status_code=401, detail="Invalid credentials.")

    role = _profile_role(response.user.id)
    return AuthResponse(
        access_token=response.session.access_token,
        refresh_token=response.session.refresh_token,
        user_id=str(response.user.id),
        role=role,
        message="Login successful.",
    )


@router.post("/oauth/complete", response_model=AuthResponse)
def complete_oauth(payload: OAuthCompleteRequest, authorization: str | None = Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authentication is required.")
    token = authorization.split(" ", 1)[1].strip()
    try:
        auth_response = supabase_public.auth.get_user(token)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired OAuth session.") from exc
    user = getattr(auth_response, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired OAuth session.")

    user_id = str(user.id)
    profile = None
    try:
        profile_result = supabase.table("profiles").select("id,role,full_name,email").eq("id", user_id).maybe_single().execute()
        profile = getattr(profile_result, "data", None)
        if isinstance(profile, list):
            profile = profile[0] if profile else None
        if not profile:
            metadata = getattr(user, "user_metadata", {}) or {}
            supabase.table("profiles").insert({
                "id": user_id,
                "full_name": metadata.get("full_name") or metadata.get("name") or "",
                "email": getattr(user, "email", None),
                "role": payload.role,
            }).execute()
            profile = {"id": user_id, "role": payload.role}
        elif profile.get("role") not in {"patient", "doctor", "admin"}:
            raise HTTPException(status_code=403, detail="The profile does not have an allowed role.")

        # A pre-existing role always wins. Only a new OAuth profile may select
        # the two public roles; admin is never assignable through this endpoint.
        role = profile["role"]
        if role == "patient" and payload.role == "doctor":
            existing_patient = supabase.table("patients").select("id").eq("profile_id", user_id).maybe_single().execute()
            if not getattr(existing_patient, "data", None):
                supabase.table("profiles").update({"role": "doctor"}).eq("id", user_id).execute()
                role = "doctor"
        if role == "doctor":
            doctor = supabase.table("doctors").select("id").eq("profile_id", user_id).maybe_single().execute()
            if not getattr(doctor, "data", None):
                supabase.table("doctors").insert({
                    "profile_id": user_id,
                    "specialization": "Pending application",
                    "verification_status": "pending",
                    "is_available": False,
                }).execute()
        elif role == "patient":
            patient = supabase.table("patients").select("id").eq("profile_id", user_id).maybe_single().execute()
            if not getattr(patient, "data", None):
                supabase.table("patients").insert({"profile_id": user_id, "patient_type": "registered"}).execute()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to provision the OAuth profile.") from exc

    return _session_response(user_id, token, None, "OAuth sign-in completed.")


def _profile_role(profile_id: str) -> str:
    try:
        result = (
            supabase.table("profiles")
            .select("role")
            .eq("id", str(profile_id))
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to resolve account role.") from exc

    profile = getattr(result, "data", None)
    if not profile or profile.get("role") not in {"patient", "doctor", "admin"}:
        raise HTTPException(status_code=403, detail="An active MAHIP profile is required.")
    return profile["role"]
