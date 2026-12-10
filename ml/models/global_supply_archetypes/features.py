"""Strict ten-year population, row audit, seven raw features and two scalers."""
from collections import Counter

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

from .input import SOURCE_MAP, GRAIN, validate_contract

MEASURES=['production_tonnes','area_harvested_ha','yield_kg_ha']
FEATURES=['production_cagr_10y','area_harvested_cagr_10y','yield_cagr_10y',
          'production_growth_volatility_10y','yield_growth_volatility_10y',
          'global_production_share_end','global_production_share_change_pp_10y']
MODEL_FEATURES=FEATURES[1:]
FORMULAS={
    FEATURES[0]:{'formula':'(production_end / production_start) ** (1 / 9) - 1','unit':'fraction/year','source_fields':['production_tonnes']},
    FEATURES[1]:{'formula':'(area_end / area_start) ** (1 / 9) - 1','unit':'fraction/year','source_fields':['area_harvested_ha']},
    FEATURES[2]:{'formula':'(yield_end / yield_start) ** (1 / 9) - 1','unit':'fraction/year','source_fields':['yield_kg_ha']},
    FEATURES[3]:{'formula':'std(log(production_t / production_(t-1)), ddof=1)','unit':'log growth','source_fields':['production_tonnes']},
    FEATURES[4]:{'formula':'std(log(yield_t / yield_(t-1)), ddof=1)','unit':'log growth','source_fields':['yield_kg_ha']},
    FEATURES[5]:{'formula':'country_production_end / sum(direct_valid_country_production_end)','unit':'fraction','source_fields':['production_tonnes']},
    FEATURES[6]:{'formula':'share_end - share_start','unit':'fraction difference (multiply 100 to display pp)','source_fields':['production_tonnes']}}


def build_profiles(frame):
    validate_contract(frame)
    data=frame.copy().reset_index(drop=True)
    data.calendar_year=data.calendar_year.astype(int)
    for m in MEASURES: data[m]=pd.to_numeric(data[m],errors='coerce')
    data['status']='RETAINED'
    data.loc[~data.country_type.eq('COUNTRY'),'status']='EXCLUDED_NON_COUNTRY'
    invalid=~np.isfinite(data[MEASURES]).all(axis=1)
    data.loc[data.status.eq('RETAINED')&invalid,'status']='EXCLUDED_MISSING_MEASURE'
    data.loc[data.status.eq('RETAINED')&data[MEASURES].le(0).any(axis=1),'status']='EXCLUDED_NONPOSITIVE_MEASURE'
    valid=data[data.status.eq('RETAINED')]
    years=[set(valid.loc[valid.commodity_code.eq(c),'calendar_year']) for c in SOURCE_MAP]
    common=set.intersection(*years)
    end=max(common) if common else None
    start=end-9 if end is not None else None
    if end is not None:
        data.loc[data.status.eq('RETAINED')&~data.calendar_year.between(start,end),'status']='EXCLUDED_OUTSIDE_WINDOW'
    else:
        data.loc[data.status.eq('RETAINED'),'status']='EXCLUDED_INCOMPLETE_10_YEAR_SERIES'
    # Global denominator uses all valid direct-country annual rows, including short series.
    annual=data[data.status.eq('RETAINED')].copy()
    totals=annual.groupby(['commodity_code','calendar_year']).production_tonnes.sum()
    profiles=[]; profile_exclusions=[]
    for (country,c),group in data.groupby(['country_m49_code','commodity_code'],dropna=False,sort=True):
        g=group[group.status.eq('RETAINED')].sort_values('calendar_year')
        if end is None or len(g)!=10 or g.calendar_year.tolist()!=list(range(start,end+1)):
            data.loc[g.index,'status']='EXCLUDED_INCOMPLETE_10_YEAR_SERIES'
            profile_exclusions.append(dict(country_m49_code=str(country),commodity_code=c,reason='INCOMPLETE_10_YEAR_SERIES'))
            continue
        row=dict(country_m49_code=country,country_name=g.country_name.iloc[0],commodity_code=c,
                 commodity_name=g.commodity_name.iloc[0],window_start_year=start,window_end_year=end,
                 production_tonnes_end=float(g.production_tonnes.iloc[-1]))
        with np.errstate(over='ignore',invalid='ignore',divide='ignore'):
            for m,f in zip(MEASURES,FEATURES[:3]): row[f]=float((g[m].iloc[-1]/g[m].iloc[0])**(1/9)-1)
            for m,f in [(MEASURES[0],FEATURES[3]),(MEASURES[2],FEATURES[4])]:
                row[f]=float(np.std(np.diff(np.log(g[m].to_numpy())),ddof=1))
            first=float(g.production_tonnes.iloc[0]/totals.loc[c,start])
            last=float(g.production_tonnes.iloc[-1]/totals.loc[c,end])
            row[FEATURES[5]]=last; row[FEATURES[6]]=last-first
        if not np.isfinite([row[f] for f in FEATURES]).all():
            data.loc[g.index,'status']='EXCLUDED_INCOMPLETE_10_YEAR_SERIES'
            profile_exclusions.append(dict(country_m49_code=str(country),commodity_code=c,reason='NONFINITE_FEATURE_OR_DENOMINATOR'))
            continue
        profiles.append(row)
    columns=['country_m49_code','country_name','commodity_code','commodity_name','window_start_year','window_end_year','production_tonnes_end']+FEATURES
    p=pd.DataFrame(profiles,columns=columns).sort_values(['commodity_code','country_m49_code']).reset_index(drop=True)
    counts={c:int(p.commodity_code.eq(c).sum()) for c in SOURCE_MAP}
    vietnam={c:int((p.commodity_code.eq(c)&p.country_m49_code.eq('704')).sum()) for c in SOURCE_MAP}
    gates={'overall_profiles':len(p)>=30,'per_commodity':all(n>=10 for n in counts.values()),
           'vietnam_three_profiles':all(n==1 for n in vietnam.values()),
           'ten_consecutive_years':all(p.window_end_year-p.window_start_year==9),
           'no_duplicate_grain':True,'common_complete_year':end is not None}
    report=dict(source_rows=len(data),source_rows_by_commodity={c:int(data.commodity_code.eq(c).sum()) for c in SOURCE_MAP},
                window_start_year=start,window_end_year=end,eligible_profiles=len(p),eligible_by_commodity=counts,
                vietnam_profiles=vietnam,row_status_counts={str(k):int(v) for k,v in data.status.value_counts().items()},
                profile_exclusion_counts=dict(Counter(r['reason'] for r in profile_exclusions)),
                row_status_counts_by_commodity={c:{str(k):int(v) for k,v in data.loc[data.commodity_code.eq(c),'status'].value_counts().items()} for c in SOURCE_MAP},
                profile_exclusions=profile_exclusions,quality_gates=gates,feasible=all(gates.values()),
                zero_variance_features=[],share_denominator='valid positive direct COUNTRY annual rows, including incomplete profiles')
    return p,data,report


def standardize(profiles,report, feature_names=None):
    features=list(MODEL_FEATURES if feature_names is None else feature_names)
    z=pd.DataFrame(index=profiles.index,columns=features,dtype=float)
    stats={}; removed=set()
    for c in SOURCE_MAP:
        g=profiles[profiles.commodity_code.eq(c)]
        mean=g[features].mean(); std=g[features].std(ddof=1)
        stats[c]={'mean':mean.to_dict(),'sample_std':std.to_dict()}
        for f in features:
            if not np.isfinite(std[f]) or std[f]==0: removed.add(f)
            else: z.loc[g.index,f]=(g[f]-mean[f])/std[f]
    names=[f for f in features if f not in removed]
    report['zero_variance_features']=[dict(reason='ZERO_VARIANCE_FEATURE',feature=f) for f in features if f in removed]
    report['quality_gates']['minimum_features']=len(names)>=4
    report['feasible']=report['feasible'] and len(names)>=4
    if not names: return np.empty((len(profiles),0)),z[names],names,None
    scaler=StandardScaler()
    x=scaler.fit_transform(z[names])
    scaler.within_commodity_stats_=stats
    return x,z[names],names,scaler
