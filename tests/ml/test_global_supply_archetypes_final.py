"""Final locked protocol: source DQ, membership, semantics are separate."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from tests.ml.test_global_supply_archetypes import fixture,labelled
from ml.models.global_supply_archetypes.features import FEATURES,MODEL_FEATURES,build_profiles,standardize
from ml.models.global_supply_archetypes.clustering import interpret,select_k

class FinalValidationTests(unittest.TestCase):
    def test_coherence_mismatch_is_limitation_not_violation(self):
        from ml.models.global_supply_archetypes.validity import audit_source_profile
        g=fixture().query("country_m49_code=='704' and commodity_code=='PEPPER'").copy()
        g['yield_kg_ha']=g.production_tonnes*1000/g.area_harvested_ha
        self.assertEqual(audit_source_profile(g)['audit_status'],'COHERENT')
        g.loc[g.index[:2],'yield_kg_ha']*=10
        self.assertEqual(audit_source_profile(g)['audit_status'],'MEASURE_COHERENCE_LIMITATION')
        self.assertEqual(audit_source_profile(pd.concat([g,g.iloc[:1]]))['audit_status'],'SOURCE_CONTRACT_VIOLATION')
        g.loc[g.index[0],'area_harvested_ha']=0
        self.assertEqual(audit_source_profile(g)['audit_status'],'SOURCE_CONTRACT_VIOLATION')

    def test_saint_lucia_fixed_gold_regression(self):
        from ml.models.global_supply_archetypes.validity import audit_source_profile
        from ml.models.global_supply_archetypes.input import load_input
        path=Path('ml/data/global_supply_archetypes/gold-b95b6bbe91e8119b1ce2f348')
        if not path.exists():self.skipTest('Pinned Gold export unavailable; live regression requires this batch')
        f,_=load_input(path);g=f[f.country_m49_code.eq('662')&f.commodity_code.eq('PEPPER')&f.calendar_year.between(2015,2024)]
        a=audit_source_profile(g)
        self.assertEqual(a['yield_identity_passing_years'],8)
        self.assertEqual(a['audit_status'],'MEASURE_COHERENCE_LIMITATION')

    def test_lineage_contradiction_is_violation(self):
        from ml.models.global_supply_archetypes.validity import audit_source_profile
        g=fixture().query("country_m49_code=='704' and commodity_code=='COFFEE'")
        evidence=[dict(calendar_year=int(r.calendar_year),observation_set_id='WRONG',observation_id='id',silver_snapshot_id=1,record_source_code=r.record_source_code) for _,r in g.iterrows()]
        self.assertEqual(audit_source_profile(g,source_evidence=evidence,require_lineage=True)['audit_status'],'SOURCE_CONTRACT_VIOLATION')

    def test_bootstrap_190_threshold_and_failure_reason(self):
        from ml.models.global_supply_archetypes.validity import bootstrap_passes,match_clusters
        self.assertTrue(bootstrap_passes(190,.6,.45));self.assertFalse(bootstrap_passes(189,.9,.9))
        rows=match_clusters([0,0],[5,5],reference_ids=[0,1])
        absent=rows[1];self.assertFalse(absent['exists']);self.assertEqual(absent['matching_failure_reason'],'REFERENCE_ABSENT_FROM_SAMPLE')
        # Sorted ID tie-break must preserve the maximum total Jaccard objective.
        tied=match_clusters([0,0,1,1],[8,9,8,9])
        self.assertEqual([r['matched_cluster_id'] for r in tied],[8,9])
        permuted=match_clusters([3,3,4,4],[1,2,1,2])
        self.assertEqual([r['jaccard'] for r in tied],[r['jaccard'] for r in permuted])

    def test_membership_only_jackknife_thresholds(self):
        from ml.models.global_supply_archetypes.validity import jackknife_passes
        self.assertTrue(jackknife_passes(.95,.60,.05,.10))
        for args in [(.949,.9,0,0),(1,.599,0,0),(1,.9,.051,0),(1,.9,0,.101)]:self.assertFalse(jackknife_passes(*args))

    def test_jackknife_refits_both_scalers_and_logs_metrics(self):
        from ml.models.global_supply_archetypes.validity import jackknife_audit
        from ml.models.global_supply_archetypes.clustering import CONFIG
        from sklearn.cluster import KMeans
        from threadpoolctl import threadpool_limits
        p,_,r=build_profiles(fixture());x,z,_,_=standardize(p,r)
        with threadpool_limits(limits=1):labels=KMeans(n_clusters=2,**CONFIG).fit_predict(x)
        # Full nested ARI is expensive; this test spies on the per-sample evaluation boundary.
        def evaluate(sample_x,sample_z,k):
            with threadpool_limits(limits=1):ll=KMeans(n_clusters=k,**CONFIG).fit_predict(sample_x)
            return ll,dict(silhouette_score=.5,bootstrap_ari_median=.8,bootstrap_ari_p25=.7,bootstrap_valid_runs=200,minimum_cluster_size=10,maximum_cluster_share=.7,base_viable=True,inertia=1.,davies_bouldin_score=1.,calinski_harabasz_score=1.,reason='')
        with patch('ml.models.global_supply_archetypes.validity.evaluate_fixed_k',side_effect=evaluate),patch('ml.models.global_supply_archetypes.validity.standardize',wraps=standardize) as scaler:
            a=jackknife_audit(p,x,z,labels,2)
        self.assertEqual(scaler.call_count,len(p))
        rows=a['cluster_jackknife_influence.csv'];self.assertEqual(len(rows),2*len(p))
        self.assertTrue({'scaler_refit','scaler_scale_json','member_count','bootstrap_ari_median','base_viable','matching_failure_reason'}<=set(rows))
        self.assertTrue(rows.scaler_refit.all())

    def test_semantics_do_not_affect_selection(self):
        from ml.models.global_supply_archetypes.validity import finalize_candidates
        base=pd.DataFrame([dict(k=3,viability_status='VIABLE',reason='',silhouette_score=.5)])
        e={3:dict(source_pass=True,bootstrap_pass=True,jackknife_pass=True,label_branch_retention=0.,direction_changed=True)}
        self.assertEqual(select_k(finalize_candidates(base,e)),3)
        e[3]['jackknife_pass']=False;self.assertIsNone(select_k(finalize_candidates(base,e)))

    def test_median_label_rules_and_evidence(self):
        p,_,_=build_profiles(fixture());p['cluster_id']=np.repeat([0,1,2],[24,6,6]);p[FEATURES]=0.
        p.loc[p.cluster_id.eq(1),FEATURES[0:2]]=.02;p.loc[p.cluster_id.eq(1),FEATURES[6]]=.01
        p.loc[p.cluster_id.eq(2),FEATURES[:2]]=-.02;p.loc[p.cluster_id.eq(2),FEATURES[3:5]]=.8
        c=interpret(p,p[MODEL_FEATURES])
        self.assertEqual(c.cluster_display_label.tolist(),['Nhóm phổ biến · trung vị tăng trưởng thấp','Nhóm có trung vị mở rộng diện tích và tăng tỷ trọng sản lượng','Nhóm có trung vị thu hẹp nguồn cung, biến động cao'])
        for e in c.interpretation_evidence.map(json.loads):self.assertTrue({'median_raw_values','iqr_raw_values','member_count','rule_branch'}<=set(e))
        p.loc[p.cluster_id.eq(0),FEATURES[0]]=.015
        self.assertNotIn('Nhóm phổ biến · trung vị tăng trưởng thấp',interpret(p,p[MODEL_FEATURES]).cluster_display_label.tolist())

    def test_source_violation_fails_entire_run_without_fit(self):
        from ml.models.global_supply_archetypes.train import run,verify_run
        from ml.models.global_supply_archetypes.input import sha
        f=fixture();f=pd.concat([f,f.iloc[:1]],ignore_index=True)
        lineage=dict(gold_batch_id='gold-test',input_sha256=sha(f.to_csv(index=False).encode()),gold_pointer_generation=1,gold_output_snapshots={'t':1})
        with tempfile.TemporaryDirectory() as d,patch('ml.models.global_supply_archetypes.train.evaluate',side_effect=AssertionError('must not fit')):
            result=run(f,lineage,d);self.assertEqual(verify_run(result)['run_status'],'DATA_QUALITY_FAILED');self.assertFalse((result/'country_commodity_profiles.csv').exists())

    def test_dashboard_medians_all_cards_invalid_filter(self):
        from scripts.metabase_global_supply_archetypes import cards,commodity_parameter
        p,_,_=build_profiles(fixture());p['cluster_id']=0;p=labelled(p)
        specs=cards(dict(run_status='SUCCESS',selected_k=3),p,pd.DataFrame())
        self.assertEqual(specs[3]['name'],'Trung vị hồ sơ các quốc gia thuộc nhóm trong mặt hàng đang xem')
        self.assertEqual(len(specs),6)
        self.assertNotIn('Bằng chứng nhãn',specs[4]['sql'])
        self.assertIn('có thể đổi khi thay đổi thành viên',specs[5]['sql'])
        for s in specs:self.assertIn('WHERE "Mặt hàng" = {{commodity}}',s['sql'])
        self.assertIn('Trung vị nhóm',specs[1]['sql']);self.assertIn('Độ nhất quán các measure',specs[1]['sql'])
        self.assertEqual(commodity_parameter()['values_source_config']['values'],[['Cà phê'],['Hồ tiêu'],['Cao su']])

    def test_protocol_separates_semantics_and_membership(self):
        p=json.loads(Path('ml/models/global_supply_archetypes/protocol.json').read_text())
        self.assertEqual(p['cluster_bootstrap']['minimum_valid_runs'],190)
        self.assertNotIn('primary_label_branch_retention',p['cluster_bootstrap'])
        self.assertEqual(p['jackknife']['scaler'],'refit within-commodity z and StandardScaler on each leave-one-out population')
        self.assertEqual(p['model_features'],MODEL_FEATURES)

    def test_fixed_gold_base_and_median_regression(self):
        from ml.models.global_supply_archetypes.input import load_input
        from ml.models.global_supply_archetypes.clustering import evaluate
        from ml.models.global_supply_archetypes.validity import finalize_candidates
        path=Path('ml/data/global_supply_archetypes/gold-b95b6bbe91e8119b1ce2f348')
        if not path.exists():self.skipTest('Pinned Gold export unavailable')
        f,_=load_input(path);p,_,r=build_profiles(f);x,z,_,_=standardize(p,r);m,labels,_=evaluate(x,z)
        self.assertEqual(len(p),149)
        for k in [2,4]:self.assertEqual(m.set_index('k').loc[k,'viability_status'],'NOT_VIABLE')
        self.assertEqual(m.set_index('k').loc[3,'viability_status'],'VIABLE')
        p['cluster_id']=labels[3];summary=interpret(p,z)
        expected={15:'Nhóm có trung vị mở rộng diện tích và tăng tỷ trọng sản lượng',18:'Nhóm có trung vị thu hẹp nguồn cung, biến động cao',116:'Nhóm phổ biến · trung vị tăng trưởng thấp'}
        self.assertEqual(dict(zip(summary.member_count,summary.cluster_display_label)),expected)
        self.assertIsNone(select_k(finalize_candidates(m,{3:dict(source_pass=True,bootstrap_pass=True,jackknife_pass=False)})))

    def test_notebook_cells_execute_success_and_failure_fixtures(self):
        import contextlib,io,os
        from ml.models.global_supply_archetypes.train import run
        from ml.models.global_supply_archetypes.input import sha
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        nb=json.loads(Path('ml/models/global_supply_archetypes/global_supply_archetypes_analysis.ipynb').read_text())
        f=fixture();f['yield_kg_ha']=f.production_tonnes*1000/f.area_harvested_ha
        diag=pd.DataFrame([dict(k=3,profile_index=i,cluster_id=i//12,silhouette=.5) for i in range(36)])
        base=pd.DataFrame([dict(k=3,inertia=1.,silhouette_score=.5,viability_status='VIABLE',reason='')])
        summary=pd.DataFrame([dict(k=3,cluster_id=c,passed=True,valid_runs=200,jaccard_median=1.,jaccard_p25=1.,label_branch_retention=.5,direction_changed=True) for c in range(3)])
        boot=pd.DataFrame([dict(k=3,cluster_id=c,run_id=0,exists=True,matching_verified_optimal=True,matching_failure_reason='',jaccard=1.) for c in range(3)])
        jack=pd.DataFrame([dict(k=3,cluster_id=c,scaler_refit=True,jaccard=1.) for c in range(3)])
        artifacts={'cluster_bootstrap_stability.csv':boot,'cluster_bootstrap_stability_summary.csv':summary,
                   'cluster_jackknife_influence.csv':jack,'cluster_jackknife_summary.csv':summary,
                   'influential_profile_audit.csv':pd.DataFrame({'k':[3],'base_viable':[True]})}
        with tempfile.TemporaryDirectory() as d:
            for success in [True,False]:
                data=f if success else f.iloc[1:]
                lineage=dict(gold_batch_id='gold-fixture-'+str(success).lower(),gold_pointer_generation=1,gold_output_snapshots={'fixture':1},input_sha256=sha(data.to_csv(index=False).encode()))
                with patch('ml.models.global_supply_archetypes.train.evaluate',return_value=(base,{3:np.repeat([0,1,2],12)},diag)),patch('ml.models.global_supply_archetypes.validity.stability_audits',return_value=artifacts),patch('ml.models.global_supply_archetypes.train.sensitivity',return_value=pd.DataFrame(columns=['k','ari_vs_revised','changed_cluster'])):
                    result=run(data,lineage,d)
                namespace={};executed=0;before=(result/'completion.json').read_bytes()
                with patch.dict(os.environ,{'GLOBAL_SUPPLY_ARCHETYPES_RUN_DIR':str(result)}),contextlib.redirect_stdout(io.StringIO()),patch.object(plt,'show',side_effect=lambda:plt.close('all')):
                    for cell in nb['cells']:
                        if cell['cell_type']=='code':exec(compile(''.join(cell['source']),'notebook_fixture','exec'),namespace);executed+=1
                self.assertEqual(executed,13);self.assertEqual(namespace['success'],success)
                self.assertEqual((result/'completion.json').read_bytes(),before)
