"""Direct comparison against immutable 15-minute production issues."""
import numpy as np
import pandas as pd
import reliability as r
from data_quality import classify


def match(frame, history):
    valid = classify(history)
    valid = valid.loc[valid.eligible].copy()
    if frame.empty or valid.empty:
        return pd.DataFrame()
    out = []
    for issue, targets in frame.groupby('generated_at_utc'):
        origin = r.utc(issue)
        past = valid[(valid.fetched<origin)&(valid.stamp<origin)&
                     ((valid.slot+pd.Timedelta(minutes=15))<=origin)]
        if past.empty:
            continue
        history_day = past.groupby(['attraction','day','hour'],as_index=False).wait_time.mean()
        history_day['weekday'] = pd.to_datetime(history_day.day).dt.day_of_week
        history_day['w'] = np.exp((pd.to_datetime(history_day.day)-origin.tz_convert(r.JST).tz_localize(None)).dt.days/10)
        history_day['wx'] = history_day.wait_time*history_day.w
        byhour = history_day.groupby(['attraction','hour'])
        sums = byhour[['w','wx']].sum()
        t = targets.copy()
        keys = pd.MultiIndex.from_frame(t[['attraction','hour']])
        t['decay'] = (sums.wx/sums.w).reindex(keys).to_numpy()
        t['median'] = history_day.groupby(['attraction','hour','weekday']).wait_time.median().reindex(
            pd.MultiIndex.from_frame(t[['attraction','hour','weekday']])).to_numpy()
        t['median'] = t['median'].fillna(pd.Series(byhour.wait_time.median().reindex(keys).to_numpy(),index=t.index))
        out.append(t)
    return pd.concat(out) if out else pd.DataFrame()
