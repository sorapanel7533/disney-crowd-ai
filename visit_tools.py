"""Park planning views. Dates and comparisons are always local to Tokyo."""
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path

import jpholiday
import numpy as np
import pandas as pd
import streamlit as st
import reliability as r
import utils
from calendar_store import load_ticket_catalog

PARK = {'Disneyland':'ランド','DisneySea':'シー'}
WEEK = '月火水木金土日'


def visit_days(conn,park,start,n,weather,prices=None):
    prices = prices or {}
    saved = {x['target_date']:x['price'] for x in load_ticket_catalog(conn,park)}
    hours = utils.load_park_hours(conn)
    events = utils.load_event_signals(conn)
    waits = dict(conn.execute("""SELECT generated_at_utc,avg(predicted_wait) FROM predictions
        WHERE target_at_utc>=? AND model_version=? AND attraction IN (%s)
        GROUP BY generated_at_utc""" % ','.join('?' for _ in utils.PARK_SETTINGS[park]['rides']),
        (r.iso(start),r.MODEL_VERSION,*utils.PARK_SETTINGS[park]['rides'])))
    rows = []
    for record in r.locked_week(conn,start,n):
        date = record['target_date']
        day = pd.Timestamp(date).date()
        index = r.finite(record['predicted_crowd_index'])
        level = '未発行' if index is None else ('🟢 ゆったり' if index<4 else '🟡 普通' if index<7 else '🔴 混雑')
        a,b,source = utils.get_today_park_hours(hours,park,day)
        high,rain,_ = utils.get_forecast_weather_for_date(weather,day,np.nan,np.nan)
        forecast = f'最高{high:.0f}℃・{rain:g}mm' if np.isfinite(high) and np.isfinite(rain) else '予報なし'
        _,names = utils.get_event_bonus(events,day,park)
        rows.append({'日付':date,'曜':WEEK[day.weekday()],'パーク':PARK[park],'混雑指数':index,
              '目安':level,'大人料金（円）':prices.get(day,saved.get(date)),
              '営業時間':f'{clock(a*60)}–{clock(b*60)}' + (' 推定' if '推定' in source else ''),
              '天気予報':forecast,'イベント・休暇（参考）':'、'.join(names) or '未確認',
              '主要平均（分）':waits.get(record['generated_at_utc'])})
    return pd.DataFrame(rows)


def clock(minutes):
    m = int(round(minutes))
    return f'{m//60:02d}:{m%60:02d}'


def picks(table,weight):
    result = {}
    for c,label in [('混雑指数','空いている日'),('大人料金（円）','最安日')]:
        values = table.dropna(subset=[c])
        if len(values):
            result[label] = values.sort_values([c,'日付']).iloc[0]
    valid = table.dropna(subset=['混雑指数','大人料金（円）']).copy()
    if len(valid):
        score = weight*valid['混雑指数'].rank(pct=True)+(1-weight)*valid['大人料金（円）'].rank(pct=True)
        result['総合おすすめ'] = valid.loc[score.idxmin()]
    return result


def calendar(conn,park,weather,prices):
    import runtime_data
    today = r.jst_date()
    st.subheader("30日間の混雑予測カレンダー")
    window = st.date_input("来園候補の期間",(today,today+timedelta(days=29)),
                           min_value=today,max_value=today+timedelta(days=29),key='visit_range')
    if len(window)!=2:
        return
    day,end = window
    length = (end-day).days+1
    both = st.toggle('ランド・シーを比較',key='visit_both')
    table = visit_days(conn,park,day,length,weather,prices)
    if both:
        other = next(p for p in PARK if p!=park)
        name = utils.PARK_SETTINGS[other]['db']
        other_db,_ = runtime_data.open_database(name)
        with closing(other_db):
            _,pending,_ = runtime_data.refresh_status(name)
            if pending:
                st.info("もう一方のパークを同期中です。")
                st.button("比較を更新")
            table = pd.concat([table,visit_days(other_db,other,day,length,weather)],ignore_index=True)
            table = table.sort_values('日付',kind='stable')
    preference = st.radio('優先したい条件',['バランス','空き具合','料金'],horizontal=True)
    chosen = picks(table,{'バランス':.5,'空き具合':.8,'料金':.2}[preference])
    st.write("期間内で値がある日のみ比較します。料金は大人1日券です。")
    for name,row in chosen.items():
        st.write(f"**{name}**　{row['日付'][5:]}（{row['曜']}）{row['パーク']}")
    def select_day():
        event = st.session_state.get("visit_grid",{})
        rows = event.get("selection",{}).get("rows",[])
        if rows and rows[0]<len(table):
            choice = table.iloc[rows[0]]
            target = next(k for k,name in PARK.items() if name==choice['パーク'])
            day_key = f"date_forecast_{target}_date"
            st.session_state[day_key] = pd.Timestamp(choice['日付']).date()
            st.session_state["_"+day_key] = st.session_state[day_key]
            if target != park:
                st.session_state["park_radio"] = target
                st.session_state["park"] = target
    st.dataframe(table.round(1),hide_index=True,width='stretch',height=min(425,40+36*len(table)),
                 key="visit_grid",on_select=select_day,selection_mode="single-row")
    st.write("行を選ぶと下にその日の詳細が表示されます。未発行の日の試算は固定予測に反映されません。")


@st.cache_data(max_entries=6,ttl=600,show_spinner=False)
def valid_history(path,revision,park):
    import sqlite3
    import data_quality
    with closing(sqlite3.connect(path)) as db:
        df = data_quality.classify(r.load_history(db))
    if df.empty:
        return df
    v = df[df.eligible & df.park.eq(park)].copy()
    v['weekday'] = v.slot.dt.day_of_week
    v['area'] = v.area.fillna("不明")
    return v


def heat_table(v):
    means = v.groupby(['day','weekday','hour','attraction']).wait_time.mean()
    daily = means.groupby(level=[0,1,2]).mean()
    stats = daily.groupby(level=[1,2]).agg(['mean','size'])
    return stats['mean'].unstack().reindex(range(7)),stats['size'].unstack().reindex(range(7))


def heatmap(path,revision,park):
    if not st.toggle('曜日・時間帯のヒートマップ'):
        return
    v = valid_history(path,revision,park)
    if v.empty:
        st.info("有効な履歴がありません。")
        return
    span = st.selectbox('集計期間',['30日','90日','半年','1年','全期間'])
    days = {'30日':30,'90日':90,'半年':183,'1年':365}.get(span)
    if days:
        v = v[v.day.ge(str(r.jst_date()-timedelta(days=days-1)))]
    mode = st.radio('集計範囲',['パーク全体','主要施設','施設別','エリア別'],horizontal=True)
    if mode=='施設別':
        ride = st.selectbox('集計する施設',sorted(v.attraction.unique()),format_func=r.japanese_name)
        v = v[v.attraction==ride]
    if mode=='エリア別':
        area = st.selectbox('集計するエリア',sorted(v.area.unique()))
        v = v[v.area==area]
    if mode=='主要施設':
        v = v[v.attraction.isin(utils.PARK_SETTINGS[park]['rides'])]
    kind = st.radio('曜日区分',['すべて','平日','土日祝'],horizontal=True)
    if kind!='すべて':
        holidays = {d for d in v.day.unique() if pd.Timestamp(d).weekday()>=5 or jpholiday.is_holiday(pd.Timestamp(d).date())}
        v = v[v.day.isin(holidays).eq(kind=='土日祝')]
    rain = st.radio('日別降水量',['指定なし','雨あり','雨なし'],horizontal=True)
    if rain!='指定なし':
        daily = json.loads(Path(__file__).with_name('data').joinpath('weather-history.json').read_text(encoding='utf8'))['daily']
        wet = dict(zip(daily['time'],daily['precipitation_sum']))
        values = v.day.map(wet)
        v = v[values.gt(0) if rain=='雨あり' else values.eq(0)]
        st.markdown("日別再解析は [Open-Meteo](https://open-meteo.com/) 提供。未取得日は集計対象外です。")
    if v.empty:
        st.info('この条件の観測はありません。')
        return
    means,counts = heat_table(v)
    st.write(f"観測期間 {v.day.min()} 〜 {v.day.max()}　平均待ち時間（分）・日数。3日未満は参考です。")
    st.markdown("""<style>.heat-day{display:grid;grid-template-columns:2.3em repeat(7,1fr);gap:3px;
    align-items:center;text-align:center;min-width:365px}.heat-day b,.heat-day span{padding:6px 0;
    border-radius:6px;font-size:15px}.heat-day span{line-height:1.35;color:#142438}</style>""",unsafe_allow_html=True)
    cells = ['<div style="overflow-x:auto"><div class="heat-day"><b>時</b>']+[f'<b>{d}</b>' for d in WEEK]
    for hour in means:
        cells.append(f'<b>{int(hour)}</b>')
        for value,k in zip(means[hour],counts[hour]):
            if pd.isna(value):
                cells.append('<b>—</b>')
            else:
                color = '#ececec' if k<3 else '#b4ecdc' if value<20 else '#ffe4a6' if value<45 else '#ffb6ad'
                cells.append(f'<span style="background:{color}">{value:.0f}<br>{int(k)}日</span>')
    st.markdown(''.join(cells)+'</div></div>',unsafe_allow_html=True)


def study(park):
    data = json.loads((Path(__file__).with_name('data')/'stage10-study.json').read_text(encoding='utf8'))
    result = data[park]
    st.write("保存履歴の検証・"+data['asof']+" 時点。新しい週次結果はActionsの評価ファイルで確認できます。")
    st.link_button("週次の検証結果", "https://github.com/sorapanel7533/disney-crowd-ai/actions/workflows/forecast-study.yml")
    for name,group in [('公開発行分と同時点の比較',result['matched_production']),('比較モデル・1時間平均',result['shadow']),
                       ('短期・最終評価',result['research']['overall']),('80%区間の被覆率と幅',result['research']['intervals80'])]:
        st.write(name)
        report = pd.DataFrame.from_dict(group,orient='index').drop(columns=['day_MAE_95'],errors='ignore')
        st.dataframe(report.round(3),width='stretch')
    dimension = st.selectbox("短期の誤差分析",['attraction','lead','hour','weekday','weather','cohort','load'],
            format_func=lambda k:dict(attraction='施設',lead='何分先',hour='時間帯',weekday='曜日（月曜0）',
                                      weather='取得時の降水記録',cohort='主要施設区分',load='待ち時間帯')[k])
    rows = [{'条件':str(k),'方式':method,**m} for k,g in result['research']['groups'][dimension].items() for method,m in g.items()]
    st.dataframe(pd.DataFrame(rows).round(2),hide_index=True,width='stretch')
    st.write("no_lags と no_calendar はRidgeから履歴の変化と曜日をそれぞれ除いた比較です。短期の評価日数が不足しているため未採用です。")
