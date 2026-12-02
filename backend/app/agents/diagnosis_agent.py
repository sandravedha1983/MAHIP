from app.services.llm import LLMService

llm = LLMService()


def generate_support_summary(
    symptoms: dict,
    report: dict | None,
    image: dict | None,
    knowledge: dict,
    medical_history: str = "",
) -> dict:
    fallback = {
        "possible_conditions": [],
        "supporting_evidence": [],
        "uncertainties": [
            "This prototype does not establish a diagnosis.",
            "Clinical examination and professional interpretation may be required.",
        ],
        "risk_indicators": symptoms.get("urgency_flags", []),
        "recommended_next_steps": [
            "Review the available evidence with a qualified healthcare professional."
        ],
        "clinical_summary": "AI-generated clinical-support summary; not a definitive diagnosis.",
    }

    prompt = {
        "symptoms": symptoms,
        "report": report,
        "image": image,
        "knowledge": knowledge,
        "medical_history": medical_history,
    }

    if llm.settings.llm_provider != "gemini":
        result = {**fallback, "analysis_mode": "rules_based_summary", "status": "llm_unavailable"}
    else:
        try:
            result = llm.generate_json(
                "You are a clinical decision-support assistant. "
                "Summarize evidence conservatively, preserve uncertainty, do not diagnose, "
                "and never invent patient facts. Return the requested JSON fields.",
                str(prompt),
                fallback,
            )
            if not isinstance(result, dict):
                raise RuntimeError("The configured provider returned an invalid clinical summary.")
            result.update({"analysis_mode": "gemini_assisted", "status": "completed"})
        except Exception as exc:
            import logging
            logging.getLogger(__name__).error("Clinical summary LLM unavailable (%s).", type(exc).__name__)
            result = {
                **fallback,
                "analysis_mode": "rules_based_fallback",
                "status": "llm_unavailable",
                "uncertainties": [*fallback["uncertainties"], "AI-generated summary is unavailable; only a generic review reminder is provided."],
            }
    result["clinical_note"] = (
        "Decision-support information only; not a diagnosis. "
        "The analysis_mode and status fields identify whether an LLM was available. "
        "Clinical review by a qualified professional is required."
    )
    return result
