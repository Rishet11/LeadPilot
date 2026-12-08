import csv
import json
import runpy
import sys
from datetime import datetime
from unittest.mock import Mock

import pandas as pd
import pytest

from main import _export_leads, main, run_pipeline


def test_cli_exits_with_error_when_apify_times_out(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr("apify_client.run_google_maps_scraper", Mock(side_effect=TimeoutError("provider timeout")))

    with pytest.raises(SystemExit) as error:
        main()

    assert error.value.code == 1


def test_empty_maps_run_replaces_latest_csv_and_writes_timestamped_csv(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["main.py", "--find-emails"])
    monkeypatch.setattr("apify_client.run_google_maps_scraper",
                        lambda city, category, limit: {"run_id": "run", "dataset_id": "dataset"})
    monkeypatch.setattr("apify_client.poll_run_status", lambda run_id, **kwargs: "SUCCEEDED")
    monkeypatch.setattr("apify_client.fetch_dataset", Mock(side_effect=[[{"title": "Old Lead"}], []]))
    clock = Mock()
    clock.now.side_effect = [datetime(2026, 1, 1), datetime(2026, 1, 1, 0, 0, 1)]
    monkeypatch.setattr("main.datetime", clock)

    run_pipeline("Austin", "Dentist", 10, agent_mode=False)
    data_dir = tmp_path / "data"
    latest = data_dir / "leads.csv"
    assert "Old Lead" in latest.read_text()

    score = Mock()
    monkeypatch.setattr("scorer.score_dataframe", score)
    main()

    timestamped, = data_dir.glob("leads_20260101_000001*.csv")
    for path in (latest, timestamped):
        with path.open(newline="") as csv_file:
            rows = csv.DictReader(csv_file)
            assert {"name", "email", "lead_score", "source"} <= set(rows.fieldnames)
            assert list(rows) == []
    score.assert_not_called()


def test_exports_in_the_same_second_keep_both_timestamped_csvs(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("main.datetime", Mock(now=lambda: datetime(2026, 1, 1)))

    _export_leads(pd.DataFrame({"name": ["First Lead"]}))
    _export_leads(pd.DataFrame({"name": ["Second Lead"]}))

    timestamped = list((tmp_path / "data").glob("leads_20260101_000000*.csv"))
    assert len(timestamped) == 2
    assert {pd.read_csv(path).at[0, "name"] for path in timestamped} == {"First Lead", "Second Lead"}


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
