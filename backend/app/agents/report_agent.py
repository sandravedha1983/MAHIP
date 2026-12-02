"""Evidence-grounded medical report extraction and LLM summarization."""

from app.agents.rag_agent import retrieve_knowledge
from app.core.config import get_settings
from app.services.llm import LLMService
from app.services.report_service import basic_report_findings


llm = LLMService()
settings = get_settings()


def analyze_report(extracted_text: str) -> dict:
    if not extracted_text.strip():
        return {
            "status": "no_text",
            "reported_findings": [],
            "laboratory_values": [],
            "summary": "No readable text was found in the report.",
            "uncertainty": ["The document could not be interpreted."],
            "clinical_note": "Professional review is required. This output is not a diagnosis.",
        }

    base = basic_report_findings(extracted_text)
    lab_results = base["laboratory_values"]
    values_available = [item for item in lab_results if item["interpretation"] != "unknown"]
    deterministic_evidence = {
        "laboratory_values": lab_results,
        "unparsed_measurement_lines": base["unparsed_measurement_lines"],
        "flagged_source_lines": base["flagged_lines"],
        "source_preview": base["text_preview"],
    }
    knowledge = retrieve_knowledge(extracted_text[:10000], top_k=3)

    # Never label rule-based placeholder text as an AI summary. Keep the
    # transcribed evidence available, but disclose that the LLM is unavailable.
    if settings.llm_provider != "gemini":
        return {
            "status": "analysis_unavailable",
            "analysis_mode": "evidence_extraction_only",
            "report_type": None,
            "important_findings": [],
            "abnormal_values": [item for item in lab_results if item["interpretation"] in {"high", "low"}],
            "normal_values": [item for item in lab_results if item["interpretation"] == "within_reported_range"],
            "laboratory_values": lab_results,
            "possible_clinical_significance": [],
            "uncertainty_and_missing_information": [
                "AI summarization is unavailable because no genuine LLM provider is configured.",
                *(["Some numeric source lines could not be parsed unambiguously."] if base["unparsed_measurement_lines"] else []),
                "No reference interval is supplied by MAHIP; only the laboratory's printed interval is used.",
            ],
            "doctor_follow_up_questions": [],
            "extracted_evidence": deterministic_evidence,
            "relevant_knowledge": knowledge,
            "clinical_note": "Evidence transcription only; AI summarization is unavailable. This is not a diagnosis.",
        }

    system = (
        "Summarize this medical report as cautious clinical decision support. "
        "Use only facts explicitly present in the report or reference passages. "
        "Preserve each lab value, unit, and range exactly as supplied. "
        "Do not supply missing ranges, infer results, or declare diagnoses. "
        "For every possible clinical significance, state that it is a consideration "
        "for clinician review, not a conclusion. Return JSON with report_type, "
        "important_findings, abnormal_values, normal_values, "
        "possible_clinical_significance, uncertainty_and_missing_information, "
        "doctor_follow_up_questions, and summary."
    )
    user = (
        f"Extracted report text:\n{extracted_text[:30000]}\n\n"
        f"Deterministically transcribed laboratory rows (source of truth):\n{lab_results}\n\n"
        f"Reference material with provenance:\n{knowledge}"
    )
    try:
        result = llm.generate_json(system, user, {})
        if not isinstance(result, dict):
            raise RuntimeError("The configured provider returned an invalid report summary.")
    except Exception as exc:
        # Log only error class; report text, patient values, prompts and keys
        # are sensitive and must never be logged.
        import logging
        logging.getLogger(__name__).error("Report LLM summarization unavailable (%s).", type(exc).__name__)
        return {
            "status": "analysis_unavailable",
            "analysis_mode": "evidence_extraction_only",
            "report_type": None,
            "important_findings": [],
            "abnormal_values": [item for item in lab_results if item["interpretation"] in {"high", "low"}],
            "normal_values": [item for item in lab_results if item["interpretation"] == "within_reported_range"],
            "laboratory_values": lab_results,
            "possible_clinical_significance": [],
            "uncertainty_and_missing_information": ["AI summarization is currently unavailable; the source evidence was retained."],
            "doctor_follow_up_questions": [],
            "extracted_evidence": deterministic_evidence,
            "relevant_knowledge": knowledge,
            "clinical_note": "Evidence transcription only; AI summarization is unavailable. This is not a diagnosis.",
        }

    # These fields always come from source text, not generated prose.
    result.update({
        "status": "completed",
        "analysis_mode": "gemini_assisted",
        "laboratory_values": lab_results,
        "abnormal_values": [item for item in lab_results if item["interpretation"] in {"high", "low"}],
        "normal_values": [item for item in lab_results if item["interpretation"] == "within_reported_range"],
        "extracted_evidence": deterministic_evidence,
        "relevant_knowledge": knowledge,
        "clinical_note": "LLM-assisted decision support grounded in the supplied report; not a diagnosis. Clinician review is required.",
    })
    for key in (
        "report_type", "important_findings", "possible_clinical_significance",
        "uncertainty_and_missing_information", "doctor_follow_up_questions", "summary",
    ):
        result.setdefault(key, None if key == "report_type" else [])
    return result
