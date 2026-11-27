from fastapi.testclient import TestClient

from app.api import auth as auth_module
from app.main import app

client = TestClient(app)


def test_login_returns_role_from_profile(monkeypatch):
    class FakeUser:
        id = "user-doctor-123"
        user_metadata = {"role": "doctor"}

    class FakeSession:
        access_token = "doctor-access-token"
        refresh_token = "doctor-refresh-token"

    class FakeAuthResponse:
        user = FakeUser()
        session = FakeSession()

    def sign_in_with_password(payload):
        assert payload["email"] == "admin@mahip.local"
        return FakeAuthResponse()

    monkeypatch.setattr(auth_module.supabase_public.auth, "sign_in_with_password", sign_in_with_password)

    class FakeProfileQuery:
        def select(self, fields):
            return self

        def eq(self, field, value):
            assert field == "id"
            assert value == FakeUser.id
            return self

        def maybe_single(self):
            return self

        def execute(self):
            class Result:
                data = {"role": "doctor"}

            return Result()

    monkeypatch.setattr(auth_module.supabase, "table", lambda name: FakeProfileQuery())

    response = client.post(
        "/auth/login",
        json={"email": "admin@mahip.local", "password": "StrongPass123!"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["role"] == "doctor"


def test_signup_rejects_admin_role_before_creating_account(monkeypatch):
    def fail_if_signup_called(payload):
        raise AssertionError("Admin signup must be rejected before account creation.")

    monkeypatch.setattr(auth_module.supabase_public.auth, "sign_up", fail_if_signup_called)

    response = client.post(
        "/auth/signup",
        json={
            "email": "admin@example.com",
            "password": "StrongPass123!",
            "full_name": "Admin",
            "role": "admin",
        },
    )

    assert response.status_code == 422


def test_signup_assigns_selected_public_role_to_profile(monkeypatch):
    class FakeUser:
        id = "user-doctor-456"

    class FakeSession:
        access_token = "doctor-access-token"
        refresh_token = "doctor-refresh-token"

    class FakeAuthResponse:
        user = FakeUser()
        session = FakeSession()

    monkeypatch.setattr(
        auth_module.supabase_public.auth,
        "sign_up",
        lambda payload: FakeAuthResponse(),
    )

    class FakeProfileQuery:
        def update(self, values):
            assert values == {"role": "doctor"}
            return self

        def select(self, fields):
            return self

        def eq(self, field, value):
            assert field == "id"
            assert value == FakeUser.id
            return self

        def maybe_single(self):
            return self

        def execute(self):
            class Result:
                data = {"role": "doctor"}

            return Result()

    monkeypatch.setattr(auth_module.supabase, "table", lambda name: FakeProfileQuery())

    response = client.post(
        "/auth/signup",
        json={
            "email": "doctor@example.com",
            "password": "StrongPass123!",
            "full_name": "Doctor",
            "role": "doctor",
        },
    )

    assert response.status_code == 200
    assert response.json()["role"] == "doctor"
