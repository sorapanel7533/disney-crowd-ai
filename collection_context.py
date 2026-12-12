"""Immutable evidence for replaced context and forecasts. Not a source of past features."""
from pathlib import Path
import gzip
import hashlib
import json

TABLES = ('park_hours','event_signals','ticket_price_snapshots','show_schedules')


def save(directory,category,content):
    data = gzip.compress(content,compresslevel=5,mtime=0)
    digest = hashlib.sha256(data).hexdigest()
    file = Path(directory)/'context-history'/category/(digest+'.gz')
    file.parent.mkdir(parents=True,exist_ok=True)
    if not file.exists():
        with file.open('xb') as target:
            target.write(data)
    if gzip.decompress(file.read_bytes())!=content:
        raise ValueError('Context archive verification failed')
    return str(file.relative_to(directory))


def revisions(before,after,directory,park,run,forecast):
    """Capture removed versions, not a second copy of the entire current catalog."""
    out = {}
    for table in TABLES:
        old = {tuple(row) for row in before.execute(f'SELECT * FROM {table}')}
        cursor = after.execute(f'SELECT * FROM {table}')
        removed = old.difference(tuple(row) for row in cursor)
        if removed:
            out[table] = {'columns':[c[0] for c in cursor.description],'rows':sorted(removed,key=repr)}
    if forecast is not None and not forecast.empty and forecast.attrs.get('fetched_at_utc'):
        out['weather'] = dict(fetched_at_utc=forecast.attrs['fetched_at_utc'],
          source=forecast.attrs.get('source_url'),daily=json.loads(forecast.to_json(orient="records",date_format="iso")))
    if out:
        payload = dict(park=park,run_id=run,records=out)
        return save(directory,park,json.dumps(payload,ensure_ascii=False,allow_nan=False).encode())


def roll_attempts(directory,limit=8*1024**2):
    path=Path(directory)/"collection-attempts.jsonl"
    if path.exists() and path.stat().st_size>=limit:
        data=path.read_bytes()
        if not data.endswith(b'\n'):
            raise ValueError("Incomplete attempt log")
        save(directory,'attempts',data)
        if path.read_bytes()!=data:
            raise ValueError("Concurrent log update")
        path.write_bytes(b'')
