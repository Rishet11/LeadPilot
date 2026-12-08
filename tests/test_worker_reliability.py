"""Tests for worker reliability features (retry helpers + stale job recovery)."""

import json
from datetime import datetime, timedelta
from unittest.mock import Mock

import apify_client
import pytest
from tests import conftest as test_conftest

from api.database import Job, JobStatus, Lead
from api.worker import (
    _retry_delay_seconds,
    _select_outreach_text,
    process_job,
    recover_stuck_running_jobs,
)


def test_select_outreach_text_prefers_ai_outreach():
    lead = {
        "ai_outreach": "Primary outreach",
        "outreach_friendly": "Friendly fallback",
        "outreach_value": "Value fallback",
    }
    assert _select_outreach_text(lead) == "Primary outreach"


def test_select_outreach_text_falls_back_to_generated_variants():
    lead = {
        "outreach_friendly": "Friendly draft",
        "outreach_value": "Value draft",
        "outreach_direct": "Direct draft",
    }
    assert _select_outreach_text(lead) == "Friendly draft"


def test_retry_delay_seconds_is_exponential():
    assert _retry_delay_seconds(1, base_backoff_seconds=30) == 30
    assert _retry_delay_seconds(2, base_backoff_seconds=30) == 60
    assert _retry_delay_seconds(3, base_backoff_seconds=30) == 120


def test_recover_stuck_running_job_requeues_pending(db_session, monkeypatch):
    monkeypatch.setenv("LEADPILOT_WORKER_MAX_ATTEMPTS", "3")

    stale_started = datetime.utcnow() - timedelta(minutes=30)
    job = Job(
        customer_id=1,
        job_type="google_maps",
        targets="[]",
        status=JobStatus.RUNNING.value,
        started_at=stale_started,
        attempt_count=1,
    )
    db_session.add(job)
    db_session.commit()

    recovered = recover_stuck_running_jobs(
        db_session,
        now=datetime.utcnow(),
        timeout_seconds=60,
    )
    db_session.refresh(job)

    assert recovered == 1
    assert job.status == JobStatus.PENDING.value
    assert job.next_retry_at is not None
    assert "requeued" in (job.error_message or "").lower()


def test_recover_stuck_running_job_marks_failed_when_attempts_exhausted(db_session, monkeypatch):
    monkeypatch.setenv("LEADPILOT_WORKER_MAX_ATTEMPTS", "2")

    stale_started = datetime.utcnow() - timedelta(minutes=30)
    job = Job(
        customer_id=1,
        job_type="google_maps",
        targets="[]",
        status=JobStatus.RUNNING.value,
        started_at=stale_started,
        attempt_count=2,
    )
    db_session.add(job)
    db_session.commit()

    recovered = recover_stuck_running_jobs(
        db_session,
        now=datetime.utcnow(),
        timeout_seconds=60,
    )
    db_session.refresh(job)

    assert recovered == 1
    assert job.status == JobStatus.FAILED.value
    assert job.next_retry_at is None
    assert job.completed_at is not None
    assert "marked failed" in (job.error_message or "").lower()


def test_process_job_marks_completed_with_errors_on_partial_target_failures(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr("api.worker.SessionLocal", test_conftest.TestingSessionLocal)
    monkeypatch.chdir(tmp_path)

    def poll_run_status(run_id, **kwargs):
        if run_id == "Broken City":
            raise TimeoutError("provider timeout")
        return "SUCCEEDED"

    monkeypatch.setattr(apify_client, "run_google_maps_scraper",
                        lambda city, category, limit: {"run_id": city, "dataset_id": city})
    monkeypatch.setattr(apify_client, "poll_run_status", poll_run_status)
    monkeypatch.setattr(apify_client, "fetch_dataset",
                        lambda dataset_id: [{"title": "Healthy Lead", "categoryName": "Dentist"}])

    job = Job(
        customer_id=1,
        job_type="google_maps",
        targets=json.dumps([
            {"city": "Healthy City", "category": "Dentist", "limit": 10, "agent_mode": False},
            {"city": "Broken City", "category": "Dentist", "limit": 10},
        ]),
        status=JobStatus.PENDING.value,
    )
    db_session.add(job)
    db_session.commit()

    process_job(job.id)
    db_session.refresh(job)

    assert job.status == JobStatus.COMPLETED_WITH_ERRORS.value
    assert job.leads_found == 1
    assert "1/2 target(s) failed" in (job.error_message or "")
    assert "provider timeout" in (job.error_message or "")


def test_process_job_completes_with_zero_leads_for_empty_dataset(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr("api.worker.SessionLocal", test_conftest.TestingSessionLocal)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(apify_client, "run_google_maps_scraper",
                        lambda city, category, limit: {"run_id": city, "dataset_id": city})
    monkeypatch.setattr(apify_client, "poll_run_status", lambda run_id, **kwargs: "SUCCEEDED")
    monkeypatch.setattr(apify_client, "fetch_dataset", lambda dataset_id: [])

    job = Job(
        customer_id=1,
        job_type="google_maps",
        targets=json.dumps([{"city": "Austin", "category": "Dentist", "limit": 10}]),
        status=JobStatus.PENDING.value,
    )
    db_session.add(job)
    db_session.commit()

    process_job(job.id)
    db_session.refresh(job)

    assert job.status == JobStatus.COMPLETED.value
    assert job.leads_found == 0
    assert job.error_message is None
    assert job.next_retry_at is None
    assert db_session.query(Lead).count() == 0


def test_process_job_preserves_committed_lead_count_when_usage_update_fails(db_session, monkeypatch):
    monkeypatch.setattr("api.worker.SessionLocal", test_conftest.TestingSessionLocal)
    monkeypatch.setenv("LEADPILOT_WORKER_MAX_ATTEMPTS", "1")
    monkeypatch.setattr("batch_processor.process_batch_targets",
                        Mock(return_value=[{"name": "Saved Lead"}]))
    monkeypatch.setattr("api.worker.increment_usage", Mock(side_effect=RuntimeError("usage update failed")))

    job = Job(
        customer_id=1,
        job_type="google_maps",
        targets=json.dumps([{"city": "Austin", "category": "Dentist", "limit": 10}]),
        status=JobStatus.PENDING.value,
    )
    db_session.add(job)
    db_session.commit()

    process_job(job.id)
    db_session.refresh(job)

    assert job.status == JobStatus.FAILED.value
    assert "usage update failed" in (job.error_message or "")
    assert db_session.query(Lead).one().name == "Saved Lead"
    assert job.leads_found == 1


@pytest.mark.parametrize("max_attempts, expected_status", [(3, JobStatus.PENDING), (1, JobStatus.FAILED)])
def test_process_job_clears_progress_when_all_targets_fail(db_session, monkeypatch, max_attempts, expected_status):
    monkeypatch.setattr("api.worker.SessionLocal", test_conftest.TestingSessionLocal)
    monkeypatch.setenv("LEADPILOT_WORKER_MAX_ATTEMPTS", str(max_attempts))

    def poll_run_status(run_id, *, dataset_id, progress_callback):
        if run_id == "Fail One":
            progress_callback(7)
            raise TimeoutError("provider unavailable")
        return "TIMED-OUT"

    monkeypatch.setattr(apify_client, "run_google_maps_scraper",
                        lambda city, category, limit: {"run_id": city, "dataset_id": city})
    monkeypatch.setattr(apify_client, "poll_run_status", poll_run_status)

    job = Job(
        customer_id=1,
        job_type="google_maps",
        targets=json.dumps([
            {"city": "Fail One", "category": "Dentist", "limit": 10},
            {"city": "Fail Two", "category": "Dentist", "limit": 10},
        ]),
        status=JobStatus.PENDING.value,
    )
    db_session.add(job)
    db_session.commit()

    process_job(job.id)
    db_session.refresh(job)

    assert job.status == expected_status.value
    assert (job.next_retry_at is not None) == (expected_status == JobStatus.PENDING)
    assert job.leads_found == 0
    assert f"attempt 1/{max_attempts} failed" in (job.error_message or "").lower()
    assert "provider unavailable" in (job.error_message or "")
    assert "TIMED-OUT" in (job.error_message or "")
