from datetime import date
import pandas as pd
import visit_tools as v
import ride_decisions as rides


def test_closed_margin_and_weak_recommendations():
    result = rides.decision(1100,1210,45,{1115:60,1130:10,1190:5},50)
    assert result["30分変化"]==-5 and result["15分後"]==60
    assert "18:50" in result['狙い目'] and "休止" in result['行動の参考']
    assert rides.decision(1100,1200,None,{1115:60})["15分後"] is None


def test_heatmap_daily_balancing():
    f = pd.DataFrame({'day':['a','b','b'],'weekday':[0]*3,'hour':[12]*3,'attraction':['x']*3,
                      'wait_time':[60,10,10]})
    mean,n = v.heat_table(f)
    assert mean.loc[0,12]==35 and n.loc[0,12]==2 and pd.isna(mean.loc[1,12])


def test_no_unpublished_pick_or_weather_fallback():
    f = pd.DataFrame({'日付':['a','b'],'混雑指数':[None,4.2],'大人料金（円）':[7000,None]})
    result = v.picks(f,.5)
    assert result['空いている日']['日付']=='b' and result['最安日']['日付']=='a' and '総合おすすめ' not in result
