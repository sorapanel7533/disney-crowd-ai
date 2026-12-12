import collection_session as session
import reliability as r
import pandas as pd


def test_bounded_sampling_with_hour_change(tmp_path,monkeypatch):
    now = [r.utc("2026-12-12 10:53")]
    calls = []
    def sample(folder, **kwargs):
        calls.append((now[0],kwargs["hourly"]))
        return [{"status":"success"}]
    def sleep(seconds):
        now[0] += pd.Timedelta(seconds=seconds)
    monkeypatch.setattr(session.collector, "collect", sample)
    session.run(tmp_path, minutes=17, scheduled=True, clock=lambda:now[0], sleeper=sleep)
    assert [x[1] for x in calls] == [False,False,True,False]
    assert all((b[0]-a[0]).total_seconds()>=300 for a,b in zip(calls,calls[1:]))
