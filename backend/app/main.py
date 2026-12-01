from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import get_settings
from app.api import health, auth, patients, doctors, appointments, reports, images, cases, orchestrator, agent_logs, admin, doctor_patients
from app.api import rag
settings = get_settings()

FRONTEND_ORIGINS = [
    origin.strip()
    for origin in settings.cors_origins.split(",")
    if origin.strip()
]

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Multi-Agent Healthcare Intelligence Platform backend.",
)

# Compatibility for callers that previously imported a module-level ASGI
# wrapper and accessed its application as ``app.app``.
app.app = app

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(patients.router)
app.include_router(doctors.router)
app.include_router(appointments.router)
app.include_router(reports.router)
app.include_router(images.router)
app.include_router(cases.router)
app.include_router(orchestrator.router)
app.include_router(agent_logs.router)
app.include_router(admin.router)
app.include_router(rag.router)
app.include_router(doctor_patients.router)

@app.get("/")
def root():
    return {
        "message": "MAHIP Backend is running",
        "status": "success",
        "docs": "/docs",
    }


# Wrapping the complete ASGI app ensures CORS headers are also applied to
# unhandled server-error responses, not only successful and validation routes.
app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
