"""Opt-in live integration test; submits only an explicitly synthetic CBC."""

import os
import json

import pytest

from app.core.config import get_settings


@pytest.mark.skipif(
    os.getenv("RUN_GEMINI_INTEGRATION") != "1",
    reason="Set RUN_GEMINI_INTEGRATION=1 to make one real Gemini API call with synthetic text.",
)
def test_synthetic_cbc_report_agent_uses_gemini_without_database_persistence():
    settings = get_settings()
    if not settings.gemini_configured:
        pytest.skip("GEMINI_API_KEY and GEMINI_MODEL must be configured.")

    from app.agents.report_agent import analyze_report, llm
    from app.services.llm import LLMUnavailableError

    # The override exists only in this test process and only for synthetic input.
    llm.settings.gemini_allow_medical_data = True
    # Establish that basic text generation works before sending the synthetic CBC.
    # Any failure includes only sanitized provider diagnostics; CBC is then not sent.
    try:
        minimal = llm.generate_text(
            "Reply with one short sentence.",
            "This is a synthetic connectivity check. Reply: Gemini text generation succeeded.",
        )
    except LLMUnavailableError as exc:
        details = getattr(exc, "provider_diagnostics", [{
            "exception": type(exc).__name__, "http_status": None,
            "message": str(exc), "request_id": None,
        }])
        print("Sanitized Gemini failure: " + json.dumps(details, sort_keys=True))
        pytest.fail("Minimal synthetic generation failed; CBC test was not sent. " + json.dumps(details))
    assert minimal.strip(), "Gemini returned an empty minimal response."

    synthetic_report = "\n".join((
        "Synthetic complete blood count report",
        "Hemoglobin 13.4 g/dL 12.0-16.0",
        "WBC 7.1 10^3/uL 4.0-11.0",
        "Platelets 250 10^3/uL 150-400",
    ))
    result = analyze_report(synthetic_report)
    assert result.get("status") == "completed", "Gemini did not return a usable report summary."
    assert result.get("analysis_mode") == "gemini_assisted"
    assert len(result.get("laboratory_values", [])) == 3
    required_fields = {
        "important_findings", "possible_clinical_significance", "supporting_evidence",
        "conflicting_evidence", "doctor_follow_up_questions", "suggested_evaluations",
        "uncertainty_and_missing_information", "clinical_note",
    }
    assert required_fields.issubset(result)
    evidence_text = " ".join(row["source_line"] for row in result["laboratory_values"]).lower()
    for finding in result["important_findings"] + result["possible_clinical_significance"] + result["supporting_evidence"]:
        assert any(token in evidence_text for token in str(finding).lower().split() if len(token) >= 3)
    # analyze_report is pure with respect to Supabase; no test patient is created.
