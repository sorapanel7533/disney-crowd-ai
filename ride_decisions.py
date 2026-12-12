"""Short horizon advice only from current observed waits and the existing model."""
from datetime import timedelta
import pandas as pd
import numpy as np
import streamlit as st
import reliability as r
import utils

FAV = st.components.v2.component('park_stars',html='<div class="stars"></div>',css="""
button,summary{cursor:pointer;min-height:44px;font:inherit;line-height:1.5;display:flex;align-items:center;}
button{background:transparent;color:inherit;border:1px solid currentColor;border-radius:12px;
       padding:8px 12px;margin:4px 0;text-align:left;width:100%;}
button[aria-pressed=true]{background:rgba(228,160,18,.19)}
""",js="""
export default function({data,parentElement,setStateValue}) {
 const box=parentElement.querySelector(".stars");
 const store="dca.stars.v1."+data.park;
 let fav=[];
 try {
   const saved=JSON.parse(localStorage.getItem(store)||"[]");
   if(Array.isArray(saved))fav=saved.filter(k=>Object.hasOwn(data.names,k));
 } catch {box.textContent="このブラウザではお気に入りを保存できません。";return;}
 const details=document.createElement("details");
 details.open=box.querySelector("details")?.open || false;
 const label=document.createElement("summary");
 details.append(label);box.replaceChildren(details);
 function redraw(){
   label.textContent="★ お気に入り "+fav.length+"件"+(data.edit?"　登録・解除":"　全アトラクションで編集");
   details.querySelectorAll("button").forEach(b=>{
     const selected=fav.includes(b.dataset.ride);
     b.textContent=(selected?"★　":"☆　")+data.names[b.dataset.ride];
     b.setAttribute("aria-pressed",String(selected));
   });
 }
 if(data.edit) for(const [ride,name] of Object.entries(data.names)){
   const btn=document.createElement("button");btn.type="button";btn.dataset.ride=ride;
   btn.onclick=()=>{
     const next=fav.includes(ride)?fav.filter(x=>x!==ride):[...fav,ride];
     try{localStorage.setItem(store,JSON.stringify(next));}
     catch{label.textContent="保存できませんでした。ブラウザの設定を確認してください。";return;}
     fav=next;redraw();setStateValue("selected",fav);
   };
   details.append(btn);
 }
 redraw();
 if(box.dataset.loaded!==store){
   box.dataset.loaded=store;
   if(fav.length)setStateValue("selected",fav);
 }
}
""")


def favorites(park, names, edit):
    labels = {name:r.japanese_name(name) for name in sorted(set(names)) if name}
    result = FAV(key='stars_'+park+str(edit),data={'names':labels,'park':park,'edit':edit},
                 default={'selected':[]},on_selected_change=lambda:None)
    return [x for x in (result.selected or []) if x in labels]


def decision(now, close, wait, forecast, previous=None):
    out = {'30分変化':None,**{f'{n}分後':None for n in [15,30,60,120]},'狙い目':'—','行動の参考':'データ不足'}
    if wait is None or now>=close:
        return out
    if previous is not None:
        out['30分変化'] = round(wait-previous,1)
    if not forecast:
        return out
    # Require time for the predicted queue, boarding and a margin before closing.
    future = {m:v for m,v in forecast.items() if now<m and m+v+30<=close}
    for lead in [15,30,60,120]:
        if future:
            key = min(future,key=lambda x:abs(x-now-lead))
            if abs(key-now-lead)<=7.5:
                out[f'{lead}分後'] = round(future[key])
    if future:
        best = min(future,key=future.get)
        out['狙い目'] = f'{best//60:02d}:{best%60:02d}頃・{future[best]:.0f}分'
        if now+wait+30>close:
            out['行動の参考'] = '受付終了に注意'
        elif wait-future[best]>=15:
            out['行動の参考'] = f'別の予定があれば約{best-now}分後も候補（休止に注意）'
        elif previous is not None and abs(wait-previous)>=5:
            out['行動の参考'] = '増加傾向' if wait>previous else '減少傾向'
        else:
            out['行動の参考'] = '今も候補'
    return out


def cards(conn,park,source,forecast,closing,is_open,sort=None,filter_open=False,declining=False):
    if source.empty:
        st.info("該当する施設はありません。")
        return
    from measured_views import estimate_rows
    now = r.utc().tz_convert(r.JST)
    minute = now.hour*60+now.minute
    previous = {}
    if is_open:
        then = now-pd.Timedelta(minutes=30)
        for ride,value in conn.execute("""SELECT attraction,wait_time FROM wait_times
                WHERE quality='valid' AND park=? AND is_open=1 AND wait_time BETWEEN 0 AND 300
                AND observed_at_utc BETWEEN ? AND ? ORDER BY observed_at_utc""",
                (park,r.iso(then-pd.Timedelta(minutes=7)),r.iso(then+pd.Timedelta(minutes=7)))):
            previous[ride] = value
    lines = {}
    if not forecast.empty:
        for row in forecast.to_dict('records'):
            value = r.finite(row['Predicted Wait'])
            if value is not None:
                lines.setdefault(row['Attraction'],{})[int(row['Hour']*60+row.get('Minute',0))]=value
    fresh = set(r.fresh_open(source,now).Attraction) if is_open else set()
    source = source.copy()
    source.loc[~source.Attraction.isin(fresh),'Wait'] = np.nan
    source,_ = estimate_rows(st,source,park,current=True)
    rows = []
    for x in source.to_dict('records'):
        name = x['Attraction']
        wait = r.finite(x['Wait'])
        if filter_open and wait is None:
            continue
        row = decision(minute,int(closing*60),wait,lines.get(name),previous.get(name))
        if declining and (row['30分変化'] is None or row['30分変化']>=0):
            continue
        status = '閉園時間帯' if not is_open else '営業中' if wait is not None else '有効な現在値なし'
        stamp = pd.to_datetime(x.get("UpdatedUTC"),errors="coerce",utc=True)
        if is_open and x.get('Open') is False and pd.notna(stamp) and 0<=(now-stamp).total_seconds()<=1200:
            status = '休止・調整（理由不明）'
        rows.append({'施設':r.japanese_name(name),'表示（分）':wait,'営業状態':status,'推定実測（分）':x['推定実測（分）'],
                     **row,'エリア':utils.classify_attraction_area(name,park)})
    if not rows:
        st.info('条件に合う施設がありません。')
        return
    table = pd.DataFrame(rows)
    if sort:
        table = table.sort_values('エリア' if sort=='エリア' else '表示（分）',ascending=sort!='長い順',na_position='last')
    if len(table)<=5:
        for x in table.to_dict('records'):
            current = r.finite(x['表示（分）'])
            st.write(f"**{x['施設']}**　"+(f"表示 {current:.0f}分" if current is not None else x['営業状態']))
            st.write(f"狙い目 {x['狙い目']}　{x['行動の参考']}")
    st.dataframe(table,hide_index=True,width='stretch')
    st.write('短期予測は参考値です。時間は分単位で、受付終了や休止は現地で確認してください。')


def compare_history(hist,park,now,current):
    if hist.empty or not current:
        return {}
    major = set(utils.PARK_SETTINGS[park]['rides'])
    group = hist[hist.attraction.isin(major)&hist.hour.eq(now.hour)&hist.day.lt(str(now.date()))]
    # Compare the same major rides, with one mean per day.
    names = sorted(major.intersection(current))
    if len(names)<3 or group.empty:
        return {}
    daily = group.pivot_table(index='day',columns='attraction',values='wait_time').reindex(columns=names).dropna().mean(axis=1)
    mean = np.mean([current[k] for k in names])
    dates = pd.to_datetime(daily.index)
    past = daily[dates>=pd.Timestamp(now.date()-timedelta(days=30))]
    weekend = np.array([d.weekday()>=5 or __import__('jpholiday').is_holiday(d.date()) for d in dates],dtype=bool)
    result = {'過去30日と今日の順位':f'{1+int((past>mean).sum())}位／{len(past)+1}日' if len(past)==30 else '比較不能'}
    for label,series in [('同時間帯',daily),('同じ曜日',daily[dates.day_of_week==now.weekday()]),
                         ('同じ季節',daily[(dates.month%12)//3==(now.month%12)//3]),
                         ('平日',daily[~weekend]),('土日祝',daily[weekend])]:
        result[label] = f'{series.mean():.1f}分（{len(series)}日）' if len(series)>=3 else '比較不能'
    return result
