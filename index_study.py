"""Compare two definitions on the same observed quarter-hours. No attendance labels."""
import pandas as pd
from data_quality import classify
import reliability as r
import utils


def compare(db,park):
    df = classify(r.load_history(db))
    if df.empty:
        return {}
    v = df[df.eligible & df.slot.dt.hour.between(9,20)]
    slots = v.groupby(['slot','attraction']).wait_time.mean().unstack()
    base = slots.loc[slots.index < pd.Timestamp('2026-11-15',tz=r.JST)]
    if base.empty:
        return {}
    # Fixed reference: medians and IQRs of the initial sample; avoid tiny denominators.
    center = base.median()
    scale = (base.quantile(.75)-base.quantile(.25)).clip(lower=5)
    test = slots.loc[slots.index >= pd.Timestamp('2026-11-15',tz=r.JST)]
    z = ((test-center)/scale).clip(-2,2).loc[:,base.count()>=30]
    norm = (5.5+2.25*z.mean(axis=1)).where(z.count(axis=1)>=15)
    major = test.reindex(columns=utils.PARK_SETTINGS[park]['rides'])
    limits = utils.MAJOR_CROWD_BASELINES[park]
    raw = (4*(major.mean(axis=1)/limits['avg_wait_normal']).clip(0,2.2)
           +2.2*(major.max(axis=1)/limits['max_wait_normal']).clip(0,2)
           +.8*(major.std(axis=1)/limits['std_wait_normal']).clip(0,2))
    score = (1+9*raw/14.8).round(1).where(major.count(axis=1)>=3)
    matched = pd.DataFrame({'current':score,'standardized':norm}).dropna()
    if len(matched)<2 or (matched.nunique()<2).any():
        return {}
    return dict(days=len(set(matched.index.date)),slots=len(matched),rank_correlation=matched.corr('spearman').iloc[0,1],
                mean_abs_difference=(matched.current-matched.standardized).abs().mean(),
                current_available=int(score.count()),standardized_available=int(norm.count()))
