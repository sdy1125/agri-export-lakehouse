"""Six-feature remediation contract: QA cannot select or publish assignments."""
import json
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from tests.ml.test_global_supply_archetypes import fixture
from ml.models.global_supply_archetypes.features import FEATURES, build_profiles, standardize
from ml.models.global_supply_archetypes.clustering import evaluate, interpret

MODEL=['area_harvested_cagr_10y','yield_cagr_10y','production_growth_volatility_10y',
       'yield_growth_volatility_10y','global_production_share_end','global_production_share_change_pp_10y']


class RemediationTests(unittest.TestCase):
    def test_six_order_and_production_descriptive(self):
        p,_,r=build_profiles(fixture()); x,z,names,_=standardize(p,r)
        self.assertEqual(names,MODEL)
        original=x.copy(); p['production_cagr_10y']=999
        other,_,_,_=standardize(p,r)
        np.testing.assert_array_equal(original,other)
        self.assertIn('production_cagr_10y',p)
        self.assertNotIn('production_cagr_10y',z)

    def test_majority_outlier_and_small_cluster_gates(self):
        from ml.models.global_supply_archetypes.clustering import quality_checks
        # Extreme flags are audit-only; minimum cluster size remains a gate.
        labels=np.array([0]*10+[1]*10); z=np.zeros((20,6));z[:5,0]=4
        checks,summary=quality_checks(labels,z,.6,[.8]*200)
        self.assertNotIn('CLUSTER_OUTLIER_SHARE',checks)
        self.assertTrue(all(checks.values()))
        self.assertEqual(summary['cluster_outlier_share_max'],.5)
        checks,_=quality_checks(np.array([0]*6+[1]*14),np.zeros((20,6)),.6,[.8]*200)
        self.assertFalse(checks['MINIMUM_CLUSTER_SIZE'])
        checks,_=quality_checks(np.array([0]*18+[1]*2),np.zeros((20,6)),.6,[.8]*200)
        self.assertFalse(checks['MAXIMUM_CLUSTER_SHARE'])

    def test_diagnostics_and_sensitivity_schema_deterministic(self):
        from ml.models.global_supply_archetypes.clustering import correlation_diagnostic, cluster_diagnostics, sensitivity
        p,_,r=build_profiles(fixture());x,z,_,_=standardize(p,r)
        corr=correlation_diagnostic(p)
        self.assertEqual(set(corr.method),{'pearson','spearman'})
        self.assertEqual(len(corr),98)
        self.assertTrue(corr[corr.feature_x.eq('production_cagr_10y')].descriptive_only_x.all())
        labels=np.array([0]*12+[1]*12+[2]*12)
        dist,audit,composition=cluster_diagnostics(p,z,labels,k=3)
        self.assertTrue({'n','median','iqr','mean','min','max','raw_feature'}<=set(dist))
        self.assertEqual(len(dist),21)
        self.assertEqual(len(audit),36)
        self.assertTrue({'has_abs_z_gt_3','reason','median_position_json'}<=set(audit))
        self.assertTrue(np.allclose(composition.groupby('commodity_code').share_within_commodity.sum(),1))
        qa=sensitivity(p,{3:labels})
        self.assertEqual(set(qa.k),{2,3,4})
        self.assertTrue({'ari_vs_revised','changed_cluster','legacy_cluster_aligned','qa_only'}<=set(qa))
        pd.testing.assert_frame_equal(qa,sensitivity(p,{3:labels}))

    def test_median_evidence_and_unique_short_labels(self):
        p,_,_=build_profiles(fixture());p['cluster_id']=np.repeat([0,1,2],12)
        p[FEATURES]=0.;p.loc[p.cluster_id.eq(0),'production_cagr_10y']=-.1
        result=interpret(p,p[MODEL])
        self.assertEqual(result.cluster_short_label.nunique(),len(result))
        self.assertTrue(all('iqr_raw_values' in json.loads(e) for e in result.interpretation_evidence))
        self.assertFalse(result.cluster_display_label.str.contains('nghiêng').any())
        # One enormous outlier changes mean, not the median descriptive label.
        before=result.cluster_display_label.tolist();p.loc[0,'production_cagr_10y']=100.
        self.assertEqual(interpret(p,p[MODEL]).cluster_display_label.tolist(),before)

    def test_failed_dashboard_has_no_old_membership(self):
        from scripts.metabase_global_supply_archetypes import cards, commodity_parameter
        specs=cards({'run_status':'DATA_INSUFFICIENT_OR_UNSTABLE','selected_k':None,
                     'failure_reason':'CLUSTER_OUTLIER_SHARE'},pd.DataFrame(),pd.DataFrame())
        self.assertEqual(len(specs),2)
        self.assertTrue(all('sql' in c for c in specs))
        self.assertIn('chưa đủ bằng chứng',' '.join(c['sql'] for c in specs).lower())
        parameter=commodity_parameter()
        self.assertEqual(parameter['type'],'category')
        self.assertTrue(parameter['required']);self.assertFalse(parameter['isMultiSelect'])
        self.assertEqual(parameter['values_source_config']['values'],[['Cà phê'],['Hồ tiêu'],['Cao su']])

    def test_snapshot_change_during_export_rejected(self):
        import tempfile
        from pathlib import Path
        from ml.models.global_supply_archetypes.input import export_input
        calls=0
        def execute(sql):
            nonlocal calls
            if 'publication_pointer' in sql: return [{'active_gold_batch_id':'gold-test','generation':1}]
            if 'release_registry' in sql:
                calls+=1
                return [dict(status='PUBLISHED',source_namespace='candidate',output_snapshots_json=json.dumps({'t':calls}))]
            return fixture().to_dict('records')
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError): export_input(directory=d,query_fn=execute)
            self.assertEqual(list(Path(d).iterdir()),[])


class RemediationRegressionTests(unittest.TestCase):
    def test_median_label_priority_and_one_percent_boundary(self):
        p,_,_=build_profiles(fixture());p['cluster_id']=np.repeat([0,1,2],[24,6,6]);p[FEATURES]=0.
        p.loc[p.cluster_id.eq(1),FEATURES[:2]]=.01;p.loc[p.cluster_id.eq(1),FEATURES[6]]=.001
        p.loc[p.cluster_id.eq(2),FEATURES[:2]]=-.01;p.loc[p.cluster_id.eq(2),FEATURES[3:5]]=1.
        result=interpret(p,p[MODEL])
        self.assertEqual([json.loads(r)['rule_branch'] for r in result.interpretation_evidence],['CORE_LOW_GROWTH','EXPANDING_GAINING_SHARE','CONTRACTING_VOLATILE'])
        p.loc[p.cluster_id.eq(1),FEATURES[1]]=.009999
        self.assertEqual(json.loads(interpret(p,p[MODEL]).iloc[1].interpretation_evidence)['rule_branch'],'DISTINCT_PROFILE')

    def test_sensitivity_cannot_change_selection(self):
        import tempfile
        from ml.models.global_supply_archetypes.train import run,verify_run
        from ml.models.global_supply_archetypes.input import sha
        f=fixture();p,_,_=build_profiles(f);events=[]
        metric=pd.DataFrame([{'k':3,'silhouette_score':.6,'viability_status':'VIABLE','reason':''}])
        labels={3:np.repeat([0,1,2],12)}
        lineage=dict(gold_batch_id='gold-test',gold_pointer_generation=1,gold_output_snapshots={'t':1},input_sha256=sha(f.to_csv(index=False).encode()))
        evidence=pd.DataFrame([dict(k=3,cluster_id=c,passed=True,jaccard_median=.9,label_branch_retention=.9) for c in [0,1,2]])
        artifacts={name:evidence for name in ['cluster_bootstrap_stability.csv','cluster_bootstrap_stability_summary.csv','cluster_jackknife_influence.csv','cluster_jackknife_summary.csv','influential_profile_audit.csv']}
        with tempfile.TemporaryDirectory() as d,patch('ml.models.global_supply_archetypes.validity.stability_audits',return_value=artifacts):
            with patch('ml.models.global_supply_archetypes.train.evaluate',return_value=(metric,labels,pd.DataFrame(columns=['k','profile_index','cluster_id','silhouette']))),patch('ml.models.global_supply_archetypes.train.select_k',side_effect=lambda _:events.append('select') or 3),patch('ml.models.global_supply_archetypes.train.sensitivity',side_effect=lambda *_:events.append('qa') or pd.DataFrame({'qa_only':[True]})):
                path=run(f,lineage,d)
            self.assertEqual(events,['select','qa']);self.assertEqual(verify_run(path)['selected_k'],3)
            profile=pd.read_csv(path/'country_commodity_profiles.csv')
            self.assertIn('production_cagr_10y',profile)
            self.assertNotIn('scaled_production_cagr_10y',profile)
            self.assertTrue((path/'cluster_member_audit.csv').exists())

    def test_dashboard_failure_transition_in_place_idempotent(self):
        import copy
        from scripts.metabase_global_supply_archetypes import TITLE,OWNER,cards,provision
        class API:
            def __init__(self):
                self.writes=[];self.cards={98:{'name':'Old cluster chart','description':OWNER}}
                self.dashboard={'id':11,'name':TITLE,'description':OWNER,'parameters':[],
                    'dashcards':[{'id':1,'card_id':98,'card':{'name':'Old cluster chart','description':OWNER}}]}
            def call(self,method,path,data=None):
                if method=='GET' and path=='dashboard':return [copy.deepcopy(self.dashboard)]
                if method=='GET' and path=='dashboard/11':return copy.deepcopy(self.dashboard)
                if path.startswith('card/'):
                    card_id=int(path.split('/')[1])
                    if method=='GET':return copy.deepcopy(self.cards[card_id])
                    if path.endswith('/query'):return {'status':'completed','data':{'rows':[]}}
                    if method=='PUT':self.writes.append(path);self.cards[card_id]=copy.deepcopy(data);return {'id':card_id}
                if method=='POST' and path=='card':
                    card_id=max(self.cards)+1;self.cards[card_id]=copy.deepcopy(data);self.writes.append(path);return {'id':card_id}
                if method=='PUT' and path=='dashboard/11':
                    self.writes.append(path);self.dashboard.update(copy.deepcopy(data))
                    for i,c in enumerate(self.dashboard['dashcards']):
                        if c['id']<0:c['id']=100+i
                        c['card']=copy.deepcopy(self.cards[c['card_id']])
                    return copy.deepcopy(self.dashboard)
                raise AssertionError('Unexpected operation '+method+' '+path)
        specs=cards({'run_status':'DATA_INSUFFICIENT_OR_UNSTABLE','selected_k':None},pd.DataFrame(),pd.DataFrame())
        api=API();result=provision(api,specs,2,'apply');provision(api,specs,2,'verify')
        self.assertEqual(result['dashboard_id'],11)
        self.assertEqual(len(result['card_ids']),2)
        self.assertEqual(len(api.dashboard['dashcards']),2)
        mutations=len(api.writes);provision(api,specs,2,'apply');self.assertEqual(len(api.writes),mutations)

    def test_dashboard_closest_share_peers_limited_to_five(self):
        import re
        from tests.ml.test_global_supply_archetypes import labelled
        from scripts.metabase_global_supply_archetypes import cards
        p,_,_=build_profiles(fixture());p['cluster_id']=0;p=labelled(p)
        specs=cards({'run_status':'SUCCESS','selected_k':2},p,pd.DataFrame())
        sql=specs[4]['sql']
        actual=re.findall(r"\('Cà phê','Quốc gia cùng hồ sơ','([^']+)'",sql)
        coffee=p[p.commodity_code.eq('COFFEE')];v=coffee[coffee.country_m49_code.eq('704')].iloc[0]
        others=coffee[~coffee.country_m49_code.eq('704')].copy();others['distance']=(others.global_production_share_end-v.global_production_share_end).abs()
        expected=others.sort_values(['distance','production_cagr_10y','country_m49_code'],ascending=[True,False,True]).head(5).country_name.tolist()
        self.assertEqual(actual,expected)
        self.assertIn('Còn 6 quốc gia cùng hồ sơ',sql)
        self.assertEqual(sql.count("'Quốc gia cùng hồ sơ'"),15)
        self.assertEqual(specs[3]['name'],'Trung vị hồ sơ các quốc gia thuộc nhóm trong mặt hàng đang xem')

    def test_failure_text_cards_bind_dropdown(self):
        from scripts.metabase_global_supply_archetypes import cards
        specs=cards({'run_status':'DATA_INSUFFICIENT_OR_UNSTABLE','selected_k':None},pd.DataFrame(),pd.DataFrame())
        self.assertTrue(all('{{commodity}}' in s['sql'] for s in specs))
