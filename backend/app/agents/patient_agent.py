"""Symptom/history structuring without returning diagnostic claims."""

import json
import re

from app.services.llm import LLMService


llm = LLMService()
_DURATION = re.compile(r"\b\d+\s*(?:hours?|days?|weeks?|months?|years?)\b", re.IGNORECASE)


def extract_symptoms(
    text: str,
    *,
    duration: str = "",
    severity: str = "",
    medical_history: str = "",
    medication_history: str = "",
    allergies: str = "",
) -> dict:
    duration = duration.strip() or next(iter(_DURATION.findall(text)), "")
    fallback = {
        "reported_symptoms": [part.strip() for part in re.split(r"[,;\n]+", text) if part.strip()],
        "duration": duration or None,
        "severity": severity.strip() or None,
        "medical_history": medical_history.strip() or None,
        "medication_history": medication_history.strip() or None,
        "allergies": allergies.strip() or None,
        "possible_considerations": [],
        "relevant_missing_information": [
            field for field, value in (
                ("Duration", duration),
                ("Severity", severity),
                ("Medication history", medication_history),
                ("Allergies", allergies),
            ) if not value.strip()
        ],
        "follow_up_questions": [],
        "urgency_flags": [],
        "clinical_note": "Structured patient-reported information only; no diagnosis or urgency determination was made.",
    }

    if llm.settings.llm_provider != "gemini":
        return {**fallback, "analysis_mode": "structured_extraction_only", "status": "llm_unavailable"}

    prompt = {
        "symptoms": text,
        "duration": duration,
        "severity": severity,
        "medical_history": medical_history,
        "medication_history": medication_history,
        "allergies": allergies,
    }
    try:
        result = llm.generate_json(
            "Structure only the explicitly reported patient information. Return JSON fields: "
            "reported_symptoms, duration, severity, medical_history, medication_history, "
            "allergies, possible_considerations, relevant_missing_information, "
            "follow_up_questions, urgency_flags. You may describe general clinical "
            "considerations but never give a definitive diagnosis or invent any patient fact. "
            "Only include an urgency flag when the supplied text explicitly reports a recognized "
            "emergency symptom; otherwise return an empty list. Explain uncertainty.",
            json.dumps(prompt, ensure_ascii=False),
            fallback,
        )
        if not isinstance(result, dict):
            raise RuntimeError("The configured provider returned invalid symptom analysis.")
    except Exception as exc:
        import logging
        logging.getLogger(__name__).error("Symptom LLM analysis unavailable (%s).", type(exc).__name__)
        return {**fallback, "analysis_mode": "structured_extraction_only", "status": "llm_unavailable"}

    result.update({
        "analysis_mode": "gemini_assisted",
        "status": "completed",
        "reported_symptoms": result.get("reported_symptoms", fallback["reported_symptoms"]),
        "duration": duration or result.get("duration"),
        "severity": severity.strip() or result.get("severity"),
        "medical_history": medical_history.strip() or result.get("medical_history"),
        "medication_history": medication_history.strip() or result.get("medication_history"),
        "allergies": allergies.strip() or result.get("allergies"),
        "clinical_note": "LLM-assisted structuring of reported information; not a diagnosis. Clinician review is required.",
    })
    return result
