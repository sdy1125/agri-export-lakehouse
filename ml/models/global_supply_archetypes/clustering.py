"""KMeans protocol, validation diagnostics and supply-profile interpretation."""
import json
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import (adjusted_rand_score, silhouette_score, silhouette_samples,
                             davies_bouldin_score, calinski_harabasz_score)
from threadpoolctl import threadpool_limits

from .features import FEATURES, MODEL_FEATURES, MEASURES

CONFIG=dict(init='k-means++',n_init=50,max_iter=500,random_state=42)


def select_k(metrics):
    viable=metrics[metrics.viability_status.eq('VIABLE')]
    if viable.empty: return None
    best=viable.silhouette_score.max()
    tied=viable[best-viable.silhouette_score<=.01+1e-12]
    return int(tied.sort_values('k').iloc[0].k)


def evaluate_fixed_k(x,z,k):
    """Fit one candidate and all 200 global ARI resamples, fixed protocol."""
    with threadpool_limits(limits=1):
        model=KMeans(n_clusters=k,**CONFIG).fit(x);reference=model.labels_
        if len(np.unique(reference))!=k:
            return reference,dict(inertia=float(model.inertia_),base_viable=False,reason='COLLAPSED_CLUSTERS',bootstrap_valid_runs=0)
        rng=np.random.default_rng(42);aris=[]
        for _ in range(200):
            sample=rng.choice(len(x),size=int(np.floor(.8*len(x))),replace=False)
            if len(sample)<k:continue
            candidate=KMeans(n_clusters=k,**CONFIG).fit_predict(x[sample])
            if len(np.unique(candidate))==k:aris.append(adjusted_rand_score(reference[sample],candidate))
        sil=float(silhouette_score(x,reference));checks,summary=quality_checks(reference,z,sil,aris)
        reasons=[reason for reason,ok in checks.items() if not ok]
        return reference,dict(inertia=float(model.inertia_),silhouette_score=sil,
            davies_bouldin_score=float(davies_bouldin_score(x,reference)),
            calinski_harabasz_score=float(calinski_harabasz_score(x,reference)),**summary,
            base_viable=not reasons,reason=';'.join(reasons))


def evaluate(x,z):
    rows=[];labels={};diagnostics=[]
    for k in [2,3,4]:
        if not 2<=k<len(x):
            rows.append(dict(k=k,viability_status='NOT_VIABLE',reason='INVALID_K'));continue
        reference,metric=evaluate_fixed_k(x,z,k);labels[k]=reference
        metric['viability_status']='VIABLE' if metric.pop('base_viable') else 'NOT_VIABLE'
        rows.append(dict(k=k,**metric))
        if len(np.unique(reference))>1:
            for i,value in enumerate(silhouette_samples(x,reference)):
                diagnostics.append(dict(k=k,profile_index=i,cluster_id=int(reference[i]),silhouette=float(value)))
    return pd.DataFrame(rows),labels,pd.DataFrame(diagnostics)


def quality_checks(reference,z,sil,aris):
    """Base gates; extreme z flags are descriptive audit statistics only."""
    clusters=np.unique(reference)
    sizes=np.array([(reference==j).sum() for j in clusters])
    outlier=(np.abs(np.asarray(z))>3).any(axis=1)
    rates=[float(outlier[reference==j].mean()) for j in clusters]
    median=float(np.median(aris)) if len(aris) else None
    p25=float(np.percentile(aris,25)) if len(aris) else None
    minimum=max(8,int(np.ceil(.05*len(reference))))
    summary=dict(minimum_cluster_size=int(sizes.min()),maximum_cluster_share=float(sizes.max()/len(reference)),
                 cluster_outlier_share_max=max(rates),minimum_cluster_size_required=minimum,
                 bootstrap_ari_median=median,bootstrap_ari_p25=p25,bootstrap_valid_runs=len(aris))
    checks={'SILHOUETTE':sil>=.25,'BOOTSTRAP_MEDIAN':median is not None and median>=.60,
            'BOOTSTRAP_P25':p25 is not None and p25>=.45,'BOOTSTRAP_VALID_RUNS':len(aris)==200,
            'MINIMUM_CLUSTER_SIZE':sizes.min()>=minimum,'MAXIMUM_CLUSTER_SHARE':sizes.max()/len(reference)<=.80}
    return checks,summary


def interpret(profiles,z):
    """Median descriptions after membership validation; never used to select k."""
    p=profiles.copy();p['average_volatility']=p[FEATURES[3:5]].mean(axis=1)
    raw=p.groupby('cluster_id')[FEATURES].median()
    iqr=p.groupby('cluster_id')[FEATURES].quantile(.75)-p.groupby('cluster_id')[FEATURES].quantile(.25)
    vol=p.groupby('cluster_id').average_volatility.median()
    counts=p.groupby('cluster_id').size();population_vol=float(p.average_volatility.median())
    rows=[]
    for cluster,r in raw.iterrows():
        n=int(counts.loc[cluster]);fraction=n/len(p)
        if n==counts.max() and fraction>=.60 and -.01<=r[FEATURES[0]]<=.01 and vol.loc[cluster]<vol.max():
            label,short,branch='Nhóm phổ biến · trung vị tăng trưởng thấp','Nhóm phổ biến','CORE_LOW_GROWTH'
        elif r[FEATURES[0]]>=.01 and r[FEATURES[1]]>=.01 and r[FEATURES[6]]>0:
            label,short,branch='Nhóm có trung vị mở rộng diện tích và tăng tỷ trọng sản lượng','Trung vị mở rộng','EXPANDING_GAINING_SHARE'
        elif r[FEATURES[0]]<0 and r[FEATURES[1]]<0 and vol.loc[cluster]>population_vol:
            label,short,branch='Nhóm có trung vị thu hẹp nguồn cung, biến động cao','Trung vị thu hẹp','CONTRACTING_VOLATILE'
        else:label,short,branch='Hồ sơ nguồn cung khác biệt','Hồ sơ khác biệt','DISTINCT_PROFILE'
        evidence=dict(median_raw_values={f:float(r[f]) for f in FEATURES},
                      iqr_raw_values={f:float(iqr.loc[cluster,f]) for f in FEATURES},member_count=n,
                      population_share=fraction,commodity_composition=p[p.cluster_id.eq(cluster)].commodity_code.value_counts().sort_index().to_dict(),
                      median_average_volatility=float(vol.loc[cluster]),population_median_average_volatility=population_vol,
                      maximum_cluster_median_average_volatility=float(vol.max()),rule_branch=branch,
                      role='SEMANTIC_DESCRIPTION_ONLY_NOT_MEMBERSHIP_EVIDENCE')
        rows.append(dict(cluster_id=int(cluster),cluster_short_label=short,cluster_display_label=label,
                         cluster_interpretation=label,member_count=n,raw_summary_statistic='MEDIAN',
                         interpretation_evidence=json.dumps(evidence,sort_keys=True),**r.to_dict(),
                         **{'iqr_'+f:float(iqr.loc[cluster,f]) for f in FEATURES}))
    result=pd.DataFrame(rows)
    duplicate=result.cluster_short_label.duplicated(keep=False)
    for i in result.index[duplicate]:
        suffix=' · Nhóm '+str(int(result.loc[i,'cluster_id']))
        result.loc[i,'cluster_short_label']+=suffix;result.loc[i,'cluster_display_label']+=suffix
    result['cluster_interpretation']=result.cluster_display_label
    return result


def correlation_diagnostic(profiles):
    rows=[]
    for method in ['pearson','spearman']:
        correlation=profiles[FEATURES].corr(method=method)
        for a in FEATURES:
            for b in FEATURES:
                rows.append(dict(method=method,feature_x=a,feature_y=b,correlation=correlation.loc[a,b],
                    descriptive_only_x=a=='production_cagr_10y',descriptive_only_y=b=='production_cagr_10y',
                    note='production CAGR descriptive-only: structural production-area-yield relationship'))
    return pd.DataFrame(rows)


def cluster_diagnostics(profiles,z,labels,k):
    """Candidate QA only when no selection; never a published membership table."""
    p=profiles.copy();p['cluster_id']=labels
    p['has_abs_z_gt_3']=(z.abs()>3).any(axis=1)
    for field in z: p['z_'+field]=z[field]
    dist=[];audits=[];composition=[]
    median=profiles[FEATURES].median()
    for cluster,g in p.groupby('cluster_id',sort=True):
        for feature in FEATURES:
            values=g[feature]
            dist.append(dict(k=k,cluster_id=int(cluster),raw_feature=feature,n=len(g),
                             median=values.median(),iqr=values.quantile(.75)-values.quantile(.25),
                             mean=values.mean(),min=values.min(),max=values.max()))
        for commodity in ['COFFEE','PEPPER','RUBBER']:
            n=int(g.commodity_code.eq(commodity).sum())
            composition.append(dict(k=k,cluster_id=int(cluster),commodity_code=commodity,count=n,
                share_within_commodity=n/int(p.commodity_code.eq(commodity).sum()),share_within_cluster=n/len(g),
                cluster_outlier_share=float(g.has_abs_z_gt_3.mean())))
        if len(g)<15:
            for _,row in g.iterrows():
                item=row.to_dict()
                item.update(k=k,reason='CLUSTER_BELOW_15_PROFILES',
                    median_position_json=json.dumps({f:('ABOVE' if row[f]>median[f] else 'BELOW' if row[f]<median[f] else 'EQUAL') for f in FEATURES},sort_keys=True))
                audits.append(item)
    audit_columns=list(p.columns)+['k','reason','median_position_json']
    audit=pd.DataFrame(audits,columns=audit_columns).sort_values(['k','cluster_id','commodity_code','country_m49_code']).reset_index(drop=True)
    return pd.DataFrame(dist),audit,pd.DataFrame(composition)


def sensitivity(profiles,revised_labels):
    """Legacy seven-feature KMeans for QA; label alignment uses maximum overlap."""
    from scipy.optimize import linear_sum_assignment
    from sklearn.metrics.cluster import contingency_matrix
    from .features import standardize
    report={'feasible':True,'quality_gates':{}}
    x,z,names,_=standardize(profiles,report,feature_names=FEATURES)
    metrics,legacy_labels,_=evaluate(x,z)
    rows=[]
    for _,metric in metrics.iterrows():
        k=int(metric.k);legacy=legacy_labels.get(k);revised=revised_labels.get(k)
        if legacy is None: continue
        ari=None;aligned=np.full(len(profiles),-1);changed=[None]*len(profiles)
        if revised is not None:
            matrix=contingency_matrix(revised,legacy)
            a,b=linear_sum_assignment(-matrix)
            mapping=dict(zip(b,a));aligned=np.array([mapping[int(label)] for label in legacy])
            changed=aligned!=revised;ari=float(adjusted_rand_score(revised,legacy))
        for i,p in profiles.iterrows():
            rows.append(dict(**metric.to_dict(),country_m49_code=p.country_m49_code,commodity_code=p.commodity_code,
                legacy_cluster_id=int(legacy[i]),legacy_cluster_aligned=int(aligned[i]) if revised is not None else None,
                revised_candidate_cluster_id=int(revised[i]) if revised is not None else None,
                ari_vs_revised=ari,changed_cluster=changed[i],qa_only=True,
                scope='SAME_K_CANDIDATE_QA_NOT_MODEL_SELECTION'))
    return pd.DataFrame(rows).sort_values(['k','commodity_code','country_m49_code']).reset_index(drop=True)


def vietnam_context(profiles):
    v=profiles[profiles.country_m49_code.eq('704')]
    if len(v)!=3 or v.commodity_code.nunique()!=3: raise ValueError('Vietnam must have three profiles')
    rows=[]
    for c,g in profiles.groupby('commodity_code',sort=True):
        vietnam=g[g.country_m49_code.eq('704')].iloc[0]
        ordered=g.sort_values(['global_production_share_end','production_cagr_10y','country_m49_code'],ascending=[False,False,True])
        peers=ordered[(ordered.cluster_id==vietnam.cluster_id)&~ordered.country_m49_code.eq('704')]
        ranks={country:i+1 for i,country in enumerate(peers.country_m49_code)}
        top=set(ordered.head(10).country_m49_code)
        for _,r in ordered.iterrows():
            country=r.country_m49_code
            if country!='704' and country not in ranks and country not in top: continue
            role='VIETNAM' if country=='704' else 'PEER' if country in ranks else 'TOP_PRODUCER_CONTEXT'
            rows.append(dict(**r.to_dict(),role=role,same_archetype_peer=country in ranks,
                             same_archetype_peer_rank=ranks.get(country),top_10_producer_context=country in top))
    context=pd.DataFrame(rows)
    context['role_sort']=context.role.map({'VIETNAM':0,'PEER':1,'TOP_PRODUCER_CONTEXT':2})
    return context.sort_values(['commodity_code','role_sort','global_production_share_end','production_cagr_10y','country_m49_code'],ascending=[True,True,False,False,True]).drop(columns='role_sort').reset_index(drop=True)


# Descriptive interpretation and supporting comparisons; never select K or membership.
LABEL_CAVEAT = ('Nhãn mô tả trung vị toàn nhóm, không áp dụng cho mọi thành viên; '
                'ý nghĩa nhóm có thể đổi khi mẫu thay đổi.')
BASELINE_PROTOCOL = {
    'baseline': 'Within-commodity production rank, production CAGR rank, and sign of production CAGR / share change (zero is separate).',
    'reason': 'Transparent summaries available without ML; production CAGR is descriptive-only in KMeans.',
    'question': 'Does grouping reveal multiple-feature differences hidden by nearby production/growth ranks, and narrow Vietnam references?',
    'criteria': 'Report adjacent rank pairs in different clusters and their raw six-feature differences; compare within-cluster dispersion and nearest references. This is descriptive evidence, not proof of superiority or external business utility.',
    'large_cluster': 'A cluster containing >=60% is a broad context pool, not a sufficiently selective reference recommendation by itself.',
}
WINDOW_PROTOCOL = {
    'windows': 'Remove first year, then remove last year of official window; nine annual observations, eight growth intervals.',
    'method': 'Recompute raw features with original valid direct-country annual denominators. Keep official population intersection across both windows. Freeze official scaling, K and centroids; assign to closest official centroid.',
    'measures': 'Endpoint sensitivity of country metrics, frozen assignments and reference rankings; no model selection, refit, or new membership validity claim.',
    'population': 'Report eligible counts before intersection and official excluded count; comparison is on identical country-commodity keys.',
}


def country_observation(row):
    """Every country statement comes exclusively from that country's raw values."""
    def growth(field, label):
        value=float(row[field])*100
        direction='tăng' if value>0 else 'giảm' if value<0 else 'không đổi'
        return f'{label} {direction} {abs(value):.2f}%/năm'
    change=float(row.global_production_share_change_pp_10y)*100
    direction='tăng' if change>0 else 'giảm' if change<0 else 'không đổi'
    return ('; '.join(growth(f,label) for f,label in zip(FEATURES[:3],['Sản lượng','diện tích','năng suất']))
            + f'; tỷ trọng trong sản lượng toàn cầu cuối kỳ {row.global_production_share_end*100:.2f}%, '
            + f'{direction} {abs(change):.2f} điểm phần trăm.')


def scaled_coordinates(profiles):
    names=[f for f in MODEL_FEATURES if 'scaled_'+f in profiles]
    if not names:
        # Synthetic fixtures may lack saved coordinates; use the official preprocessing.
        from .features import standardize
        x,_,_,_=standardize(profiles,{'feasible':True,'quality_gates':{}})
        return x
    return profiles[['scaled_'+f for f in names]].to_numpy(float)


def reference_context(profiles):
    """Two nearest same-group profiles in official Euclidean coordinates + largest producer.

    Ranking is within commodity; M49 breaks exact ties. Largest producer may also
    be a peer, but is selected for size, not claimed to be a nearest neighbour.
    """
    p=profiles.reset_index(drop=True).copy();x=scaled_coordinates(p);rows=[]
    for c,g in p.groupby('commodity_code',sort=True):
        v=g[g.country_m49_code.eq('704')].iloc[0]
        candidates=g[~g.country_m49_code.eq('704')].copy()
        candidates['distance_to_vietnam']=np.linalg.norm(x[candidates.index]-x[v.name],axis=1)
        same=candidates[candidates.cluster_id.eq(v.cluster_id)].sort_values(['distance_to_vietnam','country_m49_code']).head(2)
        chosen=set(same.country_m49_code)
        for rank,(_,r) in enumerate(same.iterrows(),1):
            rows.append(dict(**r.to_dict(),reference_role='SAME_GROUP_NEAREST',reference_rank=rank,
                             selection_reason='Cùng nhóm, gần nhất theo khoảng cách Euclid trên sáu đặc trưng đã chuẩn hóa chính thức'))
        top=candidates[~candidates.country_m49_code.isin(chosen)].sort_values(['production_tonnes_end','country_m49_code'],ascending=[False,True]).head(1)
        for _,r in top.iterrows():
            rows.append(dict(**r.to_dict(),reference_role='LARGE_PRODUCER_CONTEXT',reference_rank=3,
                             selection_reason='Nhà sản xuất lớn nhất còn lại; bối cảnh quy mô, không khẳng định gần nhất đa biến'))
    return pd.DataFrame(rows)


def vietnam_insights(profiles):
    refs=reference_context(profiles);rows=[]
    for c,g in profiles.groupby('commodity_code',sort=True):
        v=g[g.country_m49_code.eq('704')].iloc[0]
        same=g[g.cluster_id.eq(v.cluster_id)]
        med=same[FEATURES].median()
        text=country_observation(v)
        text+= (f' So với trung vị cùng nhóm trong {c} (n={len(same)}, gồm Việt Nam): '
                f'CAGR sản lượng chênh {(v.production_cagr_10y-med.production_cagr_10y)*100:+.2f} điểm phần trăm/năm; '
                f'diện tích {(v.area_harvested_cagr_10y-med.area_harvested_cagr_10y)*100:+.2f}; '
                f'năng suất {(v.yield_cagr_10y-med.yield_cagr_10y)*100:+.2f}.')
        watch=('Theo dõi diễn biến năng suất so với diện tích.' if c=='COFFEE' else
               'Theo dõi tăng sản lượng tương đối với tổng sản lượng toàn cầu và diễn biến diện tích/năng suất.' if c=='PEPPER' else
               'Theo dõi sự khác biệt tăng trưởng giữa Việt Nam và các nước tham chiếu.')
        for _,r in refs[refs.commodity_code.eq(c)].iterrows():
            text+= (f' {r.country_name}: sản lượng {r.production_cagr_10y*100:+.2f}%/năm, '
                    f'diện tích {r.area_harvested_cagr_10y*100:+.2f}%, năng suất {r.yield_cagr_10y*100:+.2f}%, '
                    f'tỷ trọng {r.global_production_share_end*100:.2f}%, đổi {r.global_production_share_change_pp_10y*100:+.2f} điểm phần trăm.')
        rows.append(dict(commodity_code=c,country_observation=country_observation(v),vietnam_insight=text,
                         follow_up=watch,group_commodity_n=len(same),**{'group_commodity_median_'+f:med[f] for f in FEATURES}))
    return pd.DataFrame(rows)


def baseline_comparison(profiles):
    p=profiles.copy()
    p['production_rank']=p.groupby('commodity_code').production_tonnes_end.rank(method='min',ascending=False)
    p['growth_rank']=p.groupby('commodity_code').production_cagr_10y.rank(method='min',ascending=False)
    p['growth_sign']=np.sign(p.production_cagr_10y).astype(int)
    p['share_change_sign']=np.sign(p.global_production_share_change_pp_10y).astype(int)
    examples=[]
    for c,g in p.groupby('commodity_code',sort=True):
        for field in ['production_tonnes_end','production_cagr_10y']:
            ordered=g.sort_values([field,'country_m49_code'],ascending=[False,True])
            for i in range(len(ordered)-1):
                a,b=ordered.iloc[i],ordered.iloc[i+1]
                if a.cluster_id==b.cluster_id:continue
                row=dict(commodity_code=c,ranking_feature=field,country_a=a.country_name,country_b=b.country_name,
                         value_a=a[field],value_b=b[field],cluster_a=a.cluster_id,cluster_b=b.cluster_id,
                         audit_a=a.get('audit_status','UNAVAILABLE'),audit_b=b.get('audit_status','UNAVAILABLE'))
                row.update({'difference_'+f:float(a[f]-b[f]) for f in FEATURES})
                examples.append(row)
    dispersion=p.groupby(['commodity_code','cluster_id'])[FEATURES].agg(['min','median','max'])
    dispersion.columns=['_'.join(col) for col in dispersion.columns]
    pair_columns=['commodity_code','ranking_feature','country_a','country_b','value_a','value_b','cluster_a','cluster_b','audit_a','audit_b']+['difference_'+f for f in FEATURES]
    return p,pd.DataFrame(examples,columns=pair_columns),dispersion.reset_index()


def window_sensitivity(annual,profiles,manifest):
    """Frozen-model QA; source rows are copied and never mutated."""
    p=profiles.reset_index(drop=True);start=int(p.window_start_year.iloc[0]);end=int(p.window_end_year.iloc[0])
    numeric=annual.copy()
    for m in MEASURES:numeric[m]=pd.to_numeric(numeric[m],errors='coerce')
    valid=numeric[numeric.country_type.eq('COUNTRY') & np.isfinite(numeric[MEASURES]).all(axis=1) & numeric[MEASURES].gt(0).all(axis=1)]
    totals=valid.groupby(['commodity_code','calendar_year']).production_tonnes.sum()
    windows={};counts={}
    for lo,hi in [(start+1,end),(start,end-1)]:
        records=[]
        for (country,c),g in valid[valid.calendar_year.between(lo,hi)].groupby(['country_m49_code','commodity_code']):
            g=g.sort_values('calendar_year')
            if g.calendar_year.tolist()!=list(range(lo,hi+1)):continue
            row=dict(country_m49_code=country,country_name=g.country_name.iloc[0],commodity_code=c,
                     window_start_year=lo,window_end_year=hi,production_tonnes_end=g.production_tonnes.iloc[-1])
            for m,f in zip(MEASURES,FEATURES[:3]):row[f]=(g[m].iloc[-1]/g[m].iloc[0])**(1/(hi-lo))-1
            for m,f in [(MEASURES[0],FEATURES[3]),(MEASURES[2],FEATURES[4])]:row[f]=np.std(np.diff(np.log(g[m])),ddof=1)
            row[FEATURES[5]]=g.production_tonnes.iloc[-1]/totals.loc[c,hi]
            row[FEATURES[6]]=row[FEATURES[5]]-g.production_tonnes.iloc[0]/totals.loc[c,lo]
            records.append(row)
        w=pd.DataFrame(records);windows[f'{lo}–{hi}']=w;counts[f'{lo}–{hi}']=len(w)
    keys=['commodity_code','country_m49_code'];common=set(map(tuple,p[keys].to_numpy()))
    for w in windows.values():common &= set(map(tuple,w[keys].to_numpy()))
    names=manifest['clustering_features'];sc=manifest['scaler']
    official_x=p[['scaled_'+f for f in names]].to_numpy()
    clusters=sorted(p.cluster_id.unique());centers=np.array([official_x[p.cluster_id.eq(k)].mean(axis=0) for k in clusters])
    base=p.set_index(keys);rows=[]
    official_refs=reference_context(p)
    for window,w in windows.items():
        w=w[[tuple(k) in common for k in w[keys].to_numpy()]].reset_index(drop=True)
        z=np.array([[(r[f]-sc['within_commodity'][r.commodity_code]['mean'][f])/sc['within_commodity'][r.commodity_code]['sample_std'][f] for f in names] for _,r in w.iterrows()])
        x=(z-np.array(sc['mean']))/np.array(sc['scale'])
        w['cluster_id']=np.array(clusters)[np.linalg.norm(x[:,None,:]-centers[None,:,:],axis=2).argmin(axis=1)]
        for i,f in enumerate(names):w['scaled_'+f]=x[:,i]
        refs=reference_context(w) if w.country_m49_code.eq('704').sum()==3 else pd.DataFrame()
        for _,r in w.iterrows():
            old=base.loc[(r.commodity_code,r.country_m49_code)]
            row=dict(window=window,**r.to_dict(),official_cluster_id=int(old.cluster_id),assignment_changed=bool(r.cluster_id!=old.cluster_id))
            row.update({'delta_'+f:r[f]-old[f] for f in FEATURES})
            if r.country_m49_code=='704':
                a=set(official_refs[official_refs.commodity_code.eq(r.commodity_code)].country_m49_code)
                b=set(refs[refs.commodity_code.eq(r.commodity_code)].country_m49_code) if len(refs) else set()
                row['reference_overlap_count']=len(a&b)
                row['reference_countries']='; '.join(refs.loc[refs.commodity_code.eq(r.commodity_code),'country_name']) if len(refs) else ''
            rows.append(row)
    return pd.DataFrame(rows),dict(eligible_before_intersection=counts,official_population=len(p),common_population=len(common),official_excluded=len(p)-len(common),protocol=WINDOW_PROTOCOL)
