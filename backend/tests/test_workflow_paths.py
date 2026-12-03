from types import SimpleNamespace
from uuid import UUID
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.agents import orchestrator as orchestrator_agent
from app.api import images as images_api
from app.api import reports as reports_api
from app.api import analysis_jobs as jobs_api
from app.core.security import CurrentUser, get_current_user
from app.main import app
from app.services import storage
from app.services import report_service
from app.services.report_service import extract_pdf_text


PATIENT_ID = "98f4ec66-0203-4127-a541-a48790d82dc3"


def make_text_pdf(*lines):
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 4 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 4 0 R >> >> /Contents 7 0 R >>",
    ]
    for line in lines:
        stream = f"BT /F1 12 Tf 40 220 Td ({line}) Tj ET".encode("ascii")
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    document = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(document))
        document.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(document)
    document.extend(f"xref\n0 {len(offsets)}\n".encode())
    document.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        document.extend(f"{offset:010d} 00000 n \n".encode())
    document.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    )
    return bytes(document)


def test_pdf_extraction_reads_multiple_pages_and_rejects_invalid_or_empty():
    content = make_text_pdf("Hemoglobin 11.2 g/dL Low", "Reference range 12-16 g/dL")
    extracted = extract_pdf_text(content)
    assert "--- Page 1 ---" in extracted and "--- Page 2 ---" in extracted
    assert "Hemoglobin 11.2 g/dL Low" in extracted
    assert "Reference range 12-16 g/dL" in extracted
    with pytest.raises(ValueError, match="valid PDF"):
        extract_pdf_text(b"not a pdf")


def test_pdf_with_no_selectable_text_reports_scanned_or_ocr_limitation():
    blank_pdf = make_text_pdf("", "")
    with pytest.raises(ValueError, match="scanned"):
        extract_pdf_text(blank_pdf)


def test_pdf_extraction_rejects_empty_and_password_protected_files():
    with pytest.raises(ValueError, match="empty"):
        extract_pdf_text(b"")
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("test-password")
    protected = BytesIO()
    writer.write(protected)
    with pytest.raises(ValueError, match="Password-protected"):
        extract_pdf_text(protected.getvalue())


def test_scanned_pdf_uses_ocr_and_image_report_uses_ocr(monkeypatch):
    monkeypatch.setattr(report_service, "_ocr_pdf", lambda _content: "Hemoglobin 12 g/dL")
    assert "Hemoglobin 12" in extract_pdf_text(make_text_pdf("", ""))

    from PIL import Image
    image_bytes = BytesIO()
    Image.new("RGB", (8, 8), color="white").save(image_bytes, format="PNG")
    monkeypatch.setattr(report_service, "_ocr_image", lambda _image: "Glucose 90 mg/dL")
    assert report_service.extract_report_text(image_bytes.getvalue(), "image/png") == "Glucose 90 mg/dL"


def test_storage_upload_sets_supported_content_types(monkeypatch):
    calls = []

    class Bucket:
        def upload(self, path, content, options):
            calls.append((path, content, options))

    class StorageClient:
        def from_(self, _bucket):
            return Bucket()

    monkeypatch.setattr(storage, "supabase", SimpleNamespace(storage=StorageClient()))
    for mime in ("application/pdf", "text/plain", "image/png", "image/jpeg", "image/jpg"):
        storage.upload_file("private", PATIENT_ID, "record.bin", b"content", mime)
    assert [call[2]["content-type"] for call in calls] == [
        "application/pdf", "text/plain", "image/png", "image/jpeg", "image/jpeg"
    ]
    with pytest.raises(ValueError, match="Unsupported"):
        storage.upload_file("private", PATIENT_ID, "file.exe", b"content", "application/octet-stream")


def test_storage_download_uses_private_bucket_client(monkeypatch):
    calls = []

    class Bucket:
        def download(self, path):
            calls.append(path)
            return b"private file"

    monkeypatch.setattr(storage, "supabase", SimpleNamespace(storage=SimpleNamespace(from_=lambda bucket: (calls.append(bucket), Bucket())[1])))
    assert storage.download_file("medical-images", "patient/xray.png") == b"private file"
    assert calls == ["medical-images", "patient/xray.png"]


def test_pdf_upload_persists_extracted_text_and_rolls_back_orphan(monkeypatch):
    pdf_bytes = make_text_pdf("Hemoglobin 11.2 g/dL Low", "Reference range 12-16 g/dL")
    inserted = {}
    deleted = []

    class Query:
        def insert(self, row):
            inserted.update(row)
            return self

        def execute(self):
            return SimpleNamespace(data=[{"id": "report-1", **inserted}])

    monkeypatch.setattr(reports_api, "supabase", SimpleNamespace(table=lambda _name: Query()))
    monkeypatch.setattr(reports_api, "upload_file", lambda *args: (assert_upload_args(args), "patient/report.pdf")[1])
    monkeypatch.setattr(reports_api, "delete_file", lambda *args: deleted.append(args))
    monkeypatch.setattr(reports_api, "require_patient_access", lambda *_args: {})
    monkeypatch.setattr(reports_api, "get_approved_doctor_id", lambda _user: None)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(UUID(PATIENT_ID), "patient")
    try:
        response = TestClient(app).post(
            "/reports/upload",
            data={"patient_id": PATIENT_ID},
            files={"file": ("labs.pdf", pdf_bytes, "application/pdf")},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert inserted["file_type"] == "application/pdf"
    assert "Hemoglobin 11.2" in inserted["extracted_text"]
    assert deleted == []

    class FailedQuery(Query):
        def execute(self):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(reports_api, "supabase", SimpleNamespace(table=lambda _name: FailedQuery()))
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(UUID(PATIENT_ID), "patient")
    try:
        failed = TestClient(app).post(
            "/reports/upload",
            data={"patient_id": PATIENT_ID},
            files={"file": ("labs.pdf", pdf_bytes, "application/pdf")},
        )
    finally:
        app.dependency_overrides.clear()
    assert failed.status_code == 502
    assert deleted[-1] == (reports_api.settings.reports_bucket, "patient/report.pdf")


def test_report_analysis_downloads_pdf_and_persists_extraction_and_result(monkeypatch):
    pdf_bytes = make_text_pdf("Glucose 110 mg/dL", "Reference range 70-99 mg/dL")
    db = MemoryDatabase({"medical_reports": [{
        "id": "report-2", "file_url": "patient/report.pdf", "file_type": "application/pdf",
        "analysis_status": "processing", "extracted_text": "old text",
    }]})
    downloaded = []
    monkeypatch.setattr(reports_api, "supabase", db)
    monkeypatch.setattr(reports_api, "download_file", lambda bucket, path: downloaded.append((bucket, path)) or pdf_bytes)
    monkeypatch.setattr(reports_api, "analyze_report", lambda text: {"summary": text})
    reports_api._analyze_report_task("report-2")
    saved = db["medical_reports"][0]
    assert downloaded == [(reports_api.settings.reports_bucket, "patient/report.pdf")]
    assert saved["analysis_status"] == "completed"
    assert "Glucose 110" in saved["extracted_text"]
    assert "Glucose 110" in saved["analysis_result"]["summary"]


def test_report_agent_discloses_llm_failure_and_keeps_source_evidence(monkeypatch):
    from app.agents import report_agent

    monkeypatch.setattr(report_agent, "retrieve_knowledge", lambda *_args, **_kwargs: {"knowledge": [], "result_count": 0})
    monkeypatch.setattr(report_agent.settings, "llm_provider", "gemini")
    monkeypatch.setattr(report_agent.llm.settings, "gemini_allow_medical_data", True)
    monkeypatch.setattr(report_agent.llm, "generate_json", lambda *_args: (_ for _ in ()).throw(RuntimeError("provider unavailable")))
    result = report_agent.analyze_report("Hemoglobin 11.2 g/dL Low")
    assert result["status"] == "partial_analysis"
    assert result["analysis_mode"] == "evidence_extraction_only"
    assert result["laboratory_values"][0]["value"] == "11.2"
    assert "deterministic source evidence" in result["uncertainty_and_missing_information"][0]


def test_report_agent_uses_gemini_output_and_keeps_source_rows_authoritative(monkeypatch):
    from app.agents import report_agent

    monkeypatch.setattr(report_agent, "retrieve_knowledge", lambda *_args, **_kwargs: {"knowledge": [], "result_count": 0})
    monkeypatch.setattr(report_agent.settings, "llm_provider", "gemini")
    monkeypatch.setattr(report_agent.llm.settings, "llm_provider", "gemini")
    monkeypatch.setattr(report_agent.llm.settings, "gemini_allow_medical_data", True)
    monkeypatch.setattr(report_agent.llm, "generate_json", lambda *_args: {
        "report_type": "laboratory report",
        "important_findings": [],
        "possible_clinical_significance": [],
        "supporting_evidence": ["Hemoglobin 11.2 g/dL 12.0-16.0"],
        "conflicting_evidence": [],
        "doctor_follow_up_questions": [],
        "suggested_evaluations": [],
        "uncertainty_and_missing_information": [],
        "clinical_note": "Not a diagnosis.",
        "summary": "Synthetic values summarized for clinician review.",
    })
    result = report_agent.analyze_report("Hemoglobin 11.2 g/dL 12.0-16.0")
    assert result["status"] == "completed"
    assert result["analysis_mode"] == "gemini_assisted"
    assert result["laboratory_values"][0]["value"] == "11.2"
    assert result["laboratory_values"][0]["unit"] == "g/dL"


def test_patient_agent_uses_gemini_and_preserves_supplied_context(monkeypatch):
    from app.agents import patient_agent

    monkeypatch.setattr(patient_agent.llm.settings, "llm_provider", "gemini")
    monkeypatch.setattr(patient_agent.llm.settings, "gemini_allow_medical_data", True)
    monkeypatch.setattr(patient_agent.llm, "generate_json", lambda *_args: {
        "reported_symptoms": ["cough"], "possible_considerations": ["General respiratory causes"],
        "urgency_flags": [], "follow_up_questions": [], "relevant_missing_information": [],
    })
    result = patient_agent.extract_symptoms("cough", duration="2 days", allergies="none reported")
    assert result["status"] == "completed"
    assert result["analysis_mode"] == "gemini_assisted"
    assert result["duration"] == "2 days"
    assert result["allergies"] == "none reported"


def test_diagnosis_support_agent_uses_gemini_and_marks_decision_support(monkeypatch):
    from app.agents import diagnosis_agent

    monkeypatch.setattr(diagnosis_agent.llm.settings, "llm_provider", "gemini")
    monkeypatch.setattr(diagnosis_agent.llm.settings, "gemini_allow_medical_data", True)
    monkeypatch.setattr(diagnosis_agent.llm, "generate_json", lambda *_args: {
        "possible_conditions": ["General respiratory causes"],
        "supporting_evidence": ["Synthetic symptom report"],
        "uncertainties": ["Further clinical assessment is needed."],
        "recommended_next_steps": ["Clinician review"],
        "clinical_summary": "Synthetic decision-support summary.",
    })
    result = diagnosis_agent.generate_support_summary(
        symptoms={"reported_symptoms": ["cough"]}, report=None, image=None,
        knowledge={"knowledge": []},
    )
    assert result["analysis_mode"] == "gemini_assisted"
    assert result["status"] == "completed"
    assert "not a diagnosis" in result["clinical_note"]


@pytest.mark.parametrize("source_line,test_name,value,unit,comparison", [
    ("Hemoglobin 11.2 g/dL 12.0-16.0", "Hemoglobin", "11.2", "g/dL", "low"),
    ("ALT (SGPT) 42 U/L 7-35", "ALT (SGPT)", "42", "U/L", "high"),
    ("Creatinine 1.1 mg/dL 0.6-1.3", "Creatinine", "1.1", "mg/dL", "within_reported_range"),
    ("LDL Cholesterol 145 mg/dL 0-99", "LDL Cholesterol", "145", "mg/dL", "high"),
    ("TSH 5.2 uIU/mL 0.4-4.0", "TSH", "5.2", "uIU/mL", "high"),
    ("HbA1c 6.1 % 4.0-5.6", "HbA1c", "6.1", "%", "high"),
    ("Vitamin B12 210 pg/mL 200-900", "Vitamin B12", "210", "pg/mL", "within_reported_range"),
    ("Vitamin D 25-OH 22 ng/mL 30-100", "Vitamin D 25-OH", "22", "ng/mL", "low"),
    ("Specific Gravity 1.015", "Specific Gravity", "1.015", None, "unknown"),
    ("WBC 7.1 10^3/uL 4.0-11.0", "WBC", "7.1", "10^3/uL", "within_reported_range"),
])
def test_lab_extraction_preserves_synthetic_source_values_and_flags(source_line, test_name, value, unit, comparison):
    from app.services.report_service import extract_lab_values

    result = extract_lab_values(source_line)
    assert len(result["results"]) == 1
    extracted = result["results"][0]
    assert extracted["test_name"] == test_name
    assert extracted["value"] == value
    assert extracted["unit"] == unit
    assert extracted["interpretation"] == comparison
    assert extracted["source_line"] == source_line


def test_gemini_service_initializes_and_generates_json_with_timeout(monkeypatch):
    import sys
    from types import ModuleType
    from app.services.llm import LLMService

    calls = {}

    class HttpOptions:
        def __init__(self, **kwargs): calls["http"] = kwargs

    class HttpRetryOptions:
        def __init__(self, **kwargs): calls["retry"] = kwargs

    class GenerateContentConfig:
        def __init__(self, **kwargs): calls.setdefault("configs", []).append(kwargs)

    class Models:
        def generate_content(self, **kwargs):
            calls["request"] = kwargs
            return SimpleNamespace(text='{"summary":"Gemini response"}')

    class Client:
        def __init__(self, **kwargs):
            calls["client"] = kwargs
            self.models = Models()

    google_module = ModuleType("google")
    google_genai = ModuleType("google.genai")
    google_types = ModuleType("google.genai.types")
    google_genai.Client = Client
    google_types.HttpOptions = HttpOptions
    google_types.HttpRetryOptions = HttpRetryOptions
    google_types.GenerateContentConfig = GenerateContentConfig
    google_module.genai = google_genai
    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setitem(sys.modules, "google.genai", google_genai)
    monkeypatch.setitem(sys.modules, "google.genai.types", google_types)

    service = LLMService()
    service.settings = SimpleNamespace(
        llm_provider="gemini", gemini_api_key="test-only", gemini_model="configured-model",
        gemini_timeout_seconds=7, gemini_allow_medical_data=True,
    )
    assert service.generate_json("system", "synthetic report", {"summary": "must not be returned"}) == {"summary": "Gemini response"}
    assert service.generate_text("system", "synthetic report") == '{"summary":"Gemini response"}'
    assert calls["client"]["api_key"] == "test-only"
    assert calls["http"]["timeout"] == 7000
    assert calls["retry"]["attempts"] == 1
    assert calls["request"]["model"] == "configured-model"
    assert calls["configs"][0]["response_mime_type"] == "application/json"
    assert calls["configs"][1]["response_mime_type"] == "text/plain"


def test_gemini_environment_validation_and_provider_selection():
    from pydantic import ValidationError
    from app.core.config import Settings

    required = {
        "supabase_url": "https://example.supabase.co",
        "supabase_publishable_key": "public-test",
        "supabase_server_key": "server-test",
    }
    configured = Settings(**required, llm_provider="gemini", gemini_api_key="test", gemini_model="chosen-model")
    assert configured.gemini_configured
    with pytest.raises(ValidationError):
        Settings(**required, llm_provider="unsupported")


def test_gemini_service_requires_config_and_explicit_data_use(monkeypatch):
    from app.services.llm import LLMService, LLMUnavailableError

    service = LLMService()
    service.settings = SimpleNamespace(
        llm_provider="gemini", gemini_api_key="", gemini_model="configured-model",
        gemini_timeout_seconds=7, gemini_allow_medical_data=True,
    )
    with pytest.raises(LLMUnavailableError, match="GEMINI_API_KEY"):
        service.generate_text("system", "synthetic report")
    service.settings.gemini_api_key = "test-only"
    service.settings.gemini_allow_medical_data = False
    with pytest.raises(LLMUnavailableError, match="privacy"):
        service.generate_text("system", "synthetic report")


@pytest.mark.parametrize("code,message", [
    (401, "authentication"), (403, "authentication"), (429, "free-tier quota"),
    (404, "model is unavailable"), (503, "temporarily unavailable"),
])
def test_gemini_service_maps_provider_errors_without_leaking_details(monkeypatch, code, message):
    from app.services.llm import LLMService, LLMUnavailableError

    service = LLMService()
    service.settings = SimpleNamespace(
        llm_provider="gemini", gemini_api_key="test-only", gemini_model="configured-model",
        gemini_timeout_seconds=7, gemini_allow_medical_data=True,
    )
    monkeypatch.setattr(service, "_client", lambda: SimpleNamespace(models=SimpleNamespace(
        generate_content=lambda **_kwargs: (_ for _ in ()).throw(type("APIError", (Exception,), {"code": code})("private provider body"))
    )))
    with pytest.raises(LLMUnavailableError, match=message) as error:
        service.generate_text("system", "synthetic report")
    assert "private provider body" not in str(error.value)


def test_gemini_retries_transient_errors_twice_but_never_retries_auth(monkeypatch):
    from app.services.llm import LLMService, LLMUnavailableError

    service = LLMService()
    service.settings = SimpleNamespace(
        llm_provider="gemini", gemini_api_key="test-only", gemini_model="configured-model",
        gemini_timeout_seconds=7, gemini_allow_medical_data=True,
    )
    monkeypatch.setattr("app.services.llm.time.sleep", lambda _seconds: None)

    class ProviderError(Exception):
        def __init__(self, code, message):
            super().__init__(message)
            self.code, self.message, self.status = code, message, "UNAVAILABLE"

    calls = {"count": 0}

    def server_error(**_kwargs):
        calls["count"] += 1
        raise ProviderError(503, "temporary synthetic failure")

    monkeypatch.setattr(service, "_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=server_error)))
    with pytest.raises(LLMUnavailableError) as error:
        service.generate_text("system", "synthetic")
    assert calls["count"] == 3
    assert len(error.value.provider_diagnostics) == 3

    calls["count"] = 0

    def auth_error(**_kwargs):
        calls["count"] += 1
        raise ProviderError(401, "synthetic authentication failure")

    monkeypatch.setattr(service, "_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=auth_error)))
    with pytest.raises(LLMUnavailableError):
        service.generate_text("system", "synthetic")
    assert calls["count"] == 1


def test_gemini_service_rejects_timeout_empty_and_invalid_json(monkeypatch):
    from app.services.llm import LLMService, LLMUnavailableError

    service = LLMService()
    service.settings = SimpleNamespace(
        llm_provider="gemini", gemini_api_key="test-only", gemini_model="configured-model",
        gemini_timeout_seconds=7, gemini_allow_medical_data=True,
    )

    def raise_timeout(**_kwargs): raise TimeoutError()
    monkeypatch.setattr(service, "_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=raise_timeout)))
    with pytest.raises(LLMUnavailableError, match="timed out"):
        service.generate_text("system", "synthetic report")

    monkeypatch.setattr(service, "_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_kwargs: SimpleNamespace(text=" "))))
    with pytest.raises(LLMUnavailableError, match="empty response"):
        service.generate_text("system", "synthetic report")

    monkeypatch.setattr(service, "_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_kwargs: SimpleNamespace(text="not json"))))
    with pytest.raises(LLMUnavailableError, match="invalid structured"):
        service.generate_json("system", "synthetic report")


def test_analysis_job_status_enforces_patient_authorization(monkeypatch):
    from fastapi import HTTPException

    db = MemoryDatabase({"analysis_jobs": [{
        "id": "aa6ee06c-73e4-4149-aeb8-9af2cc32dd2a", "job_type": "report",
        "target_id": "report-1", "patient_id": PATIENT_ID, "status": "processing",
        "progress": {"stage": "running_report"}, "attempts": 1, "max_attempts": 3,
    }]})
    monkeypatch.setattr(jobs_api, "supabase", db)
    monkeypatch.setattr(jobs_api, "require_patient_access", lambda *_args: (_ for _ in ()).throw(HTTPException(status_code=403, detail="Not authorized")))
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(UUID("aaf5f413-c626-4c0e-aef4-0a5405406a57"), "patient")
    try:
        response = TestClient(app).get("/analysis-jobs/aa6ee06c-73e4-4149-aeb8-9af2cc32dd2a")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 403


def assert_upload_args(args):
    assert args[4] == "application/pdf"


class MemoryDatabase(dict):
    def table(self, name):
        return MemoryQuery(self, name)


class MemoryQuery:
    def __init__(self, db, name):
        self.db, self.name = db, name
        self.filters, self.update_data, self.insert_data = {}, None, None

    def select(self, *_args): return self
    def eq(self, key, value): self.filters[key] = str(value); return self
    def single(self): return self
    def maybe_single(self): return self
    def update(self, data): self.update_data = data; return self
    def insert(self, data): self.insert_data = data; return self

    def execute(self):
        rows = self.db.setdefault(self.name, [])
        if self.insert_data is not None:
            row = {"id": f"{self.name}-{len(rows) + 1}", **self.insert_data}
            rows.append(row)
            return SimpleNamespace(data=[row])
        matched = [row for row in rows if all(str(row.get(key)) == value for key, value in self.filters.items())]
        if self.update_data is not None:
            for row in matched:
                row.update(self.update_data)
        return SimpleNamespace(data=(matched[0] if matched else None) if self.filters else rows)


@pytest.mark.parametrize("with_report,with_image", [(False, False), (True, False), (False, True), (True, True)])
def test_orchestrator_runs_selected_agents_and_persists_results(monkeypatch, with_report, with_image):
    db = MemoryDatabase({
        "patients": [{"id": PATIENT_ID, "existing_conditions": "asthma", "current_medications": "inhaler"}],
        "medical_reports": [{"id": "report-1", "patient_id": PATIENT_ID, "extracted_text": "CXR report: no acute finding"}],
        "medical_images": [{"id": "image-1", "patient_id": PATIENT_ID, "file_url": "patient/xray.jpg", "file_name": "xray.jpg"}],
        "cases": [{"id": "case-1", "patient_id": PATIENT_ID}],
        "agent_logs": [],
    })
    events = []
    monkeypatch.setattr(orchestrator_agent, "supabase", db)
    monkeypatch.setattr(orchestrator_agent, "extract_symptoms", lambda text, **_kwargs: events.append("symptoms") or {"reported_symptoms": [text]})
    monkeypatch.setattr(orchestrator_agent, "analyze_report", lambda text: events.append("report") or {"summary": text})
    monkeypatch.setattr(orchestrator_agent, "download_file", lambda *_args: b"test image")
    monkeypatch.setattr(orchestrator_agent, "analyze_image", lambda _path: events.append("image") or {"prediction": "test-double"})
    monkeypatch.setattr(orchestrator_agent, "retrieve_knowledge", lambda query, top_k: events.append("rag") or {"knowledge": [], "query": query})
    monkeypatch.setattr(orchestrator_agent, "generate_support_summary", lambda **_kwargs: events.append("support") or {"clinical_summary": "review"})

    result = orchestrator_agent.run_case(
        case_id="case-1", patient_id=PATIENT_ID, symptoms_text="cough",
        report_id="report-1" if with_report else None,
        image_id="image-1" if with_image else None,
        medical_history="No known allergies",
    )
    expected = ["symptoms"] + (["report"] if with_report else []) + (["image"] if with_image else []) + ["rag", "support"]
    assert events == expected
    assert result["patient_id"] == PATIENT_ID
    assert db["cases"][0]["status"] == "open"
    assert db["cases"][0]["medical_history"]["doctor_supplied_notes"] == "No known allergies"
    assert db["cases"][0]["clinical_summary"] == "review"
    assert all(log["output_data"] == {"status": "success"} for log in db["agent_logs"])
    if with_report:
        assert db["medical_reports"][0]["analysis_status"] == "completed"
    if with_image:
        assert db["medical_images"][0]["analysis_status"] == "completed"
        assert db["medical_images"][0]["analysis_result"]["prediction"] == "test-double"


def test_image_analysis_downloads_storage_persists_prediction_and_cleans_temp(monkeypatch):
    db = MemoryDatabase({"medical_images": [{
        "id": "image-analysis-1", "patient_id": PATIENT_ID,
        "file_url": "patient/xray.jpeg", "file_name": "xray.jpeg",
    }]})
    observed_path = []
    monkeypatch.setattr(images_api, "supabase", db)
    monkeypatch.setattr(images_api, "download_file", lambda bucket, path: b"private image" if bucket == images_api.settings.images_bucket and path == "patient/xray.jpeg" else b"")

    def fake_inference(path):
        observed_path.append(path)
        assert Path(path).read_bytes() == b"private image"
        return {"prediction": "test-double", "confidence": 0.8, "probabilities": {"test-double": 0.8}}

    monkeypatch.setattr(images_api, "analyze_image", fake_inference)
    images_api._analyze_image_task("image-analysis-1")
    saved = db["medical_images"][0]
    assert saved["analysis_status"] == "completed"
    assert saved["analysis_result"]["prediction"] == "test-double"
    assert saved["confidence"] == 0.8
    assert observed_path and not Path(observed_path[0]).exists()


def test_real_densenet_checkpoint_inference_when_local_artifacts_exist():
    from app.ml.image_model import xray_model

    sample = Path(__file__).resolve().parents[1] / "datasets/chest_xray/test/NORMAL/IM-0001-0001.jpeg"
    if not xray_model.model_path.exists() or not sample.exists():
        pytest.skip("Local checkpoint or sample X-ray is not available.")
    output = xray_model.predict(str(sample))
    assert output["model_status"] == "available"
    assert output["prediction"] in xray_model.classes
    assert set(output["probabilities"]) == set(xray_model.classes)
    assert sum(output["probabilities"].values()) == pytest.approx(1.0, abs=1e-4)
