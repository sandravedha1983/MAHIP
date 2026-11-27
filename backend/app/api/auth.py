from fastapi import APIRouter, HTTPException
from supabase_auth.errors import AuthApiError

from app.db.supabase import supabase, supabase_public
from app.schemas.auth import AuthResponse, LoginRequest, SignupRequest

router = APIRouter(prefix="/auth", tags=["Authentication"])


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
    return AuthResponse(
        access_token=session.access_token if session else None,
        refresh_token=session.refresh_token if session else None,
        user_id=str(response.user.id),
        role=role,
        message="Signup successful. Confirm email if required.",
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
