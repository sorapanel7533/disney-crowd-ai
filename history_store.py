"""Verified immutable cold rows. The live SQLite file owns its part inventory."""
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

MIB = 1024**2
TABLES = {
    "model_predictions": ("target_at_utc", "status IN ('evaluated','insufficient_actual')"),
    "predictions": ("target_at_utc", "evaluation_status IN ('evaluated','insufficient_actual')"),
    "wait_times": ("observed_at_utc", "source='queue-times' AND observation_key IS NOT NULL"),
    "operation_runs": ("finished_at_utc", "1"),
    "collection_runs": ("fetched_at_utc", "1"),
}
SCHEMA = """CREATE TABLE IF NOT EXISTS history_parts(
    sha256 TEXT PRIMARY KEY, table_name TEXT, month TEXT, n INTEGER, size INTEGER)"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode(blob, key, n):
    if digest(blob) != key:
        raise ValueError("History checksum mismatch")
    rows = json.loads(gzip.decompress(blob))
    if len(rows) != n:
        raise ValueError("History count mismatch")
    return rows


def inventory(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='history_parts'").fetchone():
        yield from db.execute("SELECT * FROM history_parts ORDER BY rowid")


def part_path(path, key):
    if len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
        raise ValueError("Invalid history part name")
    return path.parent / "history" / path.stem / (key + ".json.gz")


def restore(path, output):
    """Standalone reconstruction to a new file only. Keep original DB and parts intact."""
    path, output = Path(path), Path(output)
    with output.open('xb'):
        pass
    with closing(sqlite3.connect(output)) as dst, closing(sqlite3.connect(
            path.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        src.backup(dst)
        dst.execute("PRAGMA cache_size=-131072")
        with dst:
            for key, table, month, n, size in inventory(src):
                if table not in TABLES:
                    raise ValueError("Unknown archive table")
                rows = decode(part_path(path, key).read_bytes(), key, n)
                placeholders = ','.join('?' for _ in rows[0])
                dst.executemany(f'INSERT INTO "{table}" VALUES ({placeholders})', rows)
            if list(inventory(src)):
                dst.execute("DROP TABLE history_parts")
        if dst.execute("PRAGMA integrity_check").fetchall() != [('ok',)]:
            raise ValueError("Restored history failed integrity check")


def _move(db, path, table, condition, args):
    stamp = TABLES[table][0]
    cursor = db.execute(f'SELECT rowid, * FROM "{table}" WHERE {condition} ORDER BY substr({stamp},1,7),rowid', args)
    pos = [c[0] for c in cursor.description].index(stamp)
    from itertools import groupby, islice
    moved = 0
    for month, group in groupby(cursor, lambda row: row[pos][:7]):
        while batch := list(islice(group, 8000)):
            rows = [list(row[1:]) for row in batch]
            data = gzip.compress(json.dumps(rows, ensure_ascii=False, allow_nan=False,
                                            separators=(',', ':')).encode(), compresslevel=5, mtime=0)
            key = digest(data)
            dest = part_path(path, key)
            if len(data) >= 32*MIB:
                raise ValueError("History part exceeds limit")
            dest.parent.mkdir(exist_ok=True, parents=True)
            if not dest.exists():
                with dest.open("xb") as file:
                    file.write(data)
            if decode(dest.read_bytes(), key, len(batch)) != rows:
                raise ValueError("Archive did not round-trip")
            db.execute("INSERT INTO history_parts VALUES (?,?,?,?,?)", (key, table, month, len(batch), len(data)))
            db.executemany(f'DELETE FROM "{table}" WHERE rowid=?', ((row[0],) for row in batch))
            moved += len(batch)
    return moved


def partition(path, *, limit=56*MIB, terminal_rows=12000):
    """Only compact a disposable copy, then replace the live file after verification."""
    path = Path(path)
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path)) as src, tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tables = {t for t, in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'model_predictions' not in tables:
            return {}
        due = src.execute("SELECT count(*) FROM model_predictions WHERE status IN ('evaluated','insufficient_actual')").fetchone()[0]
        if due < terminal_rows and path.stat().st_size < limit:
            return {}
        if src.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise RuntimeError("Busy database")
        tmp = Path(folder) / path.name
        moved = {}
        with closing(sqlite3.connect(tmp)) as db:
            src.backup(db)
            db.execute("PRAGMA journal_mode=MEMORY")
            db.execute("PRAGMA cache_size=-131072")
            db.execute(SCHEMA)
            with db:
                for table, (stamp, where) in TABLES.items():
                    if table not in tables:
                        continue
                    if table != "model_predictions":
                        if path.stat().st_size - due * 390 < limit:
                            continue
                        if stamp not in {c[1] for c in db.execute(f'PRAGMA table_info("{table}")')}:
                            continue
                        old = f"datetime({stamp}) < datetime('now','-35 days')"
                        if table=='wait_times' and path.stat().st_size >= 68*MIB:
                            # Keep an operating-state observation per ride/quarter-hour
                            # for monitoring, preferring a valid open reading. Never
                            # thin the last eight days (pending evaluations).
                            old = f"""({old} OR rowid IN (
                                SELECT rid FROM (
                                  SELECT rowid rid, row_number() OVER (
                                    PARTITION BY park,ride_id,unixepoch(observed_at_utc)/900
                                    ORDER BY is_open DESC,observed_at_utc,rowid) rn
                                  FROM wait_times WHERE source='queue-times' AND quality='valid'
                                  AND ride_id IS NOT NULL AND datetime(observed_at_utc)<datetime('now','-8 days')
                                  AND unixepoch(fetched_at_utc)-unixepoch(observed_at_utc) BETWEEN -300 AND 1200
                                ) WHERE rn>1))"""
                        where += f" AND {old}"
                    before = db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
                    moved[table] = _move(db, path, table, where + f' AND {stamp} IS NOT NULL', ())
                    if before != moved[table] + db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]:
                        raise ValueError("History row loss")
            if not any(moved.values()) and path.stat().st_size < 80*MIB:
                return {}
            db.execute("VACUUM")
            if db.execute("PRAGMA integrity_check").fetchall() != [('ok',)]:
                raise ValueError("Compact DB failed validation")
        if tmp.stat().st_size >= 80*MIB:
            print("::warning::Check DB size and partition policy", path.name)
        if tmp.stat().st_size >= 95*MIB:
            raise RuntimeError("Unsafe live DB size")
        src.close()
        os.replace(tmp, path)
    return moved


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("database", type=Path)
    p.add_argument("new_file", type=Path)
    args = p.parse_args()
    restore(args.database, args.new_file)
