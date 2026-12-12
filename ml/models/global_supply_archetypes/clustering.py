"""Fixed KMeans protocol, 200 subsample ARIs and evidence-based interpretation."""
import json
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import (adjusted_rand_score, silhouette_score, silhouette_samples,
                             davies_bouldin_score, calinski_harabasz_score)
from threadpoolctl import threadpool_limits

from .features import FEATURES

CONFIG=dict(init='k-means++',n_init=50,max_iter=500,random_state=42)


def subsamples(population_size, runs=200):
    """Fixed 80% sampling used by both global ARI and cluster audits."""
    rng = np.random.default_rng(42)
    for _ in range(runs):
        yield rng.choice(population_size, size=int(np.floor(.8 * population_size)),
                         replace=False)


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
        aris=[]
        for sample in subsamples(len(x)):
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
            label,short,branch='Khối nguồn cung phổ biến, tăng trưởng thấp','Khối phổ biến','CORE_LOW_GROWTH'
        elif r[FEATURES[0]]>=.01 and r[FEATURES[1]]>=.01 and r[FEATURES[6]]>0:
            label,short,branch='Mở rộng nguồn cung và tăng thị phần','Mở rộng, tăng thị phần','EXPANDING_GAINING_SHARE'
        elif r[FEATURES[0]]<0 and r[FEATURES[1]]<0 and vol.loc[cluster]>population_vol:
            label,short,branch='Thu hẹp nguồn cung, biến động cao','Thu hẹp, biến động cao','CONTRACTING_VOLATILE'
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
