"""Availability evidence. Missing times are never censored non-sellouts."""
from datetime import timedelta
import pandas as pd
from dpa import eligible


def summarize(history,park,today,days=30):
    evidence = {}
    if not history.empty:
        for x in history.sort_values('observed_at').to_dict('records'):
            date = pd.Timestamp(x['target_date']).date()
            hour = x.get('sellout_hour')
            if pd.notna(hour) and 0<=hour<24:
                evidence[date,x['attraction']] = float(hour)
            elif x.get('status')=='confirmed_available_at_close':
                evidence[date,x['attraction']] = 'available'
    result=[]
    for ride in eligible(park,today):
        counts={'終了時刻あり':0,'閉園まで販売確認':0,'観測不明':0,'対象外（登録条件）':0}
        same=[]
        for i in range(1,days+1):
            day=today-timedelta(days=i)
            value=evidence.get((day,ride))
            if value=='available':
                counts['閉園まで販売確認']+=1
            elif value is not None:
                counts['終了時刻あり']+=1
                if day.weekday()==today.weekday():
                    same.append(value)
            elif ride not in eligible(park,day):
                counts['対象外（登録条件）']+=1
            else:
                counts['観測不明']+=1
        mid = round(pd.Series(same).median()*60) if len(same)>=3 else None
        result.append({'施設':ride,**counts,'同曜日の終了中央値':f'{mid//60:02d}:{mid%60:02d}' if mid else '不足'})
    return pd.DataFrame(result)
