"""Run on an isolated copy of a crowd-data checkout, never on the active DB."""
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys

import pandas as pd
import collection_monitor as monitor
import data_quality as quality
import history_store as store
import reliability as r


def fingerprints(db):
    out = {}
    for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        if name == "history_parts":
            continue
        hashes = sorted(hashlib.sha256(repr(row).encode()).digest() for row in db.execute(f'SELECT * FROM "{name}"'))
        out[name] = (len(hashes), hashlib.sha256(b''.join(hashes)).hexdigest())
    return out


def audit(root, park, name, end):
    source = root / name
    work = root / "simulation"
    work.mkdir(exist_ok=True)
    path = work / name
    shutil.copyfile(source, path)
    restored = work / ("full-" + name)
    with closing(sqlite3.connect(path)) as db:
        checks = fingerprints(db)
        sizes = db.execute("""SELECT m.tbl_name, m.type, sum(s.pgsize) FROM dbstat s JOIN sqlite_master m
                              ON s.name=m.name GROUP BY 1,2""").fetchall()
        daily = {}
        for table, column in {**{k:v[0] for k,v in store.TABLES.items()}, 'source_checks':'checked_at_utc',
                              'model_issues':'generated_at_utc','daily_crowd_predictions':'generated_at_utc'}.items():
            daily[table] = dict(db.execute(f"SELECT date({column},'+9 hours'),count(*) FROM {table} WHERE {column} IS NOT NULL GROUP BY 1"))
        info = monitor.summarize(db, park, end-pd.Timedelta(seconds=1))
        valid = quality.classify(r.load_history(db), end)
        runs = pd.read_sql_query("SELECT * FROM operation_runs",db)
        slots = []
        for day in info['daily']:
            a,b,_ = monitor.park_window(db,park,day['date'])
            slots.extend(pd.date_range(a.ceil('15min'),b,freq='15min',inclusive='left'))
        for window in info['windows']:
            if window['window'] not in ('7日間','14日間','30日間'):
                continue
            start = end - pd.Timedelta(days=int(window['window'][:-2]))
            points = [t for t in slots if t>=start]
            seen = valid[valid.slot.isin(points)]
            opened = seen[seen.eligible]
            by_name = seen[seen.quality.eq('valid')].groupby("attraction").slot.nunique()
            window['missing_by_name'] = {k:round(1-v/len(points),4) for k,v in by_name.items()}
            window['eligible'] = len(opened)
            window['valid_open_slots'] = opened.slot.nunique()
            window['duplicates'] = int(seen.exclusion.eq("duplicate_observation").sum())
            stamps = pd.to_datetime(runs.finished_at_utc,utc=True,format='mixed')
            persisted = runs[(stamps>=start)&(stamps<end)]
            window['saved_nonempty'] = sum(json.loads(x).get('inserted',0)>0 for x in persisted.details_json)
            for workflow in ['collect','monitor-collection']:
                f = root/(workflow+'.json')
                if f.exists():
                    jobs = [j for j in json.loads(f.read_text()) if start<=r.utc(j['created_at'])<end and j['event']=='schedule']
                    window[workflow] = dict(Counter(j['conclusion'] for j in jobs))
                    if jobs:
                        window[workflow]['median_queue_sec'] = pd.Series([(r.utc(j['run_started_at'])-r.utc(j['created_at'])).total_seconds() for j in jobs]).median()
    moved = store.partition(path)
    store.restore(path, restored)
    with closing(sqlite3.connect(restored)) as full:
        if fingerprints(full) != checks:
            raise ValueError("Full-table equality failed")
    return dict(fingerprints=checks, sizes=sizes, daily=daily, info=info, moved=moved,
                before=source.stat().st_size, after=path.stat().st_size,
                gzip=len(gzip.compress(source.read_bytes(),compresslevel=3)),
                parts=sum(p.stat().st_size for p in (work/'history'/path.stem).glob('*.gz')))


if __name__ == "__main__":
    root = Path(sys.argv[1])
    end = pd.Timestamp(sys.argv[2], tz=r.JST)
    for park,name in monitor.PARK_FILES.items():
        result = audit(root, park, name, end)
        (root/(park+"-audit.json")).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        print(park,{k:result[k] for k in ('before','after','gzip','parts','moved')})
        for w in result['info']['windows']:
            if 'eligible' in w:
                print({k:v for k,v in w.items() if k!='missing_by_name'})
