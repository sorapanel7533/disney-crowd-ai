import pandas as pd
import pytest
import routing
import dpa_review
import measured as m
from datetime import date


def test_constraints():
    f = pd.DataFrame([{'Attraction':ride,'Hour':h,'Minute':minute,'Predicted Wait':30}
                      for ride in "abcdefgh" for h in [9,10,11] for minute in [0,15,30,45]])
    route,meta = routing.optimize(f,list("abcdefgh"),540,695,mandatory=['a'],blocks=[(565,590,'休憩')],
                                  dpa={'a':(590,620)},closed=['c'])
    assert 'a' in set(route.Attraction) and 'c' not in set(route.Attraction)
    assert route[route.Attraction=='a']['入列'].iloc[0]<'10:20'
    for _,row in route.iterrows():
        assert row['終了時刻']<='09:25' or row['開始時刻']>='09:50'
        assert row['終了時刻']<='11:35'
    with pytest.raises(ValueError):
        routing.optimize(f,['a'],540,710,blocks=[(580,610,'食事'),(590,600,'休憩')])


def test_missing_dpa_is_not_available():
    table = dpa_review.summarize(pd.DataFrame(),'Disneyland',date(2026,12,11))
    assert table['観測不明'].iloc[0]==30 and not table['閉園まで販売確認'].any()


def test_timer_issue_is_server_generated_and_persists(monkeypatch):
    db=m.connect()
    when='2026-12-11 10:00'
    row=m.make('Disneyland',7987,when,receipt='x'*64,now=when,
               display=dict(displayed_wait=30,display_source='manual-sign',display_observed_at=when))
    row['estimate_at_start']={'estimate':42}
    monkeypatch.setattr(m,'estimate',lambda *a,**kw:dict(estimate=25,version='fixture'))
    draft=m.save(db,row,now=when)
    done=m.finish(db,draft['id'],'x'*64,'2026-12-11 10:30',now='2026-12-11 10:31')
    assert draft['estimate_at_start']==done['estimate_at_start']
    assert done['estimate_at_start']['estimate']==25
