import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.agents.diagnosis_agent import generate_support_summary
from app.agents.image_agent import analyze_image
from app.agents.patient_agent import extract_symptoms
from app.agents.rag_agent import retrieve_knowledge
from app.agents.report_agent import analyze_report
from app.core.config import get_settings
from app.db.supabase import supabase
from app.services.storage import download_file

logger = logging.getLogger(__name__)
settings = get_settings()


def _log(
    case_id: str,
    agent_name: str,
    started: float,
    output: dict,
    status="success",
):
    supabase.table("agent_logs").insert({
        "case_id": case_id,
        "agent_name": agent_name,
        "agent_type": "specialized",
        # Agent outputs contain patient details. Persist execution status only.
        "output_data": {"status": status},
        "status": status,
        "execution_time_ms": int(
            (time.perf_counter() - started) * 1000
        ),
    }).execute()


def _set_agent_status(case_id: str, agent_name: str, status: str) -> None:
    """Persist progress without copying patient input into agent logs."""
    row = supabase.table("cases").select("workflow_status").eq("id", case_id).maybe_single().execute().data or {}
    workflow = row.get("workflow_status") or {}
    workflow[agent_name] = status
    supabase.table("cases").update({"workflow_status": workflow}).eq("id", case_id).execute()


def run_case(
    case_id: str,
    patient_id: str,
    symptoms_text: str,
    report_id: str | None,
    image_id: str | None,
    medical_history: str = "",
    clinical_observations: str = "",
    symptom_duration: str = "",
    symptom_severity: str = "",
    medication_history: str = "",
    allergies: str = "",
):

    # ---------------------------------------------------------
    # 1. Patient Interaction Agent
    # ---------------------------------------------------------
    started = time.perf_counter()

    patient_record = supabase.table("patients").select(
        "patient_type,existing_conditions,current_medications,initial_observations,medical_history,allergies"
    ).eq("id", patient_id).maybe_single().execute().data or {}
    patient_record_context = "\n".join(
        f"{label}: {patient_record[field]}"
        for field, label in (
            ("existing_conditions", "Existing conditions"),
            ("current_medications", "Current medications"),
            ("initial_observations", "Initial observations"),
        )
        if patient_record.get(field)
    )
    patient_context = "\n".join(part for part in (symptoms_text, clinical_observations, patient_record_context) if part)
    full_history_context = "\n".join(part for part in (medical_history, patient_record_context, patient_record.get("medical_history") or "") if part)
    patient_allergies = allergies or patient_record.get("allergies") or ""
    patient_medications = medication_history or patient_record.get("current_medications") or ""
    patient_history = full_history_context
    symptoms = extract_symptoms(
        patient_context,
        duration=symptom_duration,
        severity=symptom_severity,
        medical_history=patient_history,
        medication_history=patient_medications,
        allergies=patient_allergies,
    )
    symptoms["clinical_observations"] = clinical_observations or None
    _set_agent_status(case_id, "patient_agent", "completed")

    _log(
        case_id,
        "patient_agent",
        started,
        symptoms,
    )

    # ---------------------------------------------------------
    # 2. Medical Report Agent
    # ---------------------------------------------------------
    report_result = None
    report_text = ""

    if report_id:

        _set_agent_status(case_id, "report_agent", "processing")

        started = time.perf_counter()

        try:
            result = (
                supabase.table("medical_reports").select("*")
                .eq("id", report_id).single().execute()
            )
            if not result.data:
                raise ValueError("Medical report not found.")
            row = result.data
            report_text = row.get("extracted_text", "")
            if not report_text.strip():
                raise ValueError("The report has no extracted text to analyze.")
            report_result = analyze_report(report_text)
            if not isinstance(report_result, dict):
                raise RuntimeError("The report agent returned an invalid result.")
            supabase.table("medical_reports").update({
                "analysis_status": "completed",
                "analysis_result": report_result,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", report_id).execute()
            report_status = report_result.get("status")
            _set_agent_status(
                case_id, "report_agent",
                "completed" if report_status not in {"analysis_unavailable", "partial_analysis", "failed"} else report_status,
            )
        except Exception as exc:
            report_result = {
                "status": "failed",
                "message": "The report could not be analyzed. The case continues with other available evidence.",
                "clinical_note": "No report interpretation was produced; clinician review is required.",
            }
            try:
                supabase.table("medical_reports").update({
                    "analysis_status": "failed",
                    "analysis_result": report_result,
                }).eq("id", report_id).execute()
            except Exception as persist_exc:
                logger.error("Unable to persist failed report status (%s).", type(persist_exc).__name__)
            _set_agent_status(case_id, "report_agent", "failed")
            logger.error("Orchestrated report analysis failed (%s).", type(exc).__name__)

        _log(
            case_id,
            "report_agent",
            started,
            report_result,
            status="failed" if report_result.get("status") == "failed" else "success",
        )

    # ---------------------------------------------------------
    # 3. Medical Image / X-ray Agent
    # ---------------------------------------------------------
    image_result = None

    if image_id:

        _set_agent_status(case_id, "image_agent", "processing")

        started = time.perf_counter()

        result = (
            supabase
            .table("medical_images")
            .select("*")
            .eq("id", image_id)
            .single()
            .execute()
        )

        if not result.data:
            raise ValueError(
                "Medical image not found."
            )

        row = result.data

        storage_path = row.get("file_url")

        if not storage_path:
            raise ValueError(
                "Medical image storage path is missing."
            )

        temp_path = None

        try:
            # Download the private image using the
            # server-side Supabase client.
            supabase.table("medical_images").update({
                "analysis_status": "processing",
            }).eq("id", image_id).execute()
            image_bytes = download_file(settings.images_bucket, storage_path)

            suffix = (
                Path(
                    row.get(
                        "file_name",
                        "xray.jpg",
                    )
                ).suffix
                or ".jpg"
            )

            with NamedTemporaryFile(
                delete=False,
                suffix=suffix,
            ) as temp_file:

                temp_file.write(
                    image_bytes
                )

                temp_path = temp_file.name

            # Run the actual X-ray model
            image_result = analyze_image(
                temp_path
            )

            # Store the result with the image record
            supabase.table(
                "medical_images"
            ).update({
                "analysis_status": "completed",
                "analysis_result": image_result,
                "prediction": image_result,
                "confidence": image_result.get("confidence"),
                "findings": image_result.get("prediction"),
                "model_name": image_result.get("model_architecture", "DenseNet-121"),
                "model_version": image_result.get("model_version"),
            }).eq(
                "id",
                image_id,
            ).execute()
            _set_agent_status(case_id, "image_agent", "completed")

            _log(
                case_id,
                "image_agent",
                started,
                image_result,
            )

        except FileNotFoundError:

            image_result = {
                "status": "model_not_available",
                "message": "The X-ray model is unavailable on this server.",
                "clinical_note": (
                    "The X-ray model is not currently "
                    "available. No image classification "
                    "was performed."
                ),
            }

            _log(
                case_id,
                "image_agent",
                started,
                image_result,
                status="failed",
            )
            supabase.table("medical_images").update({
                "analysis_status": "failed",
                "analysis_result": image_result,
            }).eq("id", image_id).execute()
            _set_agent_status(case_id, "image_agent", "unavailable")

        except Exception as exc:

            image_result = {
                "status": "analysis_failed",
                "message": "The image could not be analyzed.",
                "clinical_note": (
                    "The image could not be analyzed. "
                    "Professional review is required."
                ),
            }

            _log(
                case_id,
                "image_agent",
                started,
                image_result,
                status="failed",
            )
            supabase.table("medical_images").update({
                "analysis_status": "failed",
                "analysis_result": image_result,
            }).eq("id", image_id).execute()
            _set_agent_status(case_id, "image_agent", "failed")
            logger.error("Orchestrated X-ray analysis failed (%s).", type(exc).__name__)

        finally:

            if temp_path:
                Path(
                    temp_path
                ).unlink(
                    missing_ok=True
                )

    # ---------------------------------------------------------
    # 4. Medical Knowledge RAG Agent
    # ---------------------------------------------------------
    started = time.perf_counter()

    query_parts = [
        patient_context,
        medical_history,
    ]

    if report_id and report_text:
        query_parts.append(report_text[:10000])

    if report_result:

        query_parts.append(
            str(
                report_result.get(
                    "reported_findings",
                    [],
                )
            )
        )

        query_parts.append(
            str(
                report_result.get(
                    "summary",
                    "",
                )
            )
        )

    if image_result:

        query_parts.append(
            str(
                image_result.get(
                    "prediction",
                    "",
                )
            )
        )

    query = " ".join(
        part for part in query_parts
        if part
    )

    rag_error = None
    try:
        knowledge = retrieve_knowledge(query, top_k=5)
    except Exception as exc:
        rag_error = "Knowledge retrieval was unavailable; the case continues with source evidence only."
        knowledge = {
            "query": query,
            "result_count": 0,
            "knowledge": [],
            "sources": [],
            "status": "failed",
            "clinical_note": rag_error,
        }
        logger.error("Orchestrated RAG retrieval failed (%s).", type(exc).__name__)
    _set_agent_status(case_id, "rag_agent", "completed" if knowledge.get("result_count", len(knowledge.get("knowledge", []))) else "no_results")

    _log(
        case_id,
        "rag_agent",
        started,
        knowledge,
    )

    # ---------------------------------------------------------
    # 5. Diagnosis Support Agent
    # ---------------------------------------------------------
    started = time.perf_counter()

    support = generate_support_summary(
        symptoms=symptoms,
        report=report_result,
        image=image_result,
        knowledge=knowledge,
        medical_history=full_history_context,
    )
    if rag_error:
        support.setdefault("uncertainties", []).insert(0, rag_error)
    support_valid = bool(
        support.get("clinical_summary")
        and isinstance(support.get("clinical_report"), dict)
        and support.get("supporting_evidence") is not None
        and support.get("uncertainties") is not None
    )
    _set_agent_status(case_id, "clinical_summary_agent", "completed" if support_valid else "failed")

    _log(
        case_id,
        "diagnosis_support_agent",
        started,
        support,
    )

    # ---------------------------------------------------------
    # 6. Save complete case result
    # ---------------------------------------------------------
    image_failed = bool(image_result and image_result.get("status") in {"analysis_failed", "model_not_available"})
    report_partial = bool(report_result and report_result.get("status") in {"failed", "partial_analysis", "analysis_unavailable"})
    case_status = "failed" if image_failed else ("partial" if report_partial or rag_error else "open")
    supabase.table(
        "cases"
    ).update({

        "symptoms": symptoms,

        "report_findings": report_result,

        "image_findings": image_result,

        "rag_context": knowledge,

        "possible_conditions": support.get(
            "possible_conditions",
            [],
        ),

        "supporting_evidence": support.get(
            "supporting_evidence",
            [],
        ),

        "uncertainties": support.get(
            "uncertainties",
            [],
        ),

        "risk_indicators": support.get(
            "risk_indicators",
            [],
        ),

        "recommended_next_steps": support.get(
            "recommended_next_steps",
            [],
        ),

        "clinical_summary": support.get(
            "clinical_summary"
        ),

        "clinical_report": support.get("clinical_report"),

        "medical_history": {
            "doctor_supplied_notes": medical_history,
            "symptom_duration": symptom_duration,
            "symptom_severity": symptom_severity,
            "medication_history": patient_medications,
            "allergies": patient_allergies,
            "patient_record_context": patient_record,
        },
        "workflow_status": {
            "patient_agent": "completed",
            **({"report_agent": report_result.get("status", "completed") if report_result and report_result.get("status") in {"failed", "partial_analysis", "analysis_unavailable"} else "completed"} if report_id else {}),
            **({"image_agent": "completed" if image_result and image_result.get("status") != "analysis_failed" and image_result.get("status") != "model_not_available" else "failed"} if image_id else {}),
            "rag_agent": "failed" if rag_error else ("completed" if knowledge.get("result_count", len(knowledge.get("knowledge", []))) else "no_results"),
            "clinical_summary_agent": "completed" if support_valid else "failed",
        },
        "failure_reason": "X-ray analysis failed; other available workflow results were saved." if image_failed else (rag_error if rag_error else None),
        # A generated analysis is open for clinician review; it is never
        # marked reviewed until a doctor explicitly records that review.
        "status": case_status,

    }).eq(
        "id",
        case_id,
    ).execute()

    # ---------------------------------------------------------
    # 7. Final multi-agent response
    # ---------------------------------------------------------
    return {
        "case_id": case_id,
        "patient_id": patient_id,
        "patient_context": patient_record,

        "status": case_status,

        "symptoms": symptoms,

        "report": report_result,

        "image": image_result,

        "knowledge": knowledge,

        "support": support,
        "clinical_report": support.get("clinical_report"),
        "workflow_status": {
            "patient_agent": "completed",
            **({"report_agent": report_result.get("status", "completed") if report_result and report_result.get("status") in {"failed", "partial_analysis", "analysis_unavailable"} else "completed"} if report_id else {}),
            **({"image_agent": "completed" if image_result and image_result.get("status") not in {"analysis_failed", "model_not_available"} else "failed"} if image_id else {}),
            "rag_agent": "failed" if rag_error else ("completed" if knowledge.get("result_count", len(knowledge.get("knowledge", []))) else "no_results"),
            "clinical_summary_agent": "completed" if support_valid else "failed",
        },

        "workflow": [
            "patient_agent",
            "report_agent" if report_id else None,
            "image_agent" if image_id else None,
            "rag_agent",
            "diagnosis_support_agent",
        ],

        "clinical_note": (
            "MAHIP provides AI-assisted research and "
            "decision-support information. The generated "
            "output is not a definitive medical diagnosis "
            "and should be reviewed by a qualified "
            "healthcare professional."
        ),
    }
