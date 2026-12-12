"""Time-constrained routes; durations are explicitly estimates, not measured walks."""
from itertools import permutations
import math
import pandas as pd


def minutes(value):
    if isinstance(value,str):
        h,m = map(int,value.split(':')[:2])
        return h*60+m
    return int(value)


def label(value):
    value = math.ceil(value)
    return f'{value//60:02d}:{value%60:02d}'


def wait_at(frame, attraction, minute):
    if frame is None or frame.empty or 'Attraction' not in frame:
        return None
    rows = frame[frame.Attraction.eq(attraction)].dropna(subset=['Predicted Wait']).copy()
    if rows.empty:
        return None
    rows['_minute'] = rows.Hour*60 + rows.get('Minute',0)
    if minute < rows._minute.min() or minute > rows._minute.max()+14:
        return None
    return float(rows.iloc[(rows._minute-minute).abs().argsort().iloc[0]]['Predicted Wait'])


def duration(attraction):
    # Broad experience estimates include boarding; displayed as assumptions.
    if any(x in attraction.lower() for x in ('railroad','riverboat','transit','gondola')):
        return 18
    if any(x in attraction.lower() for x in ('theater','room','philharmagic','encounter')):
        return 20
    if any(x in attraction.lower() for x in ('soaring','journey','beauty')):
        return 12
    return 8


def simulate(frame, order, start, end, area_for=lambda a:'', closed=()):
    current, total, previous = start, 0.0, None
    rows, skipped, warnings = [], [], []
    for a in order:
        if a in closed:
            skipped.append(a); warnings.append(f'{a}: 現在運休中（再開時刻不明）'); continue
        travel = 5 if previous is None or area_for(previous)==area_for(a) else 12
        queue_start = current + travel
        wait = wait_at(frame,a,queue_start)
        if wait is None:
            skipped.append(a); warnings.append(f'{a}: 予測不足'); continue
        ride = duration(a)
        finish = queue_start+math.ceil(wait)+ride
        if finish > end:
            skipped.append(a); warnings.append(f'{a}: 終了までに体験完了できません'); continue
        rows.append({'順番':len(rows)+1,'開始時刻':label(current),'Attraction':a,
                     '予測待ち時間':round(wait,1),'移動（推定分）':travel,'体験（推定分）':ride,
                     '移動・体験込み所要':finish-current,'終了時刻':label(finish)})
        current,total,previous = finish,total+wait,a
    return rows,total,current,warnings,skipped,[]


# Rough adjacency from the official park layouts. No measured distances.
NEIGHBORS = [
    "ワールドバザール アドベンチャーランド ウエスタンランド クリッターカントリー ファンタジーランド 美女と野獣エリア トゥーンタウン トゥモローランド ワールドバザール",
    "メディテレーニアンハーバー アメリカンウォーターフロント ポートディスカバリー ロストリバーデルタ ファンタジースプリングス アラビアンコースト マーメイドラグーン ミステリアスアイランド メディテレーニアンハーバー",
    "ロストリバーデルタ マーメイドラグーン", "ポートディスカバリー ミステリアスアイランド",
    "ウエスタンランド ファンタジーランド トゥモローランド",
]


def walk(a,b):
    if not a:
        return 5
    if 'その他' in (a,b):
        return 12
    if a==b:
        return 5
    return 10 if any(f'{a} {b}' in line or f'{b} {a}' in line for line in NEIGHBORS) else 18


def optimize(frame, selected, start, end, area_for=lambda a:'', closed=(), *, mandatory=(),
             blocks=(), dpa=None, start_area='', reduce_walk=False, buffer=0):
    """Compare feasible routes with the same constraints and a bounded search."""
    from functools import lru_cache
    start,end = minutes(start),minutes(end)
    selected = list(dict.fromkeys(selected))
    blocks = sorted(blocks)
    dpa = dpa or {}
    if any(a<b and b>start and a<end and (a<start or b>end) for a,b,_ in blocks):
        raise ValueError('予定が指定した時間帯に収まりません。')
    if any(a>=b or (i and blocks[i-1][1]>a) for i,(a,b,_) in enumerate(blocks)):
        raise ValueError('固定予定が重なっています。')
    areas = {a:area_for(a) for a in selected}
    predictions = {}
    if frame is not None and not frame.empty:
        for x in frame.to_dict('records'):
            if pd.notna(x.get('Predicted Wait')):
                predictions.setdefault(x['Attraction'],{})[int(x['Hour']*60+x.get('Minute',0))]=float(x['Predicted Wait'])

    @lru_cache(maxsize=20000)
    def step(a,prev,current):
        if a in closed or (not predictions.get(a) and a not in dpa):
            return None
        for left,right,title in [*blocks,(end,end,'')]:
            if right<=current and not (right==end and left==end):
                continue
            travel = walk(prev,areas[a])
            arrival = current+travel
            if a in dpa:
                earliest,latest = dpa[a]
                arrival=max(earliest,arrival)
                if arrival>=latest:
                    return None
                wait = 10
            else:
                times=predictions[a]
                if arrival<min(times) or arrival>max(times)+14:
                    return None
                wait=times[min(times,key=lambda m:abs(m-arrival))]
            finish = arrival+math.ceil(wait)+duration(a)+buffer
            if finish<=min(left,end):
                return current, travel, arrival, wait, finish
            current,prev = right,'その他'
        return None

    def plan(order):
        current,prev=start,start_area
        rows,total,distance=[],0,0
        for a in order:
            result=step(a,prev,current)
            if result is None:
                continue
            before,travel,arrival,wait,current = result
            rows.append((a,before,travel,arrival,wait,current))
            total+=wait
            distance+=travel
            prev=areas[a]
        priority = sum(x[0] in mandatory for x in rows)
        return (-priority,-len(rows),total+distance*int(reduce_walk),current),rows,total,distance

    baseline=plan(selected)
    best=baseline
    if len(selected)<=6:
        for order in permutations(selected):
            candidate=plan(order)
            if candidate[0]<best[0]:
                best=candidate
    else:
        # A bounded beam, plus original order, avoids factorial work.
        beam=[()]
        for _ in range(len(selected)):
            next_orders=[p+(a,) for p in beam for a in selected if a not in p]
            ranked=sorted(((plan(p),p) for p in next_orders),key=lambda x:x[0][0])
            beam=[p for _,p in ranked[:10]]
            if ranked[0][0][0]<best[0]:
                best=ranked[0][0]
    _,route,total,distance=best
    rows=[{'順番':i+1,'開始時刻':label(before),'Attraction':a,'入列':label(arrival),
           '予測待ち時間':round(wait,1),'移動（推定分）':travel,'体験（推定分）':duration(a),
           '移動・体験込み所要':finish-before,'終了時刻':label(finish),'利用':'DPA' if a in dpa else '通常'}
          for i,(a,before,travel,arrival,wait,finish) in enumerate(route)]
    names={row[0] for row in route}
    skipped=[a for a in selected if a not in names]
    filled=[]
    if frame is not None and '理由' in frame:
        filled=sorted(set(frame.loc[frame.Attraction.isin(names)&frame['理由'].astype(str).str.contains('補完',na=False),'Attraction']))
    comparable = names=={row[0] for row in baseline[1]} and bool(names)
    last=max([best[0][3]]+[b for a,b,_ in blocks if start<=a<b<=end])
    return pd.DataFrame(rows),dict(total_wait=round(total,1),end_time=label(last),skipped=skipped,
        warnings=[f'{a}：休止・時間不足・予測不足のいずれか' for a in skipped],filled_attractions=filled,
        completed_count=len(rows),selected_count=len(selected),baseline_completed=len(baseline[1]),baseline_wait=baseline[2],
        saved_wait=round(baseline[2]-total,1) if comparable else None,travel=distance,
        message='希望の優先度と体験数を優先。徒歩5〜18分、体験8〜20分、DPA待ち10分は推定です。')
