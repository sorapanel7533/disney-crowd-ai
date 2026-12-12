from contextlib import closing
import sqlite3
import gzip
import json

import history_store
from collection_context import revisions, roll_attempts, TABLES
from continuous_evaluation import migrate
from stage10_audit import fingerprints


def test_rotation_and_replaced_source_evidence(tmp_path):
    content = b'{"test":1}\n'
    path = tmp_path/'collection-attempts.jsonl'
    path.write_bytes(content)
    roll_attempts(tmp_path,limit=1)
    assert not path.read_bytes()
    assert gzip.decompress(next(tmp_path.rglob('*.gz')).read_bytes()) == content
    with closing(sqlite3.connect(':memory:')) as old, closing(sqlite3.connect(':memory:')) as new:
        for db in old,new:
            for table in TABLES:
                db.execute('CREATE TABLE '+table+' (value TEXT)')
        old.execute("INSERT INTO park_hours VALUES ('past')")
        name = revisions(old,new,tmp_path,'Disneyland','audit',None)
        record = json.loads(gzip.decompress((tmp_path/name).read_bytes()))
        assert record['records']['park_hours']['rows']==[['past']]


def test_capacity_pressure_restores_quarter_hour_subsamples(tmp_path,monkeypatch):
    path = tmp_path/'test.db'
    with closing(sqlite3.connect(path)) as db:
        migrate(db)
        db.execute("""CREATE TABLE wait_times(park TEXT,ride_id INT,observed_at_utc TEXT,
                   fetched_at_utc TEXT,quality TEXT,source TEXT,observation_key TEXT UNIQUE,is_open INT)""")
        for i in [0,5,10,15,20]:
            db.execute("""INSERT INTO wait_times VALUES('land',1,datetime('now','-15 days','start of day',?),
                   datetime('now','-15 days','start of day',?),'valid','queue-times',?,?)""",
                   (f'+{i} minutes',f'+{i} minutes',str(i),int(i>0)))
        db.commit()
        before = fingerprints(db)
    monkeypatch.setattr(history_store,'MIB',900)
    with path.open('ab') as file:
        file.write(bytes(70000-path.stat().st_size))
    assert history_store.partition(path,limit=1)['wait_times']==3
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT sum(is_open) FROM wait_times').fetchone()==(2,)
    output=tmp_path/'full.db'
    history_store.restore(path,output)
    with closing(sqlite3.connect(output)) as db:
        assert fingerprints(db)==before
