import os
from types import SimpleNamespace

import pytest


class _ImageQuery:
    def __init__(self, row):
        self.row = row

    def select(self, *_args):
        return self

    def update(self, data):
        self.row.update(data)
        return self

    def eq(self, *_args):
        return self

    def maybe_single(self):
        return self

    def execute(self):
        return SimpleNamespace(data=self.row)


class _ImageDatabase:
    def __init__(self, row):
        self.row = row

    def table(self, _name):
        return _ImageQuery(self.row)


@pytest.mark.skipif(os.name != "nt", reason="Windows process counters are platform-specific.")
def test_windows_memory_diagnostics_report_current_and_peak_rss():
    from app.services.memory import _windows_memory

    current = _windows_memory(peak=False)
    peak = _windows_memory(peak=True)

    assert current is not None and current > 0
    assert peak is not None and peak >= current


def test_worker_logs_startup_memory(monkeypatch):
    from app import worker

    stages = []
    monkeypatch.setattr(worker, "log_memory", stages.append)
    monkeypatch.setattr(worker.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(worker, "process_once", lambda: False)
    monkeypatch.setattr(worker.time, "sleep", lambda _seconds: setattr(worker, "_running", False))
    monkeypatch.setattr(worker, "_running", True)

    worker.main()

    assert stages[0] == "worker_startup"


def test_image_download_failure_is_persisted_as_failed(monkeypatch):
    from app.api import images
    from app.services.storage import StorageError

    row = {"id": "image-1", "file_url": "patient/xray.jpg", "file_name": "xray.jpg"}
    monkeypatch.setattr(images, "supabase", _ImageDatabase(row))

    def fail_download(*_args):
        raise StorageError("unavailable")

    monkeypatch.setattr(images, "download_file", fail_download)

    assert images._analyze_image_task("image-1") is False
    assert row["analysis_status"] == "failed"
    assert row["analysis_result"]["status"] == "failed"


def test_image_inference_memory_error_is_not_marked_completed(monkeypatch):
    from app.api import images

    row = {"id": "image-2", "file_url": "patient/xray.jpg", "file_name": "xray.jpg"}
    monkeypatch.setattr(images, "supabase", _ImageDatabase(row))
    monkeypatch.setattr(images, "download_file", lambda *_args: b"synthetic image bytes")

    def exhaust_memory(_path):
        raise MemoryError("worker limit")

    monkeypatch.setattr(images, "analyze_image", exhaust_memory)

    assert images._analyze_image_task("image-2") is False
    assert row["analysis_status"] == "failed"
    assert "memory limit" in row["analysis_result"]["message"]


def test_worker_retries_memory_failure_then_completes(monkeypatch):
    from app import worker

    job = {"id": "job-1", "job_type": "image", "target_id": "image-1"}
    execution_count = 0
    finish_results = iter(({"status": "queued"}, {"status": "completed"}))
    retried = []

    def execute(_job):
        nonlocal execution_count
        execution_count += 1
        if execution_count == 1:
            raise MemoryError("worker limit")
        return True

    monkeypatch.setattr(worker, "claim_job", lambda: job)
    monkeypatch.setattr(worker, "update_job_progress", lambda *_args: None)
    monkeypatch.setattr(worker, "execute_job", execute)
    monkeypatch.setattr(worker, "finish_analysis_job", lambda *_args: next(finish_results))
    monkeypatch.setattr(worker, "_mark_target_retrying", retried.append)
    monkeypatch.setattr(worker, "log_memory", lambda *_args: None)

    assert worker.process_once() is True
    assert worker.process_once() is True
    assert retried == [job]
    assert execution_count == 2
