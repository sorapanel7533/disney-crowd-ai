"""Offline only. Separate issued, hourly shadow and short-horizon experiments."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time
import numpy as np
import pandas as pd

import data_quality
import reliability as r
from collection_monitor import PARK_FILES


def metrics(frame, column):
    e = (frame[column]-frame.actual).astype(float)
    a = e.abs()
    daily = a.groupby(frame.day).mean().to_numpy()
    rng = np.random.default_rng(20261213)
    band = np.quantile(rng.choice(daily,(1000,len(daily))).mean(axis=1),[.025,.975]) if len(daily)>1 else None
    return dict(n=len(e), days=len(daily), MAE=a.mean(), RMSE=np.sqrt((e**2).mean()), Bias=e.mean(),
                median=a.median(), p90=a.quantile(.90), over=(e>0).mean(), under=(e<0).mean(),
                within5=(a<=5).mean(), within10=(a<=10).mean(), within15=(a<=15).mean(),
                day_MAE_95=band.tolist() if band is not None else None)


def paired(frame, columns, denominator=None):
    matched = frame.dropna(subset=['actual',*columns])
    if matched.empty:
        return {}
    return {c:{**metrics(matched,c),'coverage':len(matched)/(denominator or len(frame))} for c in columns}


def details(frame, columns):
    result = {}
    for dimension in ['lead','cohort','attraction','hour','weekday','load','weather']:
        if dimension in frame:
            result[dimension] = {str(k):paired(g,columns) for k,g in frame.groupby(dimension, observed=True)}
    return result


def issued(db):
    shadow = pd.read_sql_query("""SELECT p.*,i.generated_at_utc FROM model_predictions p
        JOIN model_issues i USING(issue_key) WHERE p.status='evaluated'""",db)
    prod = pd.read_sql_query("""SELECT attraction, generated_at_utc, target_at_utc, actual_wait actual,
        predicted_wait production FROM predictions WHERE evaluation_status='evaluated'
        AND model_version=? AND feature_cutoff_utc<=generated_at_utc""",db,params=(r.MODEL_VERSION,))
    daily = pd.read_sql_query("""SELECT target_date day, predicted_crowd_index production,actual_crowd_index actual
        FROM daily_crowd_predictions WHERE forecast_kind='21:00' AND actual_crowd_index IS NOT NULL
        AND date(generated_at_utc,'+9 hours','+1 day')=target_date
        AND strftime('%H',generated_at_utc,'+9 hours')='21' AND model_version=?""", db, params=(r.MODEL_VERSION,))
    out = {'daily_index':paired(daily,['production'])}
    for label,raw in [('shadow',shadow),('production',prod)]:
        if raw.empty:
            continue
        if label=='shadow':
            raw = raw.pivot(index=['issue_key','attraction','cohort','target_at_utc','generated_at_utc','actual'],
                            columns='model_version',values='predicted').reset_index()
            columns = ['legacy-corrected-v1','weekday-hour-median-v1','weighted-history-candidate-v1','recent-trend-candidate-v1']
        else:
            columns = ['production']
        target = pd.to_datetime(raw.target_at_utc,utc=True,format='mixed').dt.tz_convert(r.JST)
        origin = pd.to_datetime(raw.generated_at_utc,utc=True,format='mixed').dt.tz_convert(r.JST)
        raw['day'] = target.dt.date
        raw['hour'] = target.dt.hour
        raw['weekday'] = target.dt.day_of_week
        raw['lead'] = pd.cut((target.dt.normalize()-origin.dt.normalize()).dt.days,
                             [-1,0,1,7,30],labels=['same','tomorrow','2-7','8-30'])
        raw['load'] = pd.cut(raw.actual,[-1,15,45,90,300])
        raw = raw[target>origin]
        if set(columns)<=set(raw.columns):
            out[label] = paired(raw,columns)
            out[label+'_groups'] = details(raw,columns)
            if label == 'production':
                from paired_forecasts import match
                same = match(raw,r.load_history(db))
                if not same.empty:
                    alternatives = ['production','median','decay']
                    out['matched_production'] = paired(same,alternatives,len(raw))
                    out['matched_groups'] = details(same,alternatives)
    return out


def short_samples(valid, lead):
    # A slot's outcome is known only once its last report has arrived.
    outcomes = valid.groupby(['attraction','slot'],as_index=False).agg(actual=('wait_time','mean'),
                    known=('fetched','max'), rain=('rain','mean'))
    outcomes['origin'] = outcomes.slot - pd.Timedelta(minutes=lead)
    src = valid[['attraction','stamp','fetched','wait_time']].copy()
    src['available'] = src[['stamp','fetched']].max(axis=1).dt.tz_convert(r.JST)
    src['stamp'] = src.stamp.dt.tz_convert(r.JST)
    src = src.sort_values("available")
    for lag in [0,15,30,60]:
        outcomes['at'] = outcomes.origin-pd.Timedelta(minutes=lag)
        q = pd.merge_asof(outcomes.sort_values('at'),src,left_on='at',right_on='available',
                          by='attraction',direction='backward',tolerance=pd.Timedelta(minutes=20))
        age = (q['at']-q.stamp).dt.total_seconds()/60
        q['lag'+str(lag)] = q.wait_time.where(age.between(0,20)&q.stamp.dt.date.eq(q.slot.dt.date))
        outcomes = q.drop(columns=['available','stamp','fetched','wait_time'])
    outcomes['day'] = outcomes.slot.dt.strftime('%Y-%m-%d')
    outcomes['weekday'] = outcomes.slot.dt.day_of_week
    outcomes['hour'] = outcomes.slot.dt.hour
    outcomes['lead'] = lead
    outcomes['weather'] = np.select([outcomes.rain.gt(0),outcomes.rain.eq(0)],['rain','dry'],default='unknown')
    return outcomes


def experiment(db,park):
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.linear_model import Ridge
    from lightgbm import LGBMRegressor
    from utils import PARK_SETTINGS
    valid = data_quality.classify(r.load_history(db))
    valid = valid[valid.eligible & valid.slot.dt.hour.between(9,20)]
    frame = pd.concat([short_samples(valid,m) for m in [15,30,60,120,180]],ignore_index=True)
    days = sorted(frame.day.unique())
    if len(days)<12:
        return {'reason':'too few days'}
    calibration, final = days[len(days)//2],days[2*len(days)//3]
    rows = frame.dropna(subset=['lag0']).copy()
    rows['cohort'] = np.where(rows.attraction.isin(PARK_SETTINGS[park]['rides']),'major','nonmajor')
    rows['load'] = pd.cut(rows.actual,[-1,15,45,90,300])
    rows['change'] = rows.lag0-rows.lag30.fillna(rows.lag0)
    rows['latest'] = rows.lag0
    rows['trend'] = (rows.lag0+.25*rows.change).clip(lower=0)
    rows['weekday_holiday'] = rows.weekday>=5
    lag_cols = ['lag15','lag30','lag60']
    for c in lag_cols:
        rows[c] = rows[c].fillna(rows.lag0)
    X = pd.get_dummies(rows[['lag0',*lag_cols,'change','hour','lead','weekday','weekday_holiday','attraction']],
                       columns=['attraction'],dtype=float).astype(float)
    result = []
    costs = {}
    # Daily expanding origin. No training labels from the day being tested.
    for day in days[len(days)//2:]:
        test = rows[rows.day==day].copy()
        if test.empty:
            continue
        cutoff = test.origin.min()
        train = rows[(rows.day<day)&(rows.known<cutoff)&(rows.slot+pd.Timedelta(minutes=15)<=cutoff)]
        if train.empty:
            continue
        history = valid[(valid.day<day)&(valid.fetched<cutoff.tz_convert('UTC'))]
        byhour = history.groupby(['attraction','day','hour']).wait_time.mean().reset_index()
        byhour['weekday'] = pd.to_datetime(byhour.day).dt.day_of_week
        overall = byhour.groupby('attraction').wait_time.median()
        for fields in [['attraction','hour'],['attraction','hour','weekday']]:
            med = byhour.groupby(fields).wait_time.median()
            test['median'] = med.reindex(pd.MultiIndex.from_frame(test[fields])).to_numpy()
            test['median'] = test['median'].fillna(test.get('fallback',test.attraction.map(overall)))
            test['fallback'] = test['median']
        byhour['w'] = np.exp((pd.to_datetime(byhour.day)-pd.Timestamp(day)).dt.days/10)
        byhour['wx'] = byhour.wait_time*byhour.w
        grouped = byhour.groupby(['attraction','hour'])[['w','wx']].sum()
        test['weighted'] = (grouped.wx/grouped.w).reindex(pd.MultiIndex.from_frame(test[['attraction','hour']])).to_numpy()
        test['weighted'] = test.weighted.fillna(test['median'])
        for name,model,omit in [
            ('ridge',Ridge(alpha=8),[]),('no_lags',Ridge(alpha=8),lag_cols+['change']),
            ('no_calendar',Ridge(alpha=8),['weekday','weekday_holiday']),
            ('forest',RandomForestRegressor(random_state=10,n_estimators=24,min_samples_leaf=12,n_jobs=2,max_depth=12),[]),
            ('lightgbm',LGBMRegressor(random_state=10,n_estimators=60,num_leaves=15,n_jobs=2,verbosity=-1),[])]:
            start = time.monotonic()
            features = X.drop(columns=omit)
            features.columns = [f'x{i}' for i in range(features.shape[1])]
            model.fit(features.loc[train.index],train.actual)
            test[name] = np.clip(model.predict(features.loc[test.index]),0,300)
            costs[name] = costs.get(name,0)+time.monotonic()-start
        test['ensemble'] = (test.forest+test.lightgbm+test.ridge)/3
        result.append(test)
    if not result:
        return {'reason':'no usable origin'}
    forecasts = pd.concat(result)
    columns = ['latest','trend','median','weighted','ridge','no_lags','no_calendar','forest','lightgbm','ensemble']
    test = forecasts[forecasts.day>=final].dropna(subset=columns)
    cal = forecasts[(forecasts.day<final)&(forecasts.known<test.origin.min())].dropna(subset=columns)
    intervals = {}
    for lead,group in test.groupby('lead'):
        residuals = (cal.ensemble-cal.actual).abs()[cal.lead.eq(lead)]
        if len(residuals)<20:
            continue
        radius = residuals.quantile(.8,interpolation='higher')
        lo,hi = (group.ensemble-radius).clip(lower=0), group.ensemble+radius
        intervals[str(lead)] = dict(n=len(group),days=group.day.nunique(),coverage=group.actual.between(lo,hi).mean(),
                                    width=(hi-lo).mean(),radius=radius)
    return dict(calibration=calibration,final=final,last=days[-1],eligible=len(valid),cost_sec=costs,
                overall=paired(test,columns,len(frame[frame.day>=final])), groups=details(test,columns),
                intervals80=intervals,possible={str(k):len(g) for k,g in frame[frame.day>=final].groupby('lead')})


if __name__ == '__main__':
    root = Path(sys.argv[1])
    for park,name in PARK_FILES.items():
        with closing(sqlite3.connect((root/name).resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            from index_study import compare
            out = issued(db)
            out['index_comparison'] = compare(db,park)
            out['research'] = experiment(db,park)
            print(park, {k:round(v['MAE'],2) for k,v in out['research'].get('overall',{}).items()},flush=True)
            (root/(park+'-research.json')).write_text(json.dumps(out,ensure_ascii=False,allow_nan=False,
                default=lambda v:v.item()),encoding='utf8')
