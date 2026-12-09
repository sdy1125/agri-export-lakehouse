"""Local immutable runs. Gold is read-only; failed gates produce no assignments."""
import argparse
import json
import platform
import re
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from .input import HERE, sha, json_bytes, load_input
from .features import build_profiles, standardize, FEATURES, FORMULAS, MODEL_FEATURES
from .clustering import (
    evaluate, select_k, interpret, vietnam_context, correlation_diagnostic,
    cluster_diagnostics, sensitivity, country_observation, BASELINE_PROTOCOL,
    WINDOW_PROTOCOL, reference_context, vietnam_insights, baseline_comparison,
    window_sensitivity,
)


def code_sha():
    paths=sorted(HERE.glob('*.py'))+[HERE/'export_input.sql',HERE.parents[2]/'scripts/metabase_global_supply_archetypes.py']
    return sha(b''.join(p.name.encode()+b'\0'+p.read_bytes()+b'\0' for p in paths if p.is_file()))


def verify_run(directory, require_current=True):
    root=Path(directory)
    completion=json.loads((root/'completion.json').read_text())
    for name,digest in completion['artifact_sha256'].items():
        if Path(name).name!=name or sha((root/name).read_bytes())!=digest: raise ValueError('Artifact hash mismatch: '+name)
    m=json.loads((root/'metrics.json').read_text())
    protocol=sha((HERE/'protocol.json').read_bytes())
    if require_current and (m['protocol_sha256']!=protocol or m['code_sha256']!=code_sha()): raise ValueError('Protocol/code lineage mismatch')
    lineage=json.loads((root/'input_manifest.json').read_text())
    if any(m[k]!=lineage[k] for k in ['gold_batch_id','input_sha256','gold_pointer_generation','gold_output_snapshots']):
        raise ValueError('Input lineage mismatch')
    if root.name!='-'.join(m[k] for k in ['input_sha256','protocol_sha256','code_sha256']) or root.parent.name!=m['gold_batch_id']:
        raise ValueError('Run directory lineage mismatch')
    if (m['run_status']=='SUCCESS')!=(m['selected_k'] in [2,3,4]): raise ValueError('Inconsistent selection status')
    assigned=(root/'country_commodity_profiles.csv').exists()
    if assigned!=(m['run_status']=='SUCCESS'): raise ValueError('Invalid membership publication')
    return m


def run(frame,lineage,output_root=None,source_rows=None):
    batch=lineage['gold_batch_id']
    if lineage.get('gold_candidate_namespace','').startswith('gold_candidate_'):
        if source_rows is None:raise ValueError('Published run requires snapshot-pinned source lineage sidecar')
        for field in ['gold_batch_id','gold_pointer_generation','gold_output_snapshots']:
            if source_rows.get(field)!=lineage[field]:raise ValueError('Source audit lineage mismatch: '+field)
    if not re.fullmatch(r'gold-[a-z0-9_-]+',batch): raise ValueError('Unsafe Gold batch ID')
    for k in ['input_sha256','gold_pointer_generation','gold_output_snapshots']:
        if k not in lineage: raise ValueError('Missing lineage '+k)
    protocol_sha=sha((HERE/'protocol.json').read_bytes()); code=code_sha()
    key='-'.join([lineage['input_sha256'],protocol_sha,code])
    parent=Path(output_root or HERE/'outputs')/batch
    target=parent/key
    if target.exists():
        verify_run(target)
        saved=json.loads((target/'source_row_lineage.json').read_text())
        if saved!=(source_rows or {}): raise ValueError('Source audit lineage changed for immutable run')
        return target
    from .validity import yield_coherence_audit,outlier_audit,stability_audits,finalize_candidates
    contract_failure=None
    try:p,audit,report=build_profiles(frame)
    except ValueError as exc:
        contract_failure=str(exc)
        p=pd.DataFrame(columns=['country_m49_code','country_name','commodity_code','window_start_year','window_end_year']+FEATURES)
        audit=frame.copy();audit['status']='SOURCE_CONTRACT_VIOLATION'
        report=dict(feasible=False,quality_gates={'input_contract':False},window_start_year=None,window_end_year=None,
                    source_rows=len(frame),eligible_profiles=0,eligible_by_commodity={},vietnam_profiles={},
                    source_rows_by_commodity={},row_status_counts={'SOURCE_CONTRACT_VIOLATION':len(frame)},
                    row_status_counts_by_commodity={},profile_exclusions=[],zero_variance_features=[])
    source=yield_coherence_audit(p,audit,lineage,source_rows)
    if source.audit_status.eq('SOURCE_CONTRACT_VIOLATION').any():contract_failure='SOURCE_CONTRACT_VIOLATION_IN_ELIGIBLE_POPULATION'
    report['source_contract_pass']=contract_failure is None
    report['source_contract_failure']=contract_failure
    report['feasible']=report['feasible'] and contract_failure is None
    x=z=scaler=None; names=[]
    if report['feasible']: x,z,names,scaler=standardize(p,report)
    parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent,prefix='.run-') as temp:
        stage=Path(temp)/key; stage.mkdir()
        def js(name,value): (stage/name).write_bytes(json_bytes(value))
        def csv(name,value): value.to_csv(stage/name,index=False,lineterminator='\n')
        js('input_manifest.json',lineage)
        js('source_row_lineage.json',source_rows or {})
        (stage/'protocol.json').write_bytes((HERE/'protocol.json').read_bytes())
        csv('feature_correlation_diagnostic.csv',correlation_diagnostic(p))
        csv('data_quality_audit.csv',audit)
        # Persist feasibility before any fitting, even if later model selection errors.
        js('feasibility_report.json',report)
        status='DATA_QUALITY_FAILED' if contract_failure else 'DATA_INSUFFICIENT'; selected=None; selection=[]
        csv('yield_coherence_audit.csv',source)
        csv('yield_coherence_summary.csv',source.groupby(['commodity_code','audit_status']).size().rename('count').reset_index())
        for name,columns in {
            'outlier_audit.csv':['k','cluster_id','country_m49_code','commodity_code','feature','within_commodity_z'],
            'cluster_bootstrap_stability.csv':['k','cluster_id','run_id','jaccard'],
            'cluster_bootstrap_stability_summary.csv':['k','cluster_id','jaccard_median','label_branch_retention','passed'],
            'cluster_jackknife_influence.csv':['k','cluster_id','removed_profile_index','jaccard'],
            'cluster_jackknife_summary.csv':['k','cluster_id','jaccard_median','label_branch_retention','passed'],
            'influential_profile_audit.csv':['k','country_m49_code','commodity_code','direction_changed'],
            'cluster_distribution_summary.csv':['k','cluster_id','raw_feature','n','median','iqr','mean','min','max','assignment_scope'],
            'cluster_member_audit.csv':['k','cluster_id','country_m49_code','commodity_code','has_abs_z_gt_3','reason','median_position_json','assignment_scope'],
            'cluster_by_commodity_summary.csv':['k','cluster_id','commodity_code','count','share_within_commodity','share_within_cluster','assignment_scope'],
            'sensitivity_legacy_vs_revised.csv':['k','ari_vs_revised','changed_cluster','qa_only']}.items():
            csv(name,pd.DataFrame(columns=columns))
        if report['feasible']:
            for f in names:
                p['z_'+f]=z[f]; p['scaled_'+f]=x[:,names.index(f)]
            csv('eligible_profiles.csv',p)
            m,labels,diagnostic=evaluate(x,z)
            csv('outlier_audit.csv',outlier_audit(p,z,labels))
            results={};stability={}
            schemas={
                'cluster_bootstrap_stability.csv':['k','cluster_id','run_id','jaccard','matching_failure_reason'],
                'cluster_bootstrap_stability_summary.csv':['k','cluster_id','valid_runs','jaccard_median','jaccard_p25','passed'],
                'cluster_jackknife_influence.csv':['k','cluster_id','removed_profile_index','jaccard','member_count','base_viable'],
                'cluster_jackknife_summary.csv':['k','cluster_id','existence_rate','jaccard_median','below_minimum_member_rate','base_viability_failure_rate','passed'],
                'influential_profile_audit.csv':['k','country_m49_code','commodity_code','base_viable']}
            for _,candidate in m.iterrows():
                k=int(candidate.k)
                results[k]=dict(source_pass=True,bootstrap_pass=None,jackknife_pass=None)
                if candidate.viability_status=='VIABLE':
                    artifacts=stability_audits(p,x,z,labels[k],k);stability[k]=artifacts
                    boot=artifacts['cluster_bootstrap_stability_summary.csv']
                    jack=artifacts.get('cluster_jackknife_summary.csv')
                    results[k].update(bootstrap_pass=bool(boot.passed.all()),
                        jackknife_pass=bool(jack.passed.all()) if jack is not None else None,
                        minimum_cluster_jaccard_median=float(boot.jaccard_median.min()))
            for name,columns in schemas.items():
                parts=[a[name] for a in stability.values() if name in a]
                csv(name,pd.concat(parts,ignore_index=True) if parts else pd.DataFrame(columns=columns))
            m=finalize_candidates(m,results)
            csv('model_selection_metrics.csv',m);csv('silhouette_diagnostics.csv',diagnostic)
            selected=select_k(m)
            selection=json.loads(m.to_json(orient='records'))
            status='SUCCESS' if selected is not None else 'DATA_INSUFFICIENT_OR_UNSTABLE'
            # Save diagnostics for each candidate, explicitly distinct from accepted membership.
            distribution=[];members=[];composition=[]
            for k,assignment in sorted(labels.items()):
                d,a,c=cluster_diagnostics(p,z,assignment,k)
                for artifact in [d,a,c]:
                    artifact['assignment_scope']='SELECTED' if k==selected else 'CANDIDATE_QA_NOT_PUBLISHED'
                distribution.append(d);members.append(a);composition.append(c)
            for name,parts in [('cluster_distribution_summary.csv',distribution),('cluster_member_audit.csv',members),('cluster_by_commodity_summary.csv',composition)]:
                csv(name,pd.concat(parts,ignore_index=True) if parts else pd.DataFrame(columns=['k','cluster_id','assignment_scope']))
            # Selection is finalized before legacy QA; QA cannot affect selected_k.
            csv('sensitivity_legacy_vs_revised.csv',sensitivity(p,labels))
            if selected is not None:
                p['cluster_id']=labels[selected]
                centroids=interpret(p,z)
                boot=stability[selected]['cluster_bootstrap_stability_summary.csv'].set_index('cluster_id')
                jack=stability[selected]['cluster_jackknife_summary.csv'].set_index('cluster_id')
                def evidence(row):
                    e=json.loads(row.interpretation_evidence)
                    e['bootstrap_label_branch_rate']=float(boot.loc[row.cluster_id,'label_branch_retention'])
                    e['jackknife_label_branch_rate']=float(jack.loc[row.cluster_id,'label_branch_retention'])
                    e['bootstrap_jaccard_median']=float(boot.loc[row.cluster_id,'jaccard_median'])
                    e['jackknife_jaccard_median']=float(jack.loc[row.cluster_id,'jaccard_median'])
                    return json.dumps(e,sort_keys=True)
                centroids['interpretation_evidence']=centroids.apply(evidence,axis=1)
                audited=source.set_index(['country_m49_code','commodity_code']).audit_status.to_dict()
                p['audit_status']=[audited.get((r.country_m49_code,r.commodity_code),'COHERENT') for _,r in p.iterrows()]
                final=pd.DataFrame(x,columns=['scaled_'+f for f in names]).assign(cluster_id=p.cluster_id).groupby('cluster_id').mean()
                centroids=centroids.merge(final,on='cluster_id')
                p=p.merge(centroids[['cluster_id','cluster_interpretation','cluster_short_label','cluster_display_label','interpretation_evidence']],on='cluster_id',how='left')
                p['country_observation']=p.apply(country_observation,axis=1)
                csv('country_commodity_profiles.csv',p)
                csv('cluster_profile_summary.csv',centroids)
                raw_means=p.groupby('cluster_id')[FEATURES].mean().add_prefix('raw_mean_')
                csv('cluster_centroids.csv',centroids.merge(raw_means,on='cluster_id'))
                csv('cluster_membership_summary.csv',p.groupby(['cluster_id','cluster_interpretation','commodity_code']).size().rename('member_count').reset_index())
                csv('vietnam_competitor_context.csv',vietnam_context(p))
        manifest=dict(formulas=FORMULAS,raw_features=FEATURES,clustering_features=names,
            within_commodity_zscore_features=['z_'+f for f in names],final_scaled_features=['scaled_'+f for f in names],
            descriptive_only_features=['production_cagr_10y'],official_model_features=MODEL_FEATURES,
            metadata_excluded=['production_cagr_10y','country_name','country_m49_code','commodity_code','calendar_year','vietnam_flag'],
            source_batch=batch,time_window=[report['window_start_year'],report['window_end_year']],
            dq_logic=report,source_lineage=lineage,
            standardization='commodity sample std ddof=1, then StandardScaler population variance',
            scaler=None if scaler is None else dict(mean=scaler.mean_.tolist(),scale=scaler.scale_.tolist(),within_commodity=scaler.within_commodity_stats_))
        if selected is not None:
            # Declare comparison before computing outputs; these cannot affect selection.
            js('baseline_protocol.json',BASELINE_PROTOCOL)
            js('window_sensitivity_protocol.json',WINDOW_PROTOCOL)
            csv('vietnam_reference_context.csv',reference_context(p))
            csv('vietnam_insights.csv',vietnam_insights(p))
            baseline,pairs,dispersion=baseline_comparison(p)
            csv('baseline_comparison.csv',baseline)
            csv('baseline_adjacent_pairs.csv',pairs)
            csv('baseline_cluster_dispersion.csv',dispersion)
            windows,window_report=window_sensitivity(frame,p,manifest)
            csv('window_sensitivity.csv',windows)
            js('window_sensitivity_summary.json',window_report)
        js('feature_manifest.json',manifest)
        metrics=dict(**lineage,protocol_sha256=protocol_sha,code_sha256=code,run_status=status,
                     selected_k=selected,model_selection=selection,
                     failure_reason=None if status=='SUCCESS' else ('; '.join(f"k={r['k']}: {r.get('reason','')}" for r in selection) if selection else contract_failure or 'DATA_FEASIBILITY_GATE'),runtime=dict(python=platform.python_version(),numpy=np.__version__,pandas=pd.__version__,sklearn=sklearn.__version__))
        js('metrics.json',metrics)
        js('completion.json',{'artifact_sha256':{p.name:sha(p.read_bytes()) for p in sorted(stage.iterdir())}})
        stage.rename(target)
    verify_run(target)
    return target


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--input-dir',required=True); parser.add_argument('--output-root'); parser.add_argument('--source-lineage')
    args=parser.parse_args(); frame,lineage=load_input(args.input_dir)
    source=json.loads(Path(args.source_lineage).read_text()) if args.source_lineage else None
    path=run(frame,lineage,args.output_root,source); print(path); print(verify_run(path)['run_status'])
