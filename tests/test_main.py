import json
import runpy
import sys
from unittest.mock import Mock

import pytest

from main import main, run_pipeline


def test_cli_exits_with_error_when_apify_times_out(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr("apify_client.run_google_maps_scraper", Mock(side_effect=TimeoutError("provider timeout")))

    with pytest.raises(SystemExit) as error:
        main()

    assert error.value.code == 1


def test_batch_cli_writes_failure_report_and_exits_one(monkeypatch, tmp_path, caplog):
    monkeypatch.chdir(tmp_path)
    config = {"targets": [{"city": "Austin", "category": "Dentist", "limit": 10}]}
    (tmp_path / "batch_config.json").write_text(json.dumps(config))
    monkeypatch.setattr(sys, "argv", ["batch_processor.py"])
    monkeypatch.setattr("apify_client.run_google_maps_scraper", Mock(side_effect=TimeoutError("provider timeout")))

    with pytest.raises(SystemExit) as error:
        runpy.run_module("batch_processor", run_name="__main__")

    assert error.value.code == 1
    assert "Config file not found" not in caplog.text
    report, = (tmp_path / "data").glob("batch_results_*.json")
    assert json.loads(report.read_text()) == [
        {"city": "Austin", "category": "Dentist", "status": "failed", "error": "provider timeout"}
    ]


def test_email_lookup_preserves_existing_email_on_shared_website(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    website = "https://branches.example"
    raw_leads = [
        {"title": "North Branch", "website": website, "email": "north@branches.example"},
        {"title": "South Branch", "website": website},
    ]
    monkeypatch.setattr("apify_client.get_demo_data", lambda: raw_leads)
    monkeypatch.setattr("email_scraper.scrape_emails_concurrently",
                        lambda urls, max_workers: {website: "hello@branches.example"})

    leads = run_pipeline("Austin", "Dentist", 2, dry_run=True, agent_mode=False, find_emails=True)

    assert leads.set_index("name")["email"].to_dict() == {
        "North Branch": "north@branches.example",
        "South Branch": "hello@branches.example",
    }
