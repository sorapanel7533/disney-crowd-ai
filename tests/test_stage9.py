import json
import sqlite3
from pathlib import Path
import subprocess

import pandas as pd
import pytest

import collection_monitor as monitor
import collection_session as session
import reliability as r
import utils


@pytest.fixture
def park_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DISNEY_DB_DIR", str(tmp_path))
    monkeypatch.setenv("DISNEY_DISABLE_REMOTE_SYNC", "1")
    conn, _ = utils.connect_db("disneyland.db")
    yield conn
    conn.close()


def test_slots_use_official_hours_and_distinguish_closed_and_failed_attempts(park_db):
    conn = park_db
    with conn:
        conn.execute("""INSERT INTO park_hours
            (park,target_date,source,observed_at,open_hour,close_hour)
            VALUES ('Disneyland','2026-12-04','official_calendar_archive_fixture','2026-12-02',10,20)""")
    park = "Disneyland"

    def sample(start, *, minutes=2, fetched=None):
        stamp = r.utc(start) + pd.Timedelta(minutes=minutes)
        payload = {"rides": [{"id": i + 100, "name": str(i), "is_open": i == 0, "wait_time": 0,
                              "last_updated": r.iso(stamp)} for i in range(32)]}
        frame = r.parse_queue(payload, park, fetched_at=fetched or (stamp + pd.Timedelta(minutes=1)))
        return r.save_observations(conn, frame, None, None, park)
    assert sample("2026-12-04 10:00") == 32
    assert sample("2026-12-04 10:00") == 0
    # Same ride data fetched long after an old source slot must not close the gap.
    assert sample("2026-12-04 10:15", fetched=r.utc("2026-12-04 11:01")) == 32
    with conn:
        for i, data in enumerate((
            {"observation_status": "failed", "failure_class": "api_fetch"},
            {"observation_status": "success"},
        )):
            time = r.iso(r.utc("2026-12-04 10:30") + pd.Timedelta(minutes=i))
            conn.execute("INSERT INTO operation_runs VALUES (?,?,?,?,?,?,?)",
                         (str(i), time, time, "schedule", str(i), data["observation_status"], json.dumps(data)))
    report = monitor.summarize(conn, park, "2026-12-04 11:05")
    assert report["windows"][0]["attempt_rate"] == 0.5
    assert report["windows"][0]["observed"] == 1
    assert report["windows"][0]["slots"] == 4
    assert report["windows"][0]["longest_gap_minutes"] == 45
    assert report["failure_counts"]["recovered"] == 1
    assert report["status"] == "異常"
    assert report["last_observed_jst"].endswith("10:02:00+09:00")
    assert report["windows"][3]["slots"] > report["windows"][0]["slots"]


def test_scheduled_worker_does_not_wait_even_when_off_hours(tmp_path, monkeypatch):
    calls = []
    def collect(folder, **kwargs):
        calls.append(kwargs)
        return [{"status": "success"}]
    monkeypatch.setattr(session.collector, "collect", collect)
    summary = session.run(tmp_path, scheduled=True, clock=lambda: r.utc("2026-12-04 03:07"),
                          sleeper=lambda *_: pytest.fail("Scheduled worker must finish after one sample"))
    assert summary["samples"] == 1
    assert calls == [{"force": False, "context": False, "scheduled": True, "hourly": False}]


def test_push_retries_same_commit_without_recollecting(monkeypatch, tmp_path):
    calls, waited = [], []
    def git(args, **kwargs):
        command = args[3:]
        calls.append(command)
        if command[0] == "push" and calls.count(command) < 3:
            raise subprocess.CalledProcessError(1, args)
        return subprocess.CompletedProcess(args, 0, stdout="alcohol.db\n")
    monkeypatch.setattr(session.subprocess, "run", git)
    monkeypatch.setattr(session.time, "sleep", waited.append)
    assert session.persist(tmp_path) == 3
    assert waited == [1, 2]
    assert sum(c[0] == "commit" for c in calls) == 1
    assert calls[-1] == ["push", "origin", "HEAD:crowd-data"]


def test_actions_does_not_start_with_empty_databases_or_multi_hour_job():
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/collect.yml").read_text(encoding="utf-8")
    assert "7 * * * *" in workflow
    assert "22,37,52 23,0-12 * * *" in workflow
    assert "--scheduled --push" in workflow
    assert "--minutes 330" not in workflow
    assert "test -s .data/disneyland.db" in workflow
    assert "test -s .data/disneysea.db" in workflow

