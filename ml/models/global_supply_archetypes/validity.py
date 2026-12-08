"""Independent source-contract, membership and semantic-uncertainty audits."""
import itertools
import json
import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment
from sklearn.cluster import KMeans
from threadpoolctl import threadpool_limits
from .features import FEATURES,MEASURES,MODEL_FEATURES,standardize
from .input import SOURCE_MAP
from .clustering import CONFIG,interpret,evaluate_fixed_k


def audit_source_profile(annual,source_evidence=None,require_lineage=False,contract_evidence=None):
    g=annual.sort_values('calendar_year').copy();numeric=g[MEASURES].apply(pd.to_numeric,errors='coerce')
    years=g.calendar_year.astype(int).tolist();reasons=[]
    valid=(len(g)==10 and len(set(years))==10 and years==list(range(min(years),max(years)+1))
           and g.country_type.eq('COUNTRY').all() and g.country_m49_code.astype(str).str.fullmatch(r'\d{3}').all()
           and g.country_m49_code.nunique()==1 and g.commodity_code.nunique()==1
           and g.record_source_code.eq(g.commodity_code.map(SOURCE_MAP)).all()
           and np.isfinite(numeric).all().all() and numeric.gt(0).all().all())
    if not valid:reasons.append('INVALID_ANNUAL_GRAIN_ENTITY_OR_VALUE')
    evidence=source_evidence or []
    if require_lineage:
        for _,r in g.iterrows():
            matched=[v for v in evidence if int(v['calendar_year'])==int(r.calendar_year)]
            if not matched:reasons.append('MISSING_SOURCE_ROW_LINEAGE');continue
            if any(v.get('observation_set_id')!=r.observation_set_id or v.get('record_source_code')!=r.record_source_code
                   or not v.get('observation_id') or v.get('silver_snapshot_id') is None for v in matched):
                reasons.append('SOURCE_LINEAGE_CONTRADICTION')
    contract=contract_evidence or {}
    if contract.get('contract_reference') and contract.get('unit_mismatch_proven') is True:reasons.append('PROVEN_UNIT_CONTRACT_MISMATCH')
    with np.errstate(divide='ignore',invalid='ignore'):
        implied=numeric.production_tonnes*1000/numeric.area_harvested_ha
        difference=(implied-numeric.yield_kg_ha).abs()/numeric.yield_kg_ha.abs().clip(lower=1)
    count=int(difference.le(.05).sum())
    if reasons:status='SOURCE_CONTRACT_VIOLATION'
    elif count>=9:status='COHERENT';reasons=['YIELD_COHERENCE_AT_LEAST_9_OF_10']
    else:status='MEASURE_COHERENCE_LIMITATION';reasons=['ARITHMETIC_MISMATCH_WITHOUT_PROVEN_SOURCE_CONTRACT_VIOLATION;GOLD_YIELD_RETAINED']
    def finite(value):return float(value) if np.isfinite(value) else None
    values=[];growth=[]
    for i,(_,r) in enumerate(g.iterrows()):
        ok=r.country_type=='COUNTRY' and np.isfinite(numeric.iloc[i]).all() and numeric.iloc[i].gt(0).all()
        values.append(dict(year=int(r.calendar_year),**{m:finite(numeric.iloc[i][m]) for m in MEASURES},
            dq_status=r.get('status','RETAINED' if ok else 'INVALID_ANNUAL_ROW'),
            implied_yield_kg_ha=finite(implied.iloc[i]),relative_yield_difference=finite(difference.iloc[i]),
            observation_set_id=r.observation_set_id,record_source_code=r.record_source_code))
        if i and ok:
            for m in MEASURES:
                if numeric.iloc[i-1][m]>0:
                    value=float(np.log(numeric.iloc[i][m]/numeric.iloc[i-1][m]));growth.append((abs(value),int(r.calendar_year),m,value))
    largest=max(growth,key=lambda a:(a[0],-a[1],a[2])) if growth else (None,None,None,None)
    return dict(audit_status=status,audit_reason=';'.join(sorted(set(reasons))),
        annual_rows_json=json.dumps(values,sort_keys=True,allow_nan=False),yield_identity_passing_years=count,
        years_above_relative_tolerance=int(difference.gt(.05).sum()),largest_annual_log_growth=largest[3],
        largest_growth_year=largest[1],largest_growth_measure=largest[2],source_lineage_available=bool(evidence),
        source_row_lineage_json=json.dumps(evidence,sort_keys=True),contract_evidence_json=json.dumps(contract,sort_keys=True))


def yield_coherence_audit(profiles,annual,lineage,source_rows=None):
    rows=[];details=(source_rows or {}).get('rows',[])
    require=lineage.get('gold_candidate_namespace','').startswith('gold_candidate_')
    for _,p in profiles.iterrows():
        g=annual[annual.country_m49_code.eq(p.country_m49_code)&annual.commodity_code.eq(p.commodity_code)&annual.calendar_year.between(p.window_start_year,p.window_end_year)]
        matched=[r for r in details if r['country_m49_code']==p.country_m49_code and r['commodity_code']==p.commodity_code and int(r['calendar_year']) in g.calendar_year.tolist()]
        row=p[['country_m49_code','country_name','commodity_code','window_start_year','window_end_year']+FEATURES].to_dict()
        row.update(**audit_source_profile(g,matched,require_lineage=require),gold_batch_id=lineage['gold_batch_id'],
                   gold_snapshots_json=json.dumps(lineage['gold_output_snapshots'],sort_keys=True),
                   observation_sets_json=json.dumps(sorted(g.observation_set_id.unique().tolist())))
        rows.append(row)
    return pd.DataFrame(rows,columns=None if rows else ['country_m49_code','country_name','commodity_code','audit_status','audit_reason','annual_rows_json'])


def outlier_audit(profiles,z,labels):
    rows=[]
    for k,assignment in sorted(labels.items()):
        for i,p in profiles.iterrows():
            for f in z:
                if abs(z.loc[i,f])>3:
                    rows.append(dict(k=k,cluster_id=int(assignment[i]),country_m49_code=p.country_m49_code,
                        country_name=p.country_name,commodity_code=p.commodity_code,feature=f,raw_value=float(p[f]),
                        within_commodity_z=float(z.loc[i,f]),has_abs_z_gt_3=True,role='AUDIT_FLAG_NOT_REJECTION'))
    return pd.DataFrame(rows,columns=['k','cluster_id','country_m49_code','country_name','commodity_code','feature','raw_value','within_commodity_z','has_abs_z_gt_3','role'])


def match_clusters(reference,candidate,objective='jaccard',reference_ids=None):
    """Hungarian optimum with lexicographic tie-breaking verified against it.

    k<=4 permits enumeration of only objective-optimal assignments for an exact,
    deterministic tie-break without perturbing the membership objective.
    """
    a=np.asarray(reference);b=np.asarray(candidate)
    aa=sorted(np.unique(a) if reference_ids is None else reference_ids);bb=sorted(np.unique(b))
    overlap=np.array([[np.sum((a==i)&(b==j)) for j in bb] for i in aa],dtype=float)
    union=np.array([[np.sum((a==i)|(b==j)) for j in bb] for i in aa],dtype=float)
    jac=np.divide(overlap,union,out=np.zeros_like(overlap),where=union!=0)
    if objective not in ['jaccard','overlap']:raise ValueError('Unknown matching objective')
    scores=jac if objective=='jaccard' else overlap
    padded=np.zeros((len(aa),max(len(aa),len(bb))));padded[:,:len(bb)]=scores
    ii,jj=linear_sum_assignment(-padded);optimum=float(padded[ii,jj].sum())
    chosen=next(p for p in itertools.permutations(range(padded.shape[1]),len(aa))
                if np.isclose(sum(padded[i,j] for i,j in enumerate(p)),optimum,rtol=0,atol=1e-12))
    rows=[]
    for index,i in enumerate(aa):
        j=chosen[index];present=int(np.sum(a==i));available=j<len(bb)
        count=int(overlap[index,j]) if available else 0
        reason=('REFERENCE_ABSENT_FROM_SAMPLE' if not present else 'NO_CANDIDATE_CLUSTER' if not available
                else 'ZERO_OVERLAP_IN_VERIFIED_GLOBAL_OPTIMUM' if count==0 else '')
        rows.append(dict(cluster_id=int(i),matched_cluster_id=int(bb[j]) if available else -1,
            intersection_size=count,reference_intersection_size=present,jaccard=float(jac[index,j]) if available else 0.,
            exists=bool(present and count>0),matching_failure_reason=reason,matching_verified_optimal=True,
            matching_objective=objective,matching_optimum=optimum,matching_score_matrix_json=json.dumps(scores.tolist())))
    return rows


def semantic_evidence(profiles,z,labels):
    p=profiles.reset_index(drop=True).copy();p['cluster_id']=labels
    description=interpret(p,z.reset_index(drop=True));means=p.groupby('cluster_id')[FEATURES].mean()
    means['average_volatility']=means[FEATURES[3:5]].mean(axis=1);fields=FEATURES[:3]+[FEATURES[5],'average_volatility']
    return {int(r.cluster_id):dict(branch=json.loads(r.interpretation_evidence)['rule_branch'],
        direction={f:dict(sign=int(np.sign(means.loc[r.cluster_id,f])),rank=int(means[f].rank(ascending=False,method='min').loc[r.cluster_id])) for f in fields},
        interpretation_evidence=r.interpretation_evidence) for _,r in description.iterrows()}


def matched_branch_rate(rows):
    return float(rows.loc[rows.exists,'label_branch_retained'].mean()) if rows.exists.any() else 0.


def bootstrap_passes(valid_runs,median,p25):return valid_runs>=190 and median>=.60 and p25>=.45

def jackknife_passes(existence,median,below_minimum_rate,failure_rate):
    return existence>=.95 and median>=.60 and below_minimum_rate<=.05 and failure_rate<=.10


def add_semantics(rows,reference,descriptions):
    for r in rows:
        e=descriptions.get(r['matched_cluster_id']);ref=reference[r['cluster_id']]
        r.update(primary_label_branch=e['branch'] if e else None,reference_label_branch=ref['branch'],
            label_branch_retained=bool(e and e['branch']==ref['branch']),
            direction_changed=bool(not e or e['direction']!=ref['direction']),
            raw_centroid_direction_json=json.dumps(e['direction'] if e else None,sort_keys=True),
            semantic_role='UNCERTAINTY_ONLY_NOT_MEMBERSHIP_GATE')
    return rows


def bootstrap_audit(profiles,x,z,reference,k,bootstrap_runs=200):
    rng=np.random.default_rng(42);ref=semantic_evidence(profiles,z,reference);rows=[]
    with threadpool_limits(limits=1):
        for run_id in range(bootstrap_runs):
            sample=rng.choice(len(x),size=int(np.floor(.8*len(x))),replace=False)
            labels=KMeans(n_clusters=k,**CONFIG).fit_predict(x[sample])
            matched=match_clusters(reference[sample],labels,reference_ids=sorted(ref))
            add_semantics(matched,ref,semantic_evidence(profiles.iloc[sample],z.iloc[sample],labels))
            for row in matched:row.update(k=k,run_id=run_id,sample_size=len(sample));rows.append(row)
    b=pd.DataFrame(rows);summary=[]
    for c,g in b.groupby('cluster_id',sort=True):
        valid=int(g.exists.sum());median=float(g.jaccard.median());p25=float(g.jaccard.quantile(.25))
        summary.append(dict(k=k,cluster_id=int(c),attempted_runs=len(g),valid_runs=valid,
            matching_failures=int((~g.exists).sum()),jaccard_median=median,jaccard_p25=p25,
            label_branch_retention=matched_branch_rate(g),semantic_uncertainty_only=True,
            passed=len(g)==200 and bootstrap_passes(valid,median,p25)))
    return {'cluster_bootstrap_stability.csv':b,'cluster_bootstrap_stability_summary.csv':pd.DataFrame(summary)}


def jackknife_audit(profiles,x,z,reference,k):
    ref=semantic_evidence(profiles,z,reference);rows=[];influence=[]
    with threadpool_limits(limits=1):
        for removed in range(len(profiles)):
            sample=np.delete(np.arange(len(profiles)),removed);p=profiles.iloc[sample].reset_index(drop=True)
            report={'feasible':True,'quality_gates':{}};sx,sz,names,scaler=standardize(p,report)
            if not report['feasible'] or names!=list(z.columns):
                raise ValueError('Jackknife feature/scaler contract changed; cannot silently continue')
            labels,metric=evaluate_fixed_k(sx,sz,k)
            matched=match_clusters(reference[sample],labels,reference_ids=sorted(ref))
            add_semantics(matched,ref,semantic_evidence(p,sz,labels));removed_p=profiles.iloc[removed]
            for row in matched:
                row.update(k=k,removed_profile_index=removed,removed_country_m49_code=removed_p.country_m49_code,
                    removed_commodity_code=removed_p.commodity_code,member_count=int(np.sum(labels==row['matched_cluster_id'])),
                    scaler_refit=True,scaler_mean_json=json.dumps(scaler.mean_.tolist()),scaler_scale_json=json.dumps(scaler.scale_.tolist()),
                    within_commodity_scaler_json=json.dumps(scaler.within_commodity_stats_,sort_keys=True),**metric)
                rows.append(row)
            influence.append(dict(k=k,removed_profile_index=removed,country_m49_code=removed_p.country_m49_code,
                country_name=removed_p.country_name,commodity_code=removed_p.commodity_code,**metric,
                direction_changed=any(r['direction_changed'] for r in matched),
                label_branch_changed=any(not r['label_branch_retained'] for r in matched),
                minimum_jaccard=min(r['jaccard'] for r in matched),semantic_uncertainty_only=True))
    j=pd.DataFrame(rows);inf=pd.DataFrame(influence);failure=float((~inf.base_viable).mean());summary=[]
    for c,g in j.groupby('cluster_id',sort=True):
        existence=float(g.exists.mean());median=float(g.jaccard.median());below=float(g.member_count.lt(8).mean())
        summary.append(dict(k=k,cluster_id=int(c),runs=len(g),existence_rate=existence,jaccard_median=median,
            below_minimum_member_rate=below,base_viability_failure_rate=failure,
            label_branch_retention=matched_branch_rate(g),direction_changed=bool(g.direction_changed.any()),
            semantic_uncertainty_only=True,passed=jackknife_passes(existence,median,below,failure)))
    return {'cluster_jackknife_influence.csv':j,'cluster_jackknife_summary.csv':pd.DataFrame(summary),'influential_profile_audit.csv':inf}


def stability_audits(profiles,x,z,reference,k,bootstrap_runs=200):
    artifacts=bootstrap_audit(profiles,x,z,reference,k,bootstrap_runs)
    if artifacts['cluster_bootstrap_stability_summary.csv'].passed.all():
        artifacts.update(jackknife_audit(profiles,x,z,reference,k))
    return artifacts


def finalize_candidates(metrics,results):
    m=metrics.copy();m['base_viability_status']=m.viability_status
    for i,r in m.iterrows():
        e=results.get(int(r.k),{});reasons=[str(r.reason)] if pd.notna(r.reason) and r.reason else []
        for key,code in [('source_pass','SOURCE_CONTRACT_VIOLATION'),('bootstrap_pass','CLUSTER_BOOTSTRAP_MEMBERSHIP'),('jackknife_pass','JACKKNIFE_MEMBERSHIP')]:
            value=e.get(key);m.loc[i,key]=value
            if not value:reasons.append(code if value is not None else code+'_NOT_EVALUATED')
        m.loc[i,'minimum_cluster_jaccard_median']=e.get('minimum_cluster_jaccard_median',np.nan)
        m.loc[i,'viability_status']='NOT_VIABLE' if reasons else 'VIABLE';m.loc[i,'reason']=';'.join(reasons)
    return m
