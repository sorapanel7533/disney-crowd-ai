import sqlite3
from contextlib import closing
import pytest
from history_store import partition, restore, inventory, part_path
from continuous_evaluation import migrate
from stage10_audit import fingerprints


def test_monthly_history_roundtrip_pending_and_tamper(tmp_path):
    path = tmp_path / "park.db"
    with closing(sqlite3.connect(path)) as db:
        migrate(db)
        with db:
            for i, status in enumerate(['pending','evaluated','insufficient_actual']):
                db.execute("INSERT INTO model_predictions(prediction_key,target_at_utc,status) VALUES (?,?,?)",
                           (str(i),f"2026-0{i+1}-02T03:00:00Z",status))
        before = fingerprints(db)
    assert partition(path,terminal_rows=1) == {'model_predictions':2}
    assert partition(path,terminal_rows=1) == {}
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT status FROM model_predictions").fetchall() == [('pending',)]
        parts = list(inventory(db))
        assert len(parts) == 2
    output = tmp_path/"full.db"
    restore(path,output)
    with closing(sqlite3.connect(output)) as db:
        assert fingerprints(db) == before
    with pytest.raises(FileExistsError):
        restore(path,output)
    part_path(path,parts[0][0]).write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        restore(path,tmp_path/"bad.db")
