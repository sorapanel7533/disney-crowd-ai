"""Track durable observations separately from collection attempts."""
import argparse
from datetime import timedelta
import json
import math
from pathlib import Path
import sqlite3

import pandas as pd

import reliability as r

PARK_FILES = {"Disneyland": "disneyland.db", "DisneySea": "disneysea.db"}
FACILITIES = {"Disneyland": 37, "DisneySea": 36}
GIT_WARNING_BYTES = 80 * 1024**2


def park_window(conn, park, day):
    midnight = pd.Timestamp(day, tz=r.JST)
    row = conn.execute(
        """SELECT open_hour, close_hour, source FROM park_hours
           WHERE park=? AND target_date=? AND source GLOB 'official*'
           AND open_hour>=0 AND close_hour>open_hour AND close_hour<=24
           ORDER BY substr(observed_at, 1, 10) DESC, observed_at DESC LIMIT 1""",
        (park, str(midnight.date())),
    ).fetchone()
    opening, closing, source = row or (9, 21, "推定 09:00〜21:00")
    return midnight + pd.Timedelta(hours=opening), midnight + pd.Timedelta(hours=closing), source


def summarize(conn, park, now=None, days=30):
    now = r.utc(now).tz_convert(r.JST)
    day = now.normalize()
    start = day - pd.Timedelta(days=days - 1)
    rows = conn.execute(
        """SELECT observed_at_utc,fetched_at_utc,ride_id,is_open,wait_time
           FROM wait_times WHERE park=? AND source='queue-times' AND quality='valid'
           AND datetime>=? AND observation_key IS NOT NULL""",
        (park, start.strftime("%Y-%m-%d %H:%M:%S")),
    )
    inventory = {}
    latest = None
    for observed, fetched, ride_id, is_open, wait in rows:
        if not observed or not fetched or ride_id is None:
            continue
        stamp, read = r.utc(observed).tz_convert(r.JST), r.utc(fetched).tz_convert(r.JST)
        slot = stamp.floor("15min")
        if stamp > now or read > now or read > slot + pd.Timedelta(minutes=30):
            continue
        inventory.setdefault(slot, set()).add(ride_id)
        if is_open == 1 and wait is not None and 0 <= wait <= 300:
            latest = stamp if latest is None else max(latest, stamp)
    required = math.ceil(FACILITIES[park] * 0.8)
    daily = []
    for date in pd.date_range(start, day):
        opening, closing, source = park_window(conn, park, date.date())
        slots = pd.date_range(opening.ceil("15min"), closing, freq="15min", inclusive="left")
        elapsed = [slot for slot in slots if slot + pd.Timedelta(minutes=15) <= now]
        observed, consecutive, longest = 0, 0, 0
        for slot in elapsed:
            if len(inventory.get(slot, ())) >= required:
                observed += 1
                consecutive = 0
            else:
                consecutive += 15
                longest = max(longest, consecutive)
        daily.append(dict(date=str(date.date()), source=source, expected=len(elapsed),
                          observed=observed, missing=len(elapsed) - observed, longest_gap_minutes=longest))
    operation_rows = conn.execute(
        """SELECT finished_at_utc, status, details_json FROM operation_runs
           WHERE finished_at_utc>=? AND finished_at_utc<=? ORDER BY finished_at_utc""",
        (r.iso(start), r.iso(now)),
    )
    attempts, last_success, counters = [], None, dict(api_fetch=0, db_save=0, db_open=0, recovered=0)
    previous_failed = False
    for stamp, state, payload in operation_rows:
        info = json.loads(payload)
        cause = info.get("failure_class")
        if cause in ("api_fetch", "db_open", "db_save"):
            counters[cause] += 1
        observation = info.get("observation_status")
        if observation is None:
            observation = "success" if "received" in info else ("failed" if cause == "api_fetch" else "skipped")
        if observation in ("success", "failed"):
            success = observation == "success"
            attempts.append((r.utc(stamp), success))
            if success:
                last_success = stamp
                counters["recovered"] += previous_failed
            previous_failed = not success

    opening, closing, _ = park_window(conn, park, now.date())
    age = (now - max(opening, latest or opening)).total_seconds() / 60
    status = "営業時間外"
    if opening <= now < closing:
        status = "異常" if age >= 30 else "注意" if age >= 15 else "通常" if latest and latest >= opening else "観測待ち"

    def window(label, earliest):
        shown = [row for row in daily if row["date"] >= str(earliest.date())]
        accepted = [ok for stamp, ok in attempts if stamp >= earliest]
        expected = sum(row["expected"] for row in shown)
        observed = sum(row["observed"] for row in shown)
        return dict(window=label, attempts=len(accepted), successful_attempts=sum(accepted),
                    attempt_rate=sum(accepted) / len(accepted) if accepted else None,
                    slots=expected, observed=observed, occupancy=observed / expected if expected else None,
                    missing=expected - observed,
                    longest_gap_minutes=max((row["longest_gap_minutes"] for row in shown), default=0))

    summaries = [window(label, since) for label, since in (
        ("今日", day), ("7日間", day - pd.Timedelta(days=6)), ("30日間", start),
        ("24時間", now - pd.Timedelta(hours=24)), ("72時間", now - pd.Timedelta(hours=72)),
        ("168時間", now - pd.Timedelta(hours=168)),
    )]
    # Calendar-day denominators above apply to the first three rows. For exact
    # elapsed windows count slots bounded by their actual start time.
    for hours, summary in zip((24, 72, 168), summaries[3:]):
        since = now - pd.Timedelta(hours=hours)
        slots = []
        for date in pd.date_range(since.normalize(), day):
            begin, end, _ = park_window(conn, park, date.date())
            slots.extend(s for s in pd.date_range(begin.ceil("15min"), end, freq="15min", inclusive="left")
                         if since <= s and s + pd.Timedelta(minutes=15) <= now)
        found = sum(len(inventory.get(s, ())) >= required for s in slots)
        run = longest = 0
        previous = None
        for slot in slots:
            if previous is None or slot - previous != pd.Timedelta(minutes=15):
                run = 0
            run = run + 15 if len(inventory.get(slot, ())) < required else 0
            longest = max(longest, run)
            previous = slot
        summary.update(slots=len(slots), observed=found, missing=len(slots) - found,
                       occupancy=found / len(slots) if slots else None, longest_gap_minutes=longest)

    summaries.append(window("14日間", day - pd.Timedelta(days=13)))
    forecasts = conn.execute(
        """SELECT target_date, generated_at_utc, forecast_kind, actual_crowd_index
           FROM daily_crowd_predictions WHERE forecast_kind='21:00' AND model_version=?
           ORDER BY target_date DESC LIMIT 7""", (r.MODEL_VERSION,),
    ).fetchall()
    saved = conn.execute(
        "SELECT max(finished_at_utc) FROM operation_runs WHERE status='success' AND event IN ('schedule','push','workflow_dispatch')"
    ).fetchone()[0]
    count = conn.execute(
        "SELECT count(*) FROM wait_times WHERE park=? AND source='queue-times' AND quality='valid'", (park,),
    ).fetchone()[0]
    # Schedule is a plan, not an assurance of an Actions start.
    next_dispatch = now.floor("h")
    while next_dispatch <= now or next_dispatch.minute not in (
        (7, 22, 37, 52) if 8 <= next_dispatch.hour < 22 else (7,)
    ):
        next_dispatch += pd.Timedelta(minutes=1)
    return dict(park=park, status=status, last_observed_jst=latest.isoformat() if latest else None,
                last_collection_success_utc=last_success, last_saved_success_utc=saved,
                next_dispatch_jst=next_dispatch.isoformat(), verified_observations=count,
                daily=daily, windows=summaries, failure_counts=counters, forecasts=forecasts)


def report(directory, now=None):
    current = r.utc(now)
    directory = Path(directory)
    output = {"as_of_utc": r.iso(current), "parks": {}, "storage": {}}
    for park, name in PARK_FILES.items():
        path = directory / name
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            from history_store import inventory, part_path, digest
            parts = list(inventory(conn))
            for key, table, month, n, size in parts:
                if digest(part_path(path, key).read_bytes()) != key:
                    raise ValueError("Archive integrity error")
            output["parks"][park] = summarize(conn, park, current)
            output["parks"][park]["archive_rows"] = sum(row[3] for row in parts)
            output["storage"][name] = dict(bytes=path.stat().st_size,
                approaching_git_limit=path.stat().st_size >= GIT_WARNING_BYTES,
                integrity=conn.execute("PRAGMA quick_check").fetchone()[0])
    journals = list((directory / "journal").rglob("*.gz"))
    output["storage"]["journals"] = dict(files=len(journals), bytes=sum(p.stat().st_size for p in journals))
    for group in ("history","context-history"):
        files = list((directory/group).rglob('*.gz'))
        output["storage"][group] = dict(files=len(files),bytes=sum(p.stat().st_size for p in files))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = report(args.directory)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    faulty = False
    for park, summary in result["parks"].items():
        status = summary["status"]
        print(park, status, summary["last_observed_jst"])
        if status in ("注意", "異常"):
            print(f"::warning::{park} has no recent verified open observation ({status})")
        faulty |= status == "異常"
    for name, storage in result["storage"].items():
        if storage.get("approaching_git_limit"):
            print(f"::warning::{name} is approaching the file size limit")
        faulty |= storage.get("integrity", "ok") != "ok"
    raise SystemExit(int(faulty))

