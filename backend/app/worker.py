"""Standalone Render worker for durable Supabase-backed analysis jobs."""

import logging
import os
import signal
import time

from app.db.supabase import supabase
from app.services.analysis_jobs import finish_analysis_job, update_job_progress

logger = logging.getLogger("mahip.worker")
POLL_SECONDS = max(1.0, float(os.getenv("ANALYSIS_WORKER_POLL_SECONDS", "2")))
_running = True


def _stop(_signum, _frame):
    global _running
    _running = False


def _one(data):
    return data[0] if isinstance(data, list) and data else data


def claim_job():
    return _one(supabase.rpc("claim_analysis_job").execute().data)


def _mark_target_retrying(job: dict) -> None:
    if job["job_type"] == "report":
        supabase.table("medical_reports").update({"analysis_status": "processing"}).eq("id", job["target_id"]).execute()
    elif job["job_type"] == "image":
        supabase.table("medical_images").update({"analysis_status": "processing"}).eq("id", job["target_id"]).execute()
    else:
        supabase.table("cases").update({"status": "processing", "failure_reason": None}).eq("id", job["target_id"]).execute()


def execute_job(job: dict) -> bool:
    update_job_progress(job["id"], "running_" + job["job_type"])
    if job["job_type"] == "report":
        from app.api.reports import _analyze_report_task
        return bool(_analyze_report_task(job["target_id"]))
    if job["job_type"] == "image":
        from app.api.images import _analyze_image_task
        return bool(_analyze_image_task(job["target_id"]))
    if job["job_type"] == "orchestrator":
        from app.api.orchestrator import _run_case_background
        from app.schemas.case import OrchestratorRequest
        payload = OrchestratorRequest.model_validate(job["payload"])
        return bool(_run_case_background(job["target_id"], payload))
    raise ValueError("Unsupported analysis job type.")


def process_once() -> bool:
    job = claim_job()
    if not job:
        return False
    try:
        succeeded = execute_job(job)
        finished = finish_analysis_job(job["id"], succeeded, None if succeeded else "Analysis failed; see the protected result record.")
        if finished and finished.get("status") == "queued":
            _mark_target_retrying(job)
        return True
    except Exception as exc:
        logger.error("Analysis worker job failed (%s).", type(exc).__name__)
        try:
            finished = finish_analysis_job(job["id"], False, "Worker execution failed; retry scheduled when attempts remain.")
            if finished and finished.get("status") == "queued":
                _mark_target_retrying(job)
        except Exception as finish_exc:
            logger.error("Unable to persist worker failure state (%s).", type(finish_exc).__name__)
        return True


def main():
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    logger.info("MAHIP analysis worker started.")
    while _running:
        if not process_once():
            time.sleep(POLL_SECONDS)
    logger.info("MAHIP analysis worker stopped.")


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    main()
