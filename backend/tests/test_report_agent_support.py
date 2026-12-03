import pytest


SYNTHETIC_CBC = "\n".join((
    "Synthetic CBC report",
    "Hemoglobin 11.2 g/dL 12.0-16.0 Low",
    "WBC 7.1 10^3/uL 4.0-11.0",
    "Platelets 450 10^3/uL 150-400 High",
    "Comment: correlate clinically",
))


def _disable_gemini(monkeypatch):
    from app.agents import report_agent

    monkeypatch.setattr(report_agent.settings, "llm_provider", "gemini")
    monkeypatch.setattr(report_agent.llm.settings, "gemini_allow_medical_data", False)
    monkeypatch.setattr(report_agent, "retrieve_knowledge", lambda *_args, **_kwargs: {"knowledge": [], "result_count": 0})
    return report_agent


def _enable_synthetic_gemini(monkeypatch):
    from app.agents import report_agent

    monkeypatch.setattr(report_agent.settings, "llm_provider", "gemini")
    monkeypatch.setattr(report_agent.llm.settings, "llm_provider", "gemini")
    monkeypatch.setattr(report_agent.llm.settings, "gemini_allow_medical_data", True)
    monkeypatch.setattr(report_agent, "retrieve_knowledge", lambda *_args, **_kwargs: {"knowledge": [], "result_count": 0})
    return report_agent


def test_privacy_disabled_returns_nonempty_evidence_summary(monkeypatch):
    report_agent = _disable_gemini(monkeypatch)
    result = report_agent.analyze_report(SYNTHETIC_CBC)

    assert result["status"] == "analysis_unavailable"
    assert result["analysis_mode"] == "evidence_extraction_only"
    assert result["important_findings"]
    assert len(result["abnormal_values"]) == 2
    assert result["abnormal_values"][0]["source_line"] in result["supporting_evidence"]
    assert "does not establish a diagnosis" in result["possible_clinical_significance"][0]


def test_timeout_preserves_deterministic_evidence(monkeypatch):
    report_agent = _enable_synthetic_gemini(monkeypatch)
    monkeypatch.setattr(report_agent.llm, "generate_json", lambda *_args: (_ for _ in ()).throw(TimeoutError()))

    result = report_agent.analyze_report(SYNTHETIC_CBC)

    assert result["status"] == "partial_analysis"
    assert result["llm_status"] == "timeout"
    assert len(result["laboratory_values"]) == 3


def test_invalid_json_is_partial_analysis(monkeypatch):
    report_agent = _enable_synthetic_gemini(monkeypatch)
    monkeypatch.setattr(report_agent.llm, "generate_json", lambda *_args: (_ for _ in ()).throw(ValueError("invalid JSON")))

    result = report_agent.analyze_report(SYNTHETIC_CBC)

    assert result["status"] == "partial_analysis"
    assert result["important_findings"]


def test_unsupported_model_claim_is_removed(monkeypatch):
    report_agent = _enable_synthetic_gemini(monkeypatch)
    monkeypatch.setattr(report_agent.llm, "generate_json", lambda *_args: {
        "important_findings": ["kidney_failure_diagnosed", "Hemoglobin 11.2 g/dL"],
        "possible_clinical_significance": ["Hemoglobin 11.2 g/dL needs clinician review"],
        "supporting_evidence": ["Hemoglobin 11.2 g/dL 12.0-16.0 Low"],
        "conflicting_evidence": [],
        "doctor_follow_up_questions": [],
        "suggested_evaluations": [],
        "uncertainty_and_missing_information": [],
    })

    result = report_agent.analyze_report(SYNTHETIC_CBC)

    assert "kidney_failure_diagnosed" not in result["important_findings"]
    assert result["possible_clinical_significance"]
    assert result["laboratory_values"][0]["value"] == "11.2"


def test_empty_report_is_explicitly_unavailable():
    from app.agents.report_agent import analyze_report

    result = analyze_report("   ")

    assert result["status"] == "no_text"
    assert result["analysis_mode"] == "evidence_extraction_only"
    assert result["laboratory_values"] == []


def test_multiple_abnormal_findings_are_grouped(monkeypatch):
    report_agent = _disable_gemini(monkeypatch)
    result = report_agent.analyze_report(SYNTHETIC_CBC)

    names = {row["test_name"] for row in result["abnormal_values"]}
    assert names == {"Hemoglobin", "Platelets"}
    assert len(result["important_findings"]) == 2
    assert len(result["doctor_follow_up_questions"]) == 2


def test_missing_reference_interval_is_disclosed(monkeypatch):
    report_agent = _disable_gemini(monkeypatch)
    result = report_agent.analyze_report("Hemoglobin 11.2 g/dL Low")

    assert result["laboratory_values"][0]["reference_range"] is None
    assert any("reference interval" in item.lower() for item in result["uncertainty_and_missing_information"])


def test_rag_failure_does_not_discard_source_evidence(monkeypatch):
    report_agent = _disable_gemini(monkeypatch)
    monkeypatch.setattr(report_agent, "retrieve_knowledge", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("RAG unavailable")))

    result = report_agent.analyze_report("Hemoglobin 11.2 g/dL 12.0-16.0 Low")

    assert result["laboratory_values"][0]["value"] == "11.2"
    assert any("knowledge retrieval failed" in item for item in result["uncertainty_and_missing_information"])


def test_synthetic_gemini_result_keeps_source_values(monkeypatch):
    report_agent = _enable_synthetic_gemini(monkeypatch)
    monkeypatch.setattr(report_agent.llm, "generate_json", lambda *_args: {
        "report_type": "laboratory report",
        "important_findings": ["Hemoglobin 11.2 g/dL is outside the supplied interval"],
        "possible_clinical_significance": ["Hemoglobin 11.2 g/dL warrants clinician review"],
        "supporting_evidence": ["Hemoglobin 11.2 g/dL 12.0-16.0 Low"],
        "conflicting_evidence": [],
        "doctor_follow_up_questions": ["Correlate Hemoglobin 11.2 g/dL with clinical context"],
        "suggested_evaluations": ["Review the original CBC"],
        "uncertainty_and_missing_information": ["Clinical history was not supplied"],
        "clinical_note": "Not a diagnosis",
        "summary": "Synthetic evidence summary",
    })

    result = report_agent.analyze_report("Hemoglobin 11.2 g/dL 12.0-16.0 Low")

    assert result["status"] == "completed"
    assert result["analysis_mode"] == "gemini_assisted"
    assert result["laboratory_values"][0]["value"] == "11.2"
    assert result["laboratory_values"][0]["reference_range"] == "12.0 - 16.0"


def test_columnar_thyroid_table_is_reconstructed_with_page_numbers():
    from app.services.report_service import extract_lab_values

    extracted_columns = "\n".join((
        "--- Page 1 ---", "Test", "Result", "Unit", "Reference interval", "Flag",
        "TSH", "5.8", "µIU/mL", "0.4–4.0", "H",
        "T3", "1.2", "ng/mL", "0.8–2.0", "—",
        "T4", "7.4", "µg/dL", "5.0–12.0", "—",
        "Free T3", "3.1", "pg/mL", "2.3–4.2", "—",
        "Free T4", "0.9", "ng/dL", "0.8–1.8", "—",
    ))

    result = extract_lab_values(extracted_columns)

    assert [row["test_name"] for row in result["results"]] == ["TSH", "T3", "T4", "Free T3", "Free T4"]
    assert result["results"][0]["interpretation"] == "high"
    assert result["results"][0]["unit"] == "µIU/mL"
    assert all(row["page"] == 1 for row in result["results"])
    assert result["unparsed_measurement_lines"] == []


def test_columnar_table_without_flag_column_and_unreadable_row():
    from app.services.report_service import extract_lab_values

    result = extract_lab_values("\n".join((
        "--- Page 2 ---", "Test", "Result", "Unit", "Reference interval",
        "ALT", "42", "U/L", "7-35",
        "Unreadable test", "12", "U/L", "unknown",
    )))

    assert result["results"][0]["test_name"] == "ALT"
    assert result["results"][0]["page"] == 2
    assert result["results"][0]["interpretation"] == "high"
    assert result["unparsed_measurement_lines"]


def test_row_without_unit_or_reference_preserves_unknown_status():
    from app.services.report_service import extract_lab_values

    result = extract_lab_values("Glucose 90")

    assert result["results"][0]["value"] == "90"
    assert result["results"][0]["unit"] is None
    assert result["results"][0]["reference_range"] is None
    assert result["results"][0]["interpretation"] == "unknown"


def test_case_support_summary_integrates_available_evidence_without_empty_output(monkeypatch):
    from app.agents import diagnosis_agent

    monkeypatch.setattr(diagnosis_agent.llm.settings, "gemini_allow_medical_data", False)
    result = diagnosis_agent.generate_support_summary(
        symptoms={"reported_symptoms": ["fatigue"], "duration": "2 weeks", "severity": "mild", "urgency_flags": []},
        report={"summary": "Synthetic laboratory evidence", "laboratory_values": [{
            "test_name": "TSH", "value": "5.8", "unit": "µIU/mL", "reference_range": "0.4 - 4.0",
            "interpretation": "high", "source_line": "TSH | 5.8 | µIU/mL | 0.4–4.0 | H",
        }]},
        image={"prediction": "NORMAL", "confidence": 0.91, "model_architecture": "DenseNet-121", "model_status": "available"},
        knowledge={"result_count": 1, "sources": [{"source": "synthetic-reference", "chunk": 1}]},
        medical_history="No known history supplied",
    )

    assert result["status"] == "completed"
    assert result["clinical_summary"]
    assert result["clinical_report"]["laboratory_findings"]["high"][0]["value"] == "5.8"
    assert result["supporting_evidence"]
    assert result["recommended_next_steps"]
