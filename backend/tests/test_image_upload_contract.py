from uuid import UUID
from io import BytesIO

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app.api import images
from app.core.security import CurrentUser, get_current_user
from app.main import app


PATIENT_ID = "98f4ec66-0203-4127-a541-a48790d82dc3"


def valid_png():
    buffer = BytesIO()
    Image.new("RGB", (4, 4), color="white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_image_upload_requires_authentication():
    response = TestClient(app).post(
        "/images/upload",
        data={"patient_id": PATIENT_ID},
        files={"file": ("xray.png", valid_png(), "image/png")},
    )

    assert response.status_code == 401


def test_image_upload_denies_unassigned_patient(monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        UUID("42b29040-d10a-47c4-b0d6-433f6849b938"), "patient"
    )
    monkeypatch.setattr(
        images,
        "require_patient_access",
        lambda _user, _patient_id: (_ for _ in ()).throw(
            HTTPException(status_code=403, detail="Not authorized")
        ),
    )
    try:
        response = TestClient(app).post(
            "/images/upload",
            data={"patient_id": PATIENT_ID},
            files={"file": ("xray.png", valid_png(), "image/png")},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403


def test_authenticated_multipart_image_upload(monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        UUID("42b29040-d10a-47c4-b0d6-433f6849b938"), "patient"
    )
    monkeypatch.setattr(images, "require_patient_access", lambda _user, _patient_id: {})
    monkeypatch.setattr(images, "upload_file", lambda *_args: "patient/xray.png")
    monkeypatch.setattr(images, "get_approved_doctor_id", lambda _user: None)

    class InsertQuery:
        def insert(self, row):
            self.row = row
            return self

        def execute(self):
            return type("Result", (), {"data": [{"id": "image-1", **self.row}]})()

    monkeypatch.setattr(images.supabase, "table", lambda _name: InsertQuery())
    try:
        response = TestClient(app).post(
            "/images/upload",
            data={"patient_id": PATIENT_ID},
            files={"file": ("xray.png", valid_png(), "image/png")},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["file_name"] == "xray.png"


def test_image_upload_preflight_allows_vercel_origin():
    response = TestClient(app).options(
        "/images/upload",
        headers={
            "Origin": "https://mahip-frontend.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://mahip-frontend.vercel.app"
    assert "POST" in response.headers["access-control-allow-methods"]
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_unhandled_server_errors_keep_cors_headers():
    fastapi_app = app.app

    def raise_server_error():
        raise RuntimeError("test error")

    fastapi_app.add_api_route("/__test_unhandled_cors_error", raise_server_error)
    response = TestClient(app, raise_server_exceptions=False).get(
        "/__test_unhandled_cors_error",
        headers={"Origin": "https://mahip-frontend.vercel.app"},
    )

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "https://mahip-frontend.vercel.app"
