from types import SimpleNamespace

from fastapi.testclient import TestClient
from app.api import auth as auth_module
from app.main import app

client = TestClient(app)


def test_root():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "success"


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_invalid_login_returns_401(monkeypatch):
    # Credential rejection is a route contract; do not require live Supabase
    # connectivity for this unit test.
    monkeypatch.setattr(
        auth_module.supabase_public.auth,
        "sign_in_with_password",
        lambda _payload: SimpleNamespace(user=None, session=None),
    )
    response = client.post(
        "/auth/login",
        json={"email": "bad@example.com", "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert "Invalid credentials" in response.json()["detail"]
