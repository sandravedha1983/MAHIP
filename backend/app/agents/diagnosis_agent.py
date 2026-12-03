"""Conservative case-level evidence integration for doctor review."""

import logging
from typing import Any

from app.services.llm import LLMService

logger = logging.getLogger(__name__)
llm = LLMService()


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(item) for item in value if item)
    return str(value).strip()


def _build_evidence_report(symptoms: dict, report: dict | None, image: dict | None, knowledge: dict, medical_history: str) -> dict:
    rows = list((report or {}).get("laboratory_values") or [])
    high = [row for row in rows if row.get("interpretation") == "high"]
    low = [row for row in rows if row.get("interpretation") == "low"]
    normal = [row for row in rows if row.get("interpretation") == "within_reported_range"]
    unknown = [row for row in rows if row.get("interpretation") == "unknown"]
    symptoms_list = symptoms.get("reported_symptoms") or []
    image_prediction = (image or {}).get("prediction")

    supporting_evidence = [row.get("source_line") for row in rows if row.get("source_line")]
    supporting_evidence.extend(f"Reported symptom: {item}" for item in symptoms_list)
    if image_prediction:
        supporting_evidence.append(f"Image model output: {image_prediction}")
    if not supporting_evidence:
        supporting_evidence.append("No report, symptom, or image evidence was supplied.")

    considerations = [
        f"{row.get('test_name', 'A laboratory result')} is reported outside the supplied interval; this requires clinician correlation and does not establish a diagnosis."
        for row in high + low
    ]
    if image_prediction:
        considerations.append(f"The image model classified the supplied image as {image_prediction}; this is an AI classification, not a radiologist interpretation or confirmed diagnosis.")
    if not considerations:
        considerations.append("No supported abnormal laboratory or image finding was available for clinical consideration.")

    uncertainties = [
        "This integrated report is decision support only and does not establish a diagnosis or treatment plan.",
        "Clinical examination, vital signs, result trends, specimen context, and clinician interpretation were not supplied unless explicitly listed above.",
    ]
    if not symptoms_list:
        uncertainties.append("Presenting complaints were not provided.")
    if not medical_history.strip():
        uncertainties.append("Relevant medical history was not provided.")
    if not rows:
        uncertainties.append("No structured laboratory report evidence was available.")
    if unknown:
        uncertainties.append("Some laboratory results could not be compared because their interval or flag was unavailable.")
    if not image:
        uncertainties.append("No X-ray or image analysis was attached to this case.")
    if not knowledge.get("result_count", len(knowledge.get("knowledge", []))):
        uncertainties.append("No relevant medical knowledge source was retrieved.")

    clinical_summary = (
        f"Available evidence includes {len(symptoms_list)} reported symptom(s), {len(rows)} structured laboratory result(s), "
        f"and {'one image model result' if image_prediction else 'no image model result'}. "
        f"The extracted laboratory evidence includes {len(high)} high, {len(low)} low, {len(normal)} within-range, "
        f"and {len(unknown)} not-comparable result(s). Further interpretation requires qualified clinical review."
    )
    report_analysis = _text((report or {}).get("summary")) or ("Structured laboratory evidence is available for review." if rows else "No medical report analysis is available.")
    clinical_report = {
        "title": "Clinical Assessment Report",
        "presenting_complaints": symptoms_list,
        "symptom_duration": symptoms.get("duration"),
        "symptom_severity": symptoms.get("severity"),
        "relevant_medical_history": medical_history or symptoms.get("medical_history"),
        "medication_history": symptoms.get("medication_history"),
        "allergies": symptoms.get("allergies"),
        "clinical_observations": symptoms.get("clinical_observations"),
        "medical_report_analysis": report_analysis,
        "laboratory_findings": {"high": high, "low": low, "within_reported_range": normal, "unknown": unknown},
        "image_analysis": image,
        "relevant_medical_knowledge": knowledge.get("sources") or [],
        "integrated_clinical_considerations": considerations,
        "supporting_evidence": supporting_evidence,
        "missing_information_and_uncertainties": uncertainties,
        "suggested_clinical_review": [
            "Review the original source reports and correlate findings with the patient's history and examination.",
            "Consider repeat or additional evaluation only when clinically indicated by the responsible clinician.",
        ],
        "follow_up_questions": [
            "What symptoms, examination findings, medications, and prior results should be considered alongside these findings?",
            "Is follow-up testing or specialist review clinically indicated?",
        ],
        "overall_assessment": clinical_summary,
        "limitations_and_disclaimer": "AI-assisted evidence integration only; not a diagnosis, radiology report, or treatment recommendation.",
    }
    return {
        "status": "completed",
        "analysis_mode": "evidence_integration_only",
        "possible_conditions": [],
        "supporting_evidence": supporting_evidence,
        "uncertainties": uncertainties,
        "risk_indicators": symptoms.get("urgency_flags", []),
        "recommended_next_steps": clinical_report["suggested_clinical_review"],
        "clinical_summary": clinical_summary,
        "clinical_report": clinical_report,
        "clinical_note": "Decision-support information only; not a diagnosis. Qualified clinical review is required.",
    }


def generate_support_summary(symptoms: dict, report: dict | None, image: dict | None, knowledge: dict, medical_history: str = "") -> dict:
    deterministic = _build_evidence_report(symptoms, report, image, knowledge, medical_history)
    if llm.settings.llm_provider != "gemini" or not llm.settings.gemini_allow_medical_data:
        deterministic["llm_status"] = "disabled_by_privacy_policy"
        return deterministic

    prompt = {
        "symptoms": symptoms,
        "medical_report_evidence": (report or {}).get("laboratory_values", []),
        "image_model_output": image,
        "retrieved_knowledge": knowledge.get("sources", []),
        "medical_history": medical_history,
    }
    try:
        result = llm.generate_json(
            "Create a cautious clinical-support report from only the supplied structured evidence. "
            "Do not diagnose, prescribe, invent facts, values, ranges, history, or image findings. "
            "Return clinical_summary, supporting_evidence, uncertainties, recommended_next_steps, "
            "and clinical_report with the same sections as the supplied evidence report.",
            str(prompt),
            {},
        )
        if not isinstance(result, dict) or not result.get("clinical_summary"):
            raise ValueError("The clinical summary response was incomplete.")
        deterministic.update({
            key: result[key]
            for key in ("clinical_summary", "supporting_evidence", "uncertainties", "recommended_next_steps", "clinical_report")
            if key in result and result[key]
        })
        deterministic["analysis_mode"] = "gemini_assisted"
        deterministic["llm_status"] = "completed"
    except Exception as exc:
        logger.error("Clinical summary LLM unavailable (%s).", type(exc).__name__)
        deterministic["llm_status"] = "partial_fallback"
    return deterministic
