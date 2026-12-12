"""Optional constraints for the existing route planner."""
from datetime import datetime
import streamlit as st

import reliability as r
import routing
import utils
import dpa


def options(db,park,day,selected,start,end):
    a,b = map(routing.minutes,(start,end))
    with st.expander('優先施設・食事・ショー・DPA・途中から再計算'):
        if day==r.jst_date() and st.toggle('今から残りの予定を計算'):
            now = datetime.now(r.JST)
            a = max(a,now.hour*60+now.minute)
        done = st.multiselect('体験済み',selected,format_func=r.japanese_name)
        wanted = [x for x in selected if x not in done]
        must = st.multiselect('絶対に乗りたい施設（ほかは時間があれば）',wanted,format_func=r.japanese_name)
        start_area = st.selectbox('開始エリア',['指定なし',*utils.get_theme_port_map(park)])
        reduce_walk = st.toggle('移動を減らす')
        buffer = st.select_slider('体験ごとの余裕（分）',[0,5,10,15],value=5)
        st.markdown('[公式マップで経路を確認](https://www.tokyodisneyresort.jp/'+('tdl' if park=='Disneyland' else 'tds')+'/map.html)')
        slots = list(range(a,b,15))
        blocks = []
        for name,duration in [('食事',45),('休憩',15)]:
            choice = st.selectbox(name+f'（{duration}分）',[None,*[t for t in slots if t+duration<=b]],
                                  format_func=lambda m:'指定なし' if m is None else routing.label(m))
            if choice is not None:
                blocks.append((choice,choice+duration,name))
        shows = {}
        for name,show in db.execute("""SELECT DISTINCT show_name,show_time FROM show_schedules
                 WHERE target_date=? AND park=? AND status='scheduled'""",(str(day),park)):
            hour = utils._parse_show_time_to_hour(show)
            if hour is not None:
                t = round(hour*60)
                if a<=t-20 and t+35<=b:
                    shows[f'{routing.label(t)}　{name}'] = (t-20,t+35,name)
        if shows:
            for x in st.multiselect('ショー（移動・待機20分＋鑑賞35分を仮定）',sorted(shows)):
                blocks.append(shows[x])
        else:
            st.write('この時間内に組み込める公演予定はありません。')
        passes = {}
        for name in st.multiselect('購入済みDPAのある施設',[n for n in wanted if n in dpa.eligible(park,day)] if slots else [],
                                   format_func=r.japanese_name):
            begin = st.selectbox(r.japanese_name(name)+' 利用開始',slots,format_func=routing.label)
            limit = st.selectbox(r.japanese_name(name)+' 利用終了',[t for t in [*slots,b] if t>begin],format_func=routing.label)
            passes[name]=(begin,limit)
    return a,wanted,dict(mandatory=must,start_area='' if start_area=='指定なし' else start_area,
                 reduce_walk=reduce_walk,buffer=buffer,blocks=blocks,dpa=passes)
