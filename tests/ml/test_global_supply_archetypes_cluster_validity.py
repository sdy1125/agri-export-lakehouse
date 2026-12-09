"""Locked cluster-validity protocol; tests added before production implementation."""
import json
import unittest
import numpy as np
import pandas as pd
from ml.models.global_supply_archetypes.features import build_profiles,standardize,FEATURES
from ml.models.global_supply_archetypes.clustering import quality_checks,select_k
from tests.ml.test_global_supply_archetypes import fixture

class ClusterValidityTests(unittest.TestCase):
    def test_extreme_flag_is_not_a_gate(self):
        checks,summary=quality_checks(np.repeat([0,1],10),np.full((20,6),4.),.6,[.8]*200)
        self.assertTrue(all(checks.values()))
        self.assertEqual(summary['cluster_outlier_share_max'],1.)
        self.assertNotIn('CLUSTER_OUTLIER_SHARE',checks)

    def test_source_identity_and_limitation_are_deterministic(self):
        from ml.models.global_supply_archetypes.validity import audit_source_profile
        g=fixture().query("country_m49_code == '704' and commodity_code == 'COFFEE'").copy()
        g['yield_kg_ha']=g.production_tonnes*1000/g.area_harvested_ha
        self.assertEqual(audit_source_profile(g)['audit_status'],'COHERENT')
        g['yield_kg_ha']*=10
        a=audit_source_profile(g);self.assertEqual(a['audit_status'],'MEASURE_COHERENCE_LIMITATION')
        self.assertEqual(a,audit_source_profile(g))
        self.assertEqual(audit_source_profile(pd.concat([g,g.iloc[:1]]))['audit_status'],'SOURCE_CONTRACT_VIOLATION')

    def test_hungarian_permutation_and_jaccard(self):
        from ml.models.global_supply_archetypes.validity import match_clusters
        a=np.array([0,0,1,1,2,2]);b=np.array([8,8,4,4,9,9])
        for objective in ['jaccard','overlap']:
            matches=match_clusters(a,b,objective)
            self.assertEqual([m['jaccard'] for m in matches],[1.,1.,1.])
            self.assertEqual([m['matched_cluster_id'] for m in matches],[8,4,9])

    def test_cluster_bootstrap_and_jackknife_deterministic(self):
        from ml.models.global_supply_archetypes.validity import stability_audits
        from sklearn.cluster import KMeans
        from ml.models.global_supply_archetypes.clustering import CONFIG
        from threadpoolctl import threadpool_limits
        p,_,r=build_profiles(fixture());x,z,_,_=standardize(p,r)
        with threadpool_limits(limits=1): labels=KMeans(n_clusters=3,**CONFIG).fit_predict(x)
        a=stability_audits(p,x,z,labels,3,bootstrap_runs=4)
        b=stability_audits(p,x,z,labels,3,bootstrap_runs=4)
        for key in a: pd.testing.assert_frame_equal(a[key],b[key])
        self.assertEqual(len(a['cluster_bootstrap_stability.csv']),12)
        self.assertNotIn('cluster_jackknife_influence.csv',a) # Bootstrap has only four attempts; do not advance.
        self.assertFalse(a['cluster_bootstrap_stability_summary.csv'].passed.any()) # requires 200
        self.assertIn('matching_failure_reason',a['cluster_bootstrap_stability.csv'])

    def test_candidate_selection_requires_all_audits(self):
        from ml.models.global_supply_archetypes.validity import finalize_candidates
        base=pd.DataFrame([dict(k=3,viability_status='VIABLE',reason='',silhouette_score=.5)])
        for dq,boot,jack in [(False,True,True),(True,False,True),(True,True,False)]:
            m=finalize_candidates(base,{3:dict(source_pass=dq,bootstrap_pass=boot,jackknife_pass=jack)})
            self.assertIsNone(select_k(m))
        m=finalize_candidates(base,{3:dict(source_pass=True,bootstrap_pass=True,jackknife_pass=True)})
        self.assertEqual(select_k(m),3)
        m=finalize_candidates(base,{})
        self.assertIsNone(select_k(m))

    def test_no_single_profile_dominance_threshold(self):
        from ml.models.global_supply_archetypes.validity import jackknife_passes
        self.assertTrue(jackknife_passes(1.,.9,0.,.1))
        for args in [(.94,.9,0,0),(1.,.59,0,0),(1.,.9,.06,0),(1.,.9,0,.11)]:
            self.assertFalse(jackknife_passes(*args))

    def test_failure_invalid_value_has_no_data(self):
        from scripts.metabase_global_supply_archetypes import cards
        specs=cards({'run_status':'DATA_INSUFFICIENT_OR_UNSTABLE','selected_k':None},pd.DataFrame(),pd.DataFrame())
        self.assertEqual(len(specs),2)
        for s in specs:
            self.assertIn('WHERE "Mặt hàng" = {{commodity}}',s['sql'])
            self.assertNotIn('NOT_A_COMMODITY',s['sql'])
            self.assertEqual(s['sql'].count("'Cà phê'"),1)
            self.assertNotIn('cluster_id',s['sql'])

    def test_protocol_has_no_old_outlier_gate(self):
        from pathlib import Path
        protocol=json.loads(Path('ml/models/global_supply_archetypes/protocol.json').read_text())
        self.assertNotIn('cluster_outlier_share_exclusive_max',protocol['viability'])
        self.assertEqual(protocol['cluster_bootstrap']['minimum_valid_runs'],190)
        self.assertEqual(protocol['jackknife']['maximum_viability_failure_rate'],.1)

    def test_source_failure_preserves_rows_without_fit(self):
        import tempfile
        from unittest.mock import patch
        from ml.models.global_supply_archetypes.train import run,verify_run
        from ml.models.global_supply_archetypes.input import sha
        f=fixture();source=pd.DataFrame([dict(country_m49_code='704',commodity_code='COFFEE',audit_status='SOURCE_CONTRACT_VIOLATION')])
        lineage=dict(gold_batch_id='gold-test',gold_pointer_generation=1,gold_output_snapshots={'t':1},input_sha256=sha(f.to_csv(index=False).encode()))
        with tempfile.TemporaryDirectory() as d,patch('ml.models.global_supply_archetypes.validity.yield_coherence_audit',return_value=source),patch('ml.models.global_supply_archetypes.train.evaluate') as fit:
            result=run(f,lineage,d);self.assertEqual(verify_run(result)['run_status'],'DATA_QUALITY_FAILED')
            self.assertEqual(len(pd.read_csv(result/'data_quality_audit.csv')),len(f))
            self.assertFalse((result/'country_commodity_profiles.csv').exists());fit.assert_not_called()

    def test_selected_label_evidence_contains_stability(self):
        import tempfile
        from unittest.mock import patch
        from ml.models.global_supply_archetypes.train import run,verify_run
        from ml.models.global_supply_archetypes.input import sha
        f=fixture();metric=pd.DataFrame([dict(k=3,viability_status='VIABLE',reason='',silhouette_score=.5)])
        source=pd.DataFrame(columns=['k','cluster_id','country_m49_code','commodity_code','audit_status'])
        evidence=pd.DataFrame([dict(k=3,cluster_id=c,passed=True,jaccard_median=.9,label_branch_retention=.95) for c in [0,1,2]])
        artifacts={name:evidence for name in ['cluster_bootstrap_stability.csv','cluster_bootstrap_stability_summary.csv','cluster_jackknife_influence.csv','cluster_jackknife_summary.csv','influential_profile_audit.csv']}
        lineage=dict(gold_batch_id='gold-test',gold_pointer_generation=1,gold_output_snapshots={'t':1},input_sha256=sha(f.to_csv(index=False).encode()))
        with tempfile.TemporaryDirectory() as d,patch('ml.models.global_supply_archetypes.train.evaluate',return_value=(metric,{3:np.repeat([0,1,2],12)},pd.DataFrame())),patch('ml.models.global_supply_archetypes.validity.yield_coherence_audit',return_value=source),patch('ml.models.global_supply_archetypes.validity.stability_audits',return_value=artifacts),patch('ml.models.global_supply_archetypes.train.sensitivity',return_value=pd.DataFrame()):
            result=run(f,lineage,d);self.assertEqual(verify_run(result)['selected_k'],3)
            for value in pd.read_csv(result/'cluster_centroids.csv').interpretation_evidence:
                e=json.loads(value);self.assertEqual(e['bootstrap_label_branch_rate'],.95);self.assertEqual(e['jackknife_label_branch_rate'],.95)

    def test_success_all_cards_filter_invalid_no_data(self):
        from tests.ml.test_global_supply_archetypes import labelled
        from scripts.metabase_global_supply_archetypes import cards,commodity_parameter
        p,_,_=build_profiles(fixture());p['cluster_id']=0;p=labelled(p)
        specs=cards({'run_status':'SUCCESS','selected_k':3},p,pd.DataFrame())
        self.assertEqual(len(specs),6)
        for s in specs:self.assertIn('WHERE "Mặt hàng" = {{commodity}}',s['sql'])
        self.assertEqual(commodity_parameter()['default'],['Cà phê'])
        for s in specs[1:3]:
            self.assertIn('Độ nhất quán các measure',s['sql'])
            self.assertIn('Thay đổi tỷ trọng sản lượng',s['sql'])

    def test_branch_retention_uses_only_valid_matched_runs(self):
        from ml.models.global_supply_archetypes.validity import matched_branch_rate
        rows=pd.DataFrame({'exists':[True,True,False], 'label_branch_retained':[True,False,False]})
        self.assertEqual(matched_branch_rate(rows),.5)
        self.assertEqual(matched_branch_rate(rows.assign(exists=False)),0.)
