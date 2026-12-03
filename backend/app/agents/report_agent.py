"""Evidence-grounded medical report extraction and clinical support output."""

import logging
from collections import defaultdict
from typing import Any

from app.agents.rag_agent import retrieve_knowledge
from app.core.config import get_settings
from app.services.llm import LLMService
from app.services.report_service import basic_report_findings

logger = logging.getLogger(__name__)
llm = LLMService()
settings = get_settings()

_LIST_FIELDS = (
    "important_findings", "possible_clinical_significance", "supporting_evidence",
    "conflicting_evidence", "doctor_follow_up_questions", "suggested_evaluations",
    "uncertainty_and_missing_information",
)


def _deterministic_summary(
    lab_results: list[dict[str, Any]],
    unparsed: list[str],
    flagged_lines: list[str],
    knowledge: dict[str, Any],
) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in lab_results:
        grouped[row.get("interpretation", "unknown")].append(row)
    abnormal = grouped.get("high", []) + grouped.get("low", [])
    normal = grouped.get("within_reported_range", [])
    important = [
        {
            "finding": f"{row.get('test_name', 'Unnamed test')} was reported as {row.get('interpretation')} by comparison with the supplied laboratory interval.",
            "evidence": [row.get("source_line", "")],
            "provenance": "source_report",
        }
        for row in abnormal
    ]
    significance = [
        f"{row.get('test_name', 'Unnamed test')} is outside the laboratory's reported interval; this is a source-reported finding for clinician review and does not establish a diagnosis."
        for row in abnormal
    ]
    uncertainty = [
        "Values and intervals are transcribed from the source report; they do not establish a diagnosis or treatment plan.",
        "Patient symptoms, examination findings, collection conditions, trends, and clinician interpretation are not available in the extracted evidence.",
    ]
    if unparsed:
        uncertainty.append(
            "Some numeric source lines could not be parsed unambiguously: "
            + "; ".join(
                item.get("source_line", "") if isinstance(item, dict) else str(item)
                for item in unparsed[:5]
            )
        )
    if not abnormal:
        uncertainty.append("No source-reported high or low laboratory result was identified by the available flags or intervals.")
    if not all(row.get("reference_range") for row in lab_results):
        uncertainty.append("One or more extracted results did not include a reference interval in the source report.")
    if flagged_lines and not abnormal:
        uncertainty.append("The report contains flagged text that was not mapped unambiguously to a laboratory row.")
    if not knowledge.get("result_count", len(knowledge.get("knowledge", []))):
        uncertainty.append("No relevant local reference knowledge was retrieved.")
    questions = [
        f"How should the reported {row.get('test_name', 'laboratory result')} be correlated with the patient's symptoms, medications, history, examination, and repeat testing if clinically indicated?"
        for row in abnormal
    ]
    summary = (
        f"The report contains {len(lab_results)} extracted laboratory value(s), including {len(abnormal)} source-reported result(s) outside the supplied interval and {len(normal)} within the supplied interval. These are extracted facts for clinician review, not a diagnosis."
    )
    return {
        "report_type": "laboratory report" if lab_results else None,
        "important_findings": important,
        "abnormal_values": abnormal,
        "normal_values": normal,
        "laboratory_values": lab_results,
        "possible_clinical_significance": significance,
        "supporting_evidence": [row.get("source_line", "") for row in lab_results],
        "conflicting_evidence": [],
        "doctor_follow_up_questions": questions,
        "suggested_evaluations": ["Review the original report and correlate each flagged result with the clinical context." if abnormal else "Review the complete report and clinical context with a qualified healthcare professional."],
        "uncertainty_and_missing_information": uncertainty,
        "summary": summary,
        "extracted_evidence": {
            "laboratory_values": lab_results,
            "unparsed_measurement_lines": unparsed,
            "flagged_source_lines": flagged_lines,
        },
        "relevant_knowledge": knowledge,
        "clinical_note": "Evidence transcription and rule-based support only; this output is not a diagnosis.",
    }


def _retrieve_knowledge_safely(extracted_text: str) -> tuple[dict[str, Any], str | None]:
    try:
        return retrieve_knowledge(extracted_text[:10000], top_k=3), None
    except Exception as exc:
        logger.error("Report RAG retrieval unavailable (%s).", type(exc).__name__)
        return {"query": "", "result_count": 0, "knowledge": [], "sources": [], "clinical_note": "Reference retrieval was unavailable; source evidence was retained."}, "Local reference knowledge retrieval failed; only source evidence is shown."


def _validate_gemini_result(result: dict[str, Any], lab_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Remove model findings that cannot be traced to supplied source evidence."""
    anchors = [
        str(anchor).strip().lower()
        for row in lab_results
        for anchor in (
            row.get("source_line", ""), row.get("test_name", ""),
            row.get("value", ""), row.get("reference_range", "") or "",
        )
        if str(anchor).strip()
    ]
    validated = dict(result)
    for field in _LIST_FIELDS:
        value = result.get(field, [])
        if not isinstance(value, list):
            validated[field] = []
            continue
        if field in {"doctor_follow_up_questions", "suggested_evaluations", "uncertainty_and_missing_information"}:
            validated[field] = [item for item in value if isinstance(item, (str, dict))]
        else:
            validated[field] = [
                item for item in value
                if isinstance(item, (str, dict)) and any(anchor in str(item).lower() for anchor in anchors)
            ]
    return validated


def _fallback_result(deterministic: dict[str, Any], *, status: str, llm_status: str, message: str) -> dict[str, Any]:
    result = dict(deterministic)
    result.update({"status": status, "analysis_mode": "evidence_extraction_only", "llm_status": llm_status})
    result["uncertainty_and_missing_information"] = [message, *result["uncertainty_and_missing_information"]]
    return result


def analyze_report(extracted_text: str) -> dict:
    if not extracted_text.strip():
        return {
            "status": "no_text", "analysis_mode": "evidence_extraction_only", "llm_status": "not_attempted",
            "reported_findings": [], "laboratory_values": [], "important_findings": [],
            "possible_clinical_significance": [], "doctor_follow_up_questions": [],
            "uncertainty_and_missing_information": ["The document could not be interpreted because no readable text was supplied."],
            "summary": "No readable text was found in the report.",
            "clinical_note": "No evidence was extracted. Professional review is required; this is not a diagnosis.",
        }

    base = basic_report_findings(extracted_text)
    lab_results = base["laboratory_values"]
    try:
        knowledge = retrieve_knowledge(extracted_text[:10000], top_k=3)
        rag_error = None
    except Exception as exc:
        logger.error("Report RAG retrieval unavailable (%s).", type(exc).__name__)
        knowledge = {"query": "", "result_count": 0, "knowledge": [], "sources": [], "clinical_note": "Reference retrieval was unavailable; source evidence was retained."}
        rag_error = "Local reference knowledge retrieval failed; only source evidence is shown."
    deterministic = _deterministic_summary(lab_results, base["unparsed_measurement_lines"], base["flagged_lines"], knowledge)
    if rag_error:
        deterministic["uncertainty_and_missing_information"].insert(0, rag_error)

    if not lab_results:
        return _fallback_result(
            deterministic,
            status="partial_analysis",
            llm_status="extraction_failed",
            message="No complete laboratory values were extracted; an AI summary was not generated from raw text.",
        )

    # This privacy restriction is intentional and is never bypassed here.
    if settings.llm_provider != "gemini" or not llm.settings.gemini_allow_medical_data:
        return _fallback_result(deterministic, status="analysis_unavailable", llm_status="disabled_by_privacy_policy", message="AI summarization is unavailable because medical-data processing by Gemini is disabled.")

    system = (
        "You are a clinical decision-support assistant. Use only the structured laboratory evidence supplied by the user. "
        "Do not diagnose, prescribe, or invent values, ranges, patient history, symptoms, or image findings. "
        "Every important finding and clinical significance must cite an exact supplied source value, test name, range, or source line. "
        "Return exactly one JSON object with report_type, important_findings, possible_clinical_significance, supporting_evidence, "
        "conflicting_evidence, doctor_follow_up_questions, suggested_evaluations, uncertainty_and_missing_information, clinical_note, and summary."
    )
    user = "Structured evidence (source of truth):\n" + str(deterministic["laboratory_values"]) + "\n\nSource lines that could not be parsed:\n" + str(deterministic["extracted_evidence"]["unparsed_measurement_lines"]) + "\n\nRetrieved reference knowledge with provenance:\n" + str(knowledge)
    try:
        result = llm.generate_json(system, user, {})
        if not isinstance(result, dict):
            raise RuntimeError("The configured provider returned an invalid report summary.")
        required_fields = {"report_type", *_LIST_FIELDS, "clinical_note", "summary"}
        if not required_fields.issubset(result):
            raise RuntimeError("Gemini returned an incomplete structured report summary.")
        result = _validate_gemini_result(result, lab_results)
    except Exception as exc:
        logger.error("Report LLM summarization unavailable (%s).", type(exc).__name__)
        failure_status = "timeout" if "timeout" in type(exc).__name__.lower() else "invalid_or_unavailable"
        return _fallback_result(deterministic, status="partial_analysis", llm_status=failure_status, message="Gemini did not return a usable summary; deterministic source evidence is shown instead.")

    result.update({
        "status": "completed", "analysis_mode": "gemini_assisted", "llm_status": "completed",
        "laboratory_values": lab_results, "abnormal_values": deterministic["abnormal_values"],
        "normal_values": deterministic["normal_values"], "extracted_evidence": deterministic["extracted_evidence"],
        "relevant_knowledge": knowledge,
        "clinical_note": "LLM-assisted decision support grounded in supplied report evidence; not a diagnosis. Clinician review is required.",
    })
    for key in ("report_type", *_LIST_FIELDS, "summary"):
        result.setdefault(key, None if key == "report_type" else [])
    return result
