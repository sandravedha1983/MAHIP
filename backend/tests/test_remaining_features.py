from uuid import UUID

from fastapi.testclient import TestClient

from app.api import auth as auth_module
from app.api import doctor_patients as doctor_patients_module
from app.core.security import CurrentUser, get_current_user
from app.main import app


DOCTOR_PROFILE = UUID("7d2c7f9e-9ab7-4c6f-b2da-0f6b8f1c7e11")


class Result:
    def __init__(self, data):
        self.data = data


class Query:
    def __init__(self, database, name):
        self.database = database
        self.name = name
        self.filters = {}
        self.insert_data = None
        self.update_data = None
        self.upsert_data = None

    def select(self, *_args): return self
    def eq(self, key, value): self.filters[key] = str(value); return self
    def ilike(self, *_args): return self
    def limit(self, *_args): return self
    def order(self, *_args, **_kwargs): return self
    def maybe_single(self): return self
    def insert(self, data): self.insert_data = data; return self
    def update(self, data): self.update_data = data; return self
    def upsert(self, data, **_kwargs): self.upsert_data = data; return self

    def execute(self):
        rows = self.database.setdefault(self.name, [])
        if self.insert_data is not None:
            row = {"id": "0f3d7f8f-5c52-4f74-9d35-8bbfdb5f45c8", **self.insert_data}
            rows.append(row)
            return Result([row])
        if self.upsert_data is not None:
            row = next((item for item in rows if all(str(item.get(k)) == str(v) for k, v in self.upsert_data.items() if k in {"doctor_id", "patient_id"})), None)
            if row is None:
                row = {"id": "relationship-1", **self.upsert_data}
                rows.append(row)
            return Result([row])
        if self.update_data is not None:
            found = [item for item in rows if all(str(item.get(k)) == v for k, v in self.filters.items())]
            for item in found: item.update(self.update_data)
            return Result(found)
        found = [item for item in rows if all(str(item.get(k)) == v for k, v in self.filters.items())]
        return Result(found if not self.filters or len(found) != 1 else found[0])


class Database(dict):
    def table(self, name):
        return Query(self, name)


def test_walk_in_patient_is_created_and_linked(monkeypatch):
    database = Database({
        "doctors": [{"id": "doctor-1", "profile_id": str(DOCTOR_PROFILE), "verification_status": "approved"}],
        "patients": [], "doctor_patient_relationships": [],
    })
    monkeypatch.setattr(doctor_patients_module, "supabase", database)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(DOCTOR_PROFILE, "doctor")
    try:
        response = TestClient(app).post("/doctor-patients", json={"full_name": "Walk In Patient"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["patient_type"] == "walk_in"
    assert database["doctor_patient_relationships"][0]["doctor_id"] == "doctor-1"


def test_oauth_role_schema_rejects_admin():
    response = TestClient(app).post("/auth/oauth/complete", json={"role": "admin"})
    assert response.status_code == 422
