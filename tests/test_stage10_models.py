import pandas as pd
from walk_forward import paired,short_samples
import reliability as r


def test_common_denominator_and_bias():
    f = pd.DataFrame(dict(day=['x','y'],actual=[5,30],a=[10,30],b=[None,20]))
    scores = paired(f,['a','b'])
    assert scores['a']['n']==1 and scores['a']['coverage']==.5
    assert scores['a']['MAE']==0 and scores['b']['Bias']==-10


def test_late_report_not_available_at_issue():
    stamp = pd.Timestamp('2026-12-01T03:00Z')
    g = pd.DataFrame([dict(attraction='ride',slot=(stamp+pd.Timedelta(minutes=m)).tz_convert(r.JST),
                           stamp=stamp+pd.Timedelta(minutes=m),rain=0,wait_time=wait,
                           fetched=stamp+pd.Timedelta(minutes=known)) for m,wait,known in
                      [(0,10,1),(10,90,16),(30,25,31)]])
    sample = short_samples(g,15)
    assert sample.iloc[-1].lag0==10 and sample.iloc[-1].actual==25
