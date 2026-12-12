"""Read-through durable snapshots from the public data branch, merge without loss."""
from pathlib import Path
import json
import os
import sqlite3
import tempfile
import time
import requests

BASE = 'https://raw.githubusercontent.com/sorapanel7533/disney-crowd-ai/crowd-data/'


def snapshot(conn, destination):
    destination=Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(destination) as target:
        conn.backup(target)
        result=target.execute('PRAGMA integrity_check').fetchone()[0]
        if result!='ok': raise RuntimeError(result)


def merge_snapshot(conn, path):
    """Insert rows by semantic keys; preserve local observations and manual history."""
    source=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)
    saved=0
    try:
        if source.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
            raise ValueError('Snapshot integrity check failed')
        source.row_factory=sqlite3.Row
        tables={row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        incoming={row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            for table in sorted(tables & incoming):
                cols={row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
                for row in source.execute(f'SELECT * FROM "{table}"'):
                    record={key:row[key] for key in row.keys() if key in cols}
                    if table == 'history_parts':
                        conn.execute('INSERT OR IGNORE INTO history_parts VALUES (?,?,?,?,?)',tuple(row))
                        continue
                    if table.startswith('alcohol_'):
                        from alcohol import TABLES
                        if table not in TABLES: raise ValueError('Unknown alcohol table')
                        # Mutable official catalog facts are versioned by checked time.
                        # Administrator overlays use a separate table and survive crawls.
                        names=','.join(f'"{c}"' for c in record)
                        marks=','.join('?' for _ in record)
                        saved+=conn.execute(f'INSERT INTO "{table}" ({names}) VALUES ({marks}) ON CONFLICT(record_key) DO UPDATE SET updated_at_utc=excluded.updated_at_utc,payload_json=excluded.payload_json WHERE excluded.updated_at_utc>"{table}".updated_at_utc',tuple(record.values())).rowcount
                        continue
                    if table=='dpa_sellouts':
                        prior=conn.execute('SELECT rowid,observed_at,sellout_hour FROM dpa_sellouts WHERE target_date=? AND attraction=? AND source=?',
                            (record['target_date'],record['attraction'],record['source'])).fetchone()
                        if prior:
                            import reliability as r
                            if r.utc(record['observed_at'])>r.utc(prior[1]):
                                conn.execute('INSERT INTO dpa_revisions VALUES (?,?)',(r.iso(),json.dumps(dict(source=record['source'],target_date=record['target_date'],attraction=record['attraction'],observed_at=prior[1],sellout_hour=prior[2]),ensure_ascii=False)))
                                conn.execute('UPDATE dpa_sellouts SET observed_at=?,sellout_hour=? WHERE rowid=?',(record['observed_at'],record['sellout_hour'],prior[0]))
                            continue
                    key=next((k for k in ('observation_key','prediction_key','forecast_key','run_key','event_id','issue_key','candidate_key') if record.get(k)),None)
                    if key:
                        existing=conn.execute(f'SELECT rowid FROM "{table}" WHERE "{key}"=?',(record[key],)).fetchone()
                        if existing:
                            # Only evaluation fields may be filled; immutable forecast stays untouched.
                            updates={k:record[k] for k in ('actual_wait','actual_crowd_index','error','evaluated_at_utc','evaluation_status') if record.get(k) is not None}
                            if updates and (record.get('evaluation_status')=='evaluated' or record.get('actual_crowd_index') is not None):
                                assignments=','.join(f'"{k}"=?' for k in updates)
                                conn.execute(f'UPDATE "{table}" SET {assignments} WHERE rowid=?',(*updates.values(),existing[0]))
                            if table=='model_predictions' and record.get('status') in ('evaluated','insufficient_actual'):
                                conn.execute('UPDATE model_predictions SET actual=?,error=?,evaluated_at_utc=?,status=? WHERE rowid=? AND status=?',
                                    (record.get('actual'),record.get('error'),record.get('evaluated_at_utc'),record['status'],existing[0],'pending'))
                            if table=='admin_events' and record.get('status')=='acknowledged':
                                conn.execute("UPDATE admin_events SET status='acknowledged',acknowledged_at_utc=? WHERE rowid=?",(record.get('acknowledged_at_utc'),existing[0]))
                            continue
                    else:
                        where=' AND '.join(f'"{k}" IS ?' for k in record)
                        if conn.execute(f'SELECT 1 FROM "{table}" WHERE {where} LIMIT 1',tuple(record.values())).fetchone():
                            continue
                    names=','.join(f'"{c}"' for c in record)
                    values=','.join('?' for _ in record)
                    saved+=conn.execute(f'INSERT OR IGNORE INTO "{table}" ({names}) VALUES ({values})',tuple(record.values())).rowcount
    finally:
        source.close()
    return saved


def snapshot_status(db_name, directory, ttl=900):
    path = Path(directory) / Path(db_name).name
    marker = path.with_name(path.stem + "-sync.json")
    try:
        state = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or not path.exists():
            return {}
        stat = path.stat()
        identity = state.get("identity")
        if identity is not None and identity != [stat.st_dev, stat.st_ino]:
            return {}
        if state.get("status") == "success":
            state.setdefault("last_success", state["checked"])
        state["retry_at"] = float(state["checked"]) + (ttl if state["status"] == "success" else min(ttl, 60))
        return state
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def sync_public_snapshot(conn, db_name, directory, ttl=900):
    if os.environ.get('DISNEY_DISABLE_REMOTE_SYNC') == '1':
        return '同期無効（テスト/収集環境）'
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / Path(db_name).name
    marker = path.with_name(path.stem + "-sync.json")
    state = snapshot_status(db_name, directory, ttl)
    if time.time() < state.get("retry_at", 0):
        return state["message"]

    etag = state.get("etag")
    last_success = state.get("last_success")
    headers = {"If-None-Match": etag} if etag else {}
    limit = 100 * 1024 * 1024
    try:
        with requests.get(BASE + path.name, headers=headers, timeout=(3, 12), stream=True) as response:
            if response.status_code == 304 and etag and last_success:
                message = "永続スナップショットは更新されていません。"
            else:
                response.raise_for_status()
                if response.status_code != 200:
                    raise ValueError(f"Unexpected snapshot response: {response.status_code}")
                with tempfile.TemporaryDirectory(dir=directory) as tmp:
                    incoming = Path(tmp) / "incoming.db"
                    size = 0
                    with incoming.open("wb") as file:
                        for chunk in response.iter_content(chunk_size=256 * 1024):
                            size += len(chunk)
                            if size > limit:
                                raise ValueError("Snapshot exceeds 100 MiB")
                            file.write(chunk)
                    count = merge_snapshot(conn, incoming)
                etag = response.headers.get("ETag")
                message = f"永続スナップショット同期成功: {count}行を追加"
        status = "success"
        last_success = time.time()
    except (requests.RequestException, ValueError, sqlite3.Error, OSError) as exc:
        message = f"永続保存先の同期失敗。ローカル履歴を保持: {exc}"
        status = "failed"

    stat = path.stat()
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as status_file:
        json.dump({
            "checked": time.time(), "status": status, "message": message, "etag": etag,
            "last_success": last_success, "identity": [stat.st_dev, stat.st_ino],
        }, status_file, ensure_ascii=False)
        temp_name = status_file.name
    os.replace(temp_name, marker)
    return message
