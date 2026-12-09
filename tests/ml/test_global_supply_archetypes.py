"""Contract tests; synthetic fixtures never represent a published Gold run."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.metrics import adjusted_rand_score

from ml.models.global_supply_archetypes.input import export_input, validate_contract, load_input, sha
from ml.models.global_supply_archetypes.features import build_profiles, standardize, FEATURES, MODEL_FEATURES, SOURCE_MAP
from ml.models.global_supply_archetypes.clustering import select_k, evaluate, interpret, vietnam_context
from ml.models.global_supply_archetypes.train import run, verify_run


def fixture():
    rows = []
    rng = np.random.default_rng(42)
    for c in SOURCE_MAP:
        for i in range(12):
            a, b = rng.uniform(.01,.08,2)
            for y in range(2016,2026):
                t=y-2016
                rows.append(dict(country_m49_code='704' if i==0 else f'{i:03}',
                    country_name='Viet Nam' if i==0 else f'Country {i}', country_type='COUNTRY',
                    commodity_code=c, commodity_name=c, calendar_year=y,
                    production_tonnes=(100+i)*np.exp((a+b)*t+rng.normal(0,.01)),
                    area_harvested_ha=(20+i)*np.exp(a*t+rng.normal(0,.01)),
                    yield_kg_ha=(500+i)*np.exp(b*t+rng.normal(0,.01)),
                    record_source_code=SOURCE_MAP[c], observation_set_id=f'{c}:{i}:{y}'))
    return pd.DataFrame(rows)


def labelled(p):
    centroids=interpret(p,p[MODEL_FEATURES])
    return p.drop(columns=['cluster_interpretation'],errors='ignore').merge(centroids[['cluster_id','cluster_interpretation','cluster_short_label','cluster_display_label','interpretation_evidence']],on='cluster_id')


class InputTests(unittest.TestCase):
    def test_mapping_duplicate_identity(self):
        f=fixture(); validate_contract(f)
        bad=f.copy(); bad.loc[0,'record_source_code']='tcl';
        with self.assertRaises(ValueError): validate_contract(bad)
        with self.assertRaises(ValueError): validate_contract(pd.concat([f,f.iloc[:1]]))
        bad=f.copy(); bad.loc[0,'country_m49_code']='World'
        with self.assertRaises(ValueError): validate_contract(bad)

    def test_pointer_and_immutable(self):
        f=fixture(); pointer=[dict(active_gold_batch_id='gold-test',generation=1)]
        registry=[dict(status='PUBLISHED',source_namespace='candidate',output_snapshots_json='{"table":1}')]
        def execute(sql):
            if 'publication_pointer' in sql: return pointer
            if 'release_registry' in sql: return registry
            return f.to_dict('records')
        with tempfile.TemporaryDirectory() as d:
            path=export_input(directory=d,query_fn=execute)
            before={p.name:p.read_bytes() for p in path.parent.iterdir()}
            self.assertEqual(path,export_input(directory=d,query_fn=execute))
            self.assertEqual(before,{p.name:p.read_bytes() for p in path.parent.iterdir()})
            load_input(path.parent)
            f.loc[0,'production_tonnes']+=1
            with self.assertRaises(RuntimeError): export_input(directory=d,query_fn=execute)
        with tempfile.TemporaryDirectory() as d:
            calls=0
            def moved(sql):
                nonlocal calls
                if 'publication_pointer' in sql:
                    calls+=1
                    return [dict(active_gold_batch_id='gold-test',generation=calls)]
                return execute(sql)
            with self.assertRaises(RuntimeError): export_input(directory=d,query_fn=moved)
            self.assertEqual(list(Path(d).iterdir()),[])


class FeatureTests(unittest.TestCase):
    def test_dynamic_window_and_formulas(self):
        f=fixture()
        mask=(f.country_m49_code=='704')&(f.commodity_code=='COFFEE')
        for field in ['production_tonnes','area_harvested_ha','yield_kg_ha']:
            f.loc[mask,field]=100*2**((f.loc[mask,'calendar_year']-2016)/9)
        p,a,r=build_profiles(f)
        self.assertEqual((r['window_start_year'],r['window_end_year']),(2016,2025))
        self.assertTrue(r['feasible']); self.assertEqual(len(p),36)
        v=p[(p.country_m49_code=='704')&(p.commodity_code=='COFFEE')].iloc[0]
        self.assertAlmostEqual(v.production_cagr_10y,2**(1/9)-1)
        self.assertAlmostEqual(v.production_growth_volatility_10y,0)
        denominator=f[(f.commodity_code=='COFFEE')&(f.calendar_year==2025)].production_tonnes.sum()
        self.assertAlmostEqual(v.global_production_share_end,200/denominator)
        x,z,names,scaler=standardize(p,r)
        self.assertEqual(names,MODEL_FEATURES); self.assertEqual(x.shape,(36,6))
        self.assertTrue(np.allclose(x.mean(axis=0),0,atol=1e-12))
        for c,g in z.groupby(p.commodity_code): self.assertTrue(np.allclose(g.std(ddof=1),1))

    def test_dq_no_imputation(self):
        for value in [None,0,-1,np.inf,np.nan]:
            for field in ['production_tonnes','area_harvested_ha','yield_kg_ha']:
                f=fixture(); f.loc[0,field]=value
                p,a,r=build_profiles(f)
                self.assertFalse(r['feasible']) # Vietnam coffee incomplete
                self.assertEqual(len(p),35)
                self.assertNotEqual(a.iloc[0].status,'RETAINED')
        f=fixture(); f.loc[0,'country_type']='REGION'
        p,a,r=build_profiles(f); self.assertEqual(a.iloc[0].status,'EXCLUDED_NON_COUNTRY')
        self.assertFalse(r['feasible'])
        p,a,r=build_profiles(fixture().iloc[1:]); self.assertFalse(r['feasible'])

    def test_share_denominator_includes_valid_short_series(self):
        f=fixture(); extra=f.iloc[-1:].copy(); extra['country_m49_code']='999'; extra['production_tonnes']=10000
        p,a,r=build_profiles(pd.concat([f,extra],ignore_index=True))
        v=p[(p.commodity_code=='RUBBER')&(p.country_m49_code=='704')].iloc[0]
        end=f[(f.commodity_code=='RUBBER')&(f.calendar_year==2025)]
        self.assertAlmostEqual(v.global_production_share_end,end.iloc[0].production_tonnes/(end.production_tonnes.sum()+10000))

    def test_zero_variance_removed_globally(self):
        p,_,r=build_profiles(fixture()); p.loc[p.commodity_code=='COFFEE',MODEL_FEATURES[:4]]=1
        x,z,names,_=standardize(p,r)
        self.assertEqual(len(names),2); self.assertFalse(r['feasible'])
        self.assertEqual(len(r['zero_variance_features']),4)


class ModelTests(unittest.TestCase):
    def test_selection_and_tie(self):
        rows=[dict(k=2,silhouette_score=.30,viability_status='VIABLE'),dict(k=3,silhouette_score=.309,viability_status='VIABLE'),dict(k=4,silhouette_score=.8,viability_status='NOT_VIABLE')]
        self.assertEqual(select_k(pd.DataFrame(rows)),2)
        self.assertIsNone(select_k(pd.DataFrame(rows).assign(viability_status='NOT_VIABLE')))
        self.assertEqual(adjusted_rand_score([0,0,1,1],[3,3,2,2]),1)

    def test_evaluation_deterministic_and_metrics(self):
        rng=np.random.default_rng(42)
        x=np.vstack([rng.normal(i*5,.1,(12,7)) for i in range(3)])
        m,labels,diagnostics=evaluate(x,x)
        other,_,_=evaluate(x,x)
        pd.testing.assert_frame_equal(m,other)
        self.assertEqual(m.k.tolist(),[2,3,4])
        for field in ['inertia','silhouette_score','davies_bouldin_score','calinski_harabasz_score','bootstrap_ari_p25','maximum_cluster_share']:
            self.assertTrue(m[field].notna().all())
        self.assertTrue((m.bootstrap_valid_runs==200).all())

    def test_interpretation_peers_and_sort(self):
        p,_,r=build_profiles(fixture()); p['cluster_id']=0
        z=p[FEATURES]; centroids=interpret(p,z)
        self.assertIn('nguồn cung',centroids.iloc[0].cluster_display_label.lower())
        evidence=json.loads(centroids.iloc[0].interpretation_evidence)
        self.assertIn(evidence['rule_branch'],['CORE_LOW_GROWTH','EXPANDING_GAINING_SHARE','CONTRACTING_VOLATILE','DISTINCT_PROFILE'])
        p['cluster_interpretation']=centroids.iloc[0].cluster_interpretation
        context=vietnam_context(p)
        peers=context[context.same_archetype_peer]
        self.assertFalse((peers.country_m49_code=='704').any())
        self.assertEqual(len(peers),33)
        for _,g in peers.groupby('commodity_code'):
            self.assertEqual(g.same_archetype_peer_rank.tolist(),list(range(1,12)))

    def test_failed_run_no_membership_and_hashes(self):
        f=fixture().iloc[1:]
        content=f.to_csv(index=False).encode()
        lineage=dict(gold_batch_id='gold-test',gold_pointer_generation=1,gold_output_snapshots={'t':1},input_sha256=sha(content))
        with tempfile.TemporaryDirectory() as d:
            with patch('ml.models.global_supply_archetypes.train.evaluate',side_effect=AssertionError('must not fit')):
                path=run(f,lineage,d)
                self.assertEqual(verify_run(path)['run_status'],'DATA_INSUFFICIENT')
                self.assertFalse((path/'country_commodity_profiles.csv').exists())
                before={p.name:p.read_bytes() for p in path.iterdir()}
                self.assertEqual(run(f,lineage,d),path)
                self.assertEqual(before,{p.name:p.read_bytes() for p in path.iterdir()})
            (path/'metrics.json').write_text('{}')
            with self.assertRaises(ValueError): verify_run(path)

    def test_unstable_has_no_assignments(self):
        f=fixture(); lineage=dict(gold_batch_id='gold-test',gold_pointer_generation=1,gold_output_snapshots={'t':1},input_sha256=sha(f.to_csv(index=False).encode()))
        with tempfile.TemporaryDirectory() as d:
            with patch('ml.models.global_supply_archetypes.train.select_k',return_value=None):
                path=run(f,lineage,d)
            self.assertEqual(verify_run(path)['run_status'],'DATA_INSUFFICIENT_OR_UNSTABLE')
            self.assertFalse((path/'country_commodity_profiles.csv').exists())

    def test_dashboard_gate(self):
        from scripts.metabase_global_supply_archetypes import cards
        self.assertEqual(len(cards({'run_status':'DATA_INSUFFICIENT','selected_k':None},pd.DataFrame(),pd.DataFrame())),2)

    def test_notebook_sections(self):
        nb=json.loads(Path('ml/models/global_supply_archetypes/global_supply_archetypes_analysis.ipynb').read_text())
        headings=[c for c in nb['cells'] if c['cell_type']=='markdown' and ''.join(c['source']).startswith('## ')]
        self.assertEqual(len(headings),11)


class AdditionalContractTests(unittest.TestCase):
    def test_outlier_flag_alone_does_not_reject(self):
        rng=np.random.default_rng(42)
        x=np.vstack([rng.normal(0,.1,(15,7)),rng.normal(10,.1,(15,7))])
        z=x.copy(); z[:15]=4
        metrics,_,_=evaluate(x,z)
        self.assertNotIn('CLUSTER_OUTLIER_SHARE',metrics.iloc[0].reason)
        self.assertEqual(metrics.iloc[0].viability_status,'VIABLE')

    def test_no_viable_does_not_publish_dashboard(self):
        from scripts.metabase_global_supply_archetypes import cards
        self.assertEqual(len(cards({'run_status':'DATA_INSUFFICIENT_OR_UNSTABLE','selected_k':None},pd.DataFrame(),pd.DataFrame())),2)

    def test_protocol_exact(self):
        protocol=json.loads(Path('ml/models/global_supply_archetypes/protocol.json').read_text())
        self.assertEqual(protocol['k_candidates'],[2,3,4])
        self.assertEqual(protocol['kmeans'],{'init':'k-means++','n_init':50,'max_iter':500,'random_state':42})
        self.assertEqual(protocol['source_map'],SOURCE_MAP)
        self.assertEqual(protocol['bootstrap']['resamples'],200)

    def test_empty_and_commodity_missing(self):
        f=fixture()
        for data in [f.iloc[:0],f[f.commodity_code!='RUBBER']]:
            p,a,r=build_profiles(data)
            self.assertFalse(r['feasible']); self.assertIsNone(r['window_end_year'])

    def test_standardization_not_metadata(self):
        p,_,r=build_profiles(fixture()); x,_,_,_=standardize(p,r)
        p['country_m49_code']='999'; p['country_name']='Renamed'; p['window_start_year']=1900
        other,_,_,_=standardize(p,r)
        np.testing.assert_array_equal(x,other)
        self.assertFalse(any('PCA' in f.upper() for f in FEATURES))

    def test_all_interpretation_branches(self):
        p,_,r=build_profiles(fixture()); p['cluster_id']=0
        p['production_cagr_10y']=-.1
        result=interpret(p,p[MODEL_FEATURES])
        self.assertEqual(json.loads(result.iloc[0].interpretation_evidence)['rule_branch'],'DISTINCT_PROFILE')
        self.assertIn('median_raw_values',json.loads(result.iloc[0].interpretation_evidence))

    def test_dashboard_six_vietnamese_cards_and_no_metrics(self):
        from scripts.metabase_global_supply_archetypes import cards
        p,_,r=build_profiles(fixture()); p['cluster_id']=0; p=labelled(p)
        context=vietnam_context(p)
        m=dict(run_status='SUCCESS',selected_k=2,gold_batch_id='gold-test',input_sha256='a',protocol_sha256='b',code_sha256='c')
        specs=cards(m,p,context)
        self.assertEqual(len(specs),6)
        self.assertEqual(specs[1]['display'],'scatter')
        self.assertEqual(specs[3]['display'],'bar')
        sql=' '.join(s.get('sql','') for s in specs)
        for term in ['inertia','silhouette','davies_bouldin','calinski_harabasz','bootstrap_ari','risk alert','expected loss','probability']:
            self.assertNotIn(term,sql.lower())
        self.assertNotIn('cluster_id',sql)
        self.assertIn('{{commodity}}',sql)


class ProvisioningTests(unittest.TestCase):
    def test_apply_verify_apply_is_idempotent(self):
        import copy
        from scripts.metabase_global_supply_archetypes import cards, provision
        p,_,r=build_profiles(fixture()); p['cluster_id']=0; p=labelled(p)
        m=dict(run_status='SUCCESS',selected_k=2,gold_batch_id='gold-test',input_sha256='a',protocol_sha256='b',code_sha256='c')
        specs=cards(m,p,vietnam_context(p))
        class FakeAPI:
            def __init__(self): self.dashboard=None; self.cards={}; self.mutations=[]
            def call(self,method,path,data=None):
                if method in ['POST','PUT'] and not path.endswith('/query'): self.mutations.append((method,path))
                if path=='dashboard' and method=='GET': return [] if self.dashboard is None else [copy.deepcopy(self.dashboard)]
                if path=='dashboard' and method=='POST':
                    self.dashboard=dict(id=1,dashcards=[],**data); return copy.deepcopy(self.dashboard)
                if path=='dashboard/1' and method=='GET':
                    response=copy.deepcopy(self.dashboard)
                    response['dashcards']=sorted(response['dashcards'],key=lambda c:c.get('card_id') or 0)
                    return response
                if path=='dashboard/1' and method=='PUT':
                    self.dashboard.update(copy.deepcopy(data))
                    for i,dc in enumerate(self.dashboard['dashcards']):
                        if dc['id']<0: dc['id']=i+100
                        dc['card']=copy.deepcopy(self.cards.get(dc['card_id'],{'query_average_duration':None}))
                    return copy.deepcopy(self.dashboard)
                if path=='card' and method=='POST':
                    cid=len(self.cards)+1; self.cards[cid]=dict(id=cid,**copy.deepcopy(data)); return copy.deepcopy(self.cards[cid])
                if path.startswith('card/'):
                    cid=int(path.split('/')[1])
                    if path.endswith('/query'):
                        assert data['parameters'][0]['id']=='commodity'
                        return {'status':'completed','data':{'rows':[[1]]}}
                    if method=='GET': return copy.deepcopy(self.cards[cid])
                    if method=='PUT': self.cards[cid].update(copy.deepcopy(data)); return copy.deepcopy(self.cards[cid])
                raise AssertionError((method,path))
        api=FakeAPI()
        with self.assertRaises(RuntimeError): provision(api,specs,1,'verify')
        first=provision(api,specs,1,'apply'); provision(api,specs,1,'verify')
        before=copy.deepcopy((api.dashboard,api.cards)); mutations=len(api.mutations)
        second=provision(api,specs,1,'apply')
        self.assertEqual(first,second); self.assertEqual(before,(api.dashboard,api.cards))
        self.assertEqual(len(api.mutations),mutations)
        from scripts.metabase_global_supply_archetypes import LEGACY_TITLE, TITLE
        api.dashboard['name']=LEGACY_TITLE
        migrated=provision(api,specs,1,'apply')
        self.assertEqual(migrated['dashboard_id'],first['dashboard_id'])
        self.assertEqual(migrated['card_ids'],first['card_ids'])
        self.assertEqual(api.dashboard['name'],TITLE)
        provision(api,specs,1,'verify')
        mutations=len(api.mutations);provision(api,specs,1,'apply')
        self.assertEqual(len(api.mutations),mutations)
        failure=cards({'run_status':'DATA_INSUFFICIENT_OR_UNSTABLE','selected_k':None},pd.DataFrame(),pd.DataFrame())
        provision(api,failure,1,'apply');provision(api,failure,1,'verify')
        restored=provision(api,specs,1,'apply')
        self.assertEqual(len(set(restored['card_ids'])),6)
        provision(api,specs,1,'verify')
        mutations=len(api.mutations);provision(api,specs,1,'apply')
        self.assertEqual(len(api.mutations),mutations)


class MetabaseCompatibilityTests(unittest.TestCase):
    def test_mbql_v5_preserves_native_semantics(self):
        from scripts.metabase_global_supply_archetypes import normalized_query, card_matches
        tag={'id':'commodity','name':'commodity','type':'text'}
        legacy={'type':'native','database':2,'native':{'query':'SELECT 1','template-tags':{'commodity':tag}}}
        modern={'lib/type':'mbql/query','database':2,'stages':[{'lib/type':'mbql.stage/native','native':'SELECT 1','template-tags':[tag]}]}
        self.assertEqual(normalized_query(modern),legacy)
        self.assertTrue(card_matches({'dataset_query':modern},{'dataset_query':legacy}))
        modern['stages'][0]['native']='SELECT 2'
        self.assertFalse(card_matches({'dataset_query':modern},{'dataset_query':legacy}))


class TooltipContractTests(unittest.TestCase):
    def test_tooltip_column_identifiers(self):
        from scripts.metabase_global_supply_archetypes import cards
        p,_,r=build_profiles(fixture()); p['cluster_id']=0; p=labelled(p)
        m=dict(run_status='SUCCESS',selected_k=2,gold_batch_id='gold-test',input_sha256='a',protocol_sha256='b',code_sha256='c')
        specs=cards(m,p,vietnam_context(p))
        for spec in specs[1:3]:
            columns=spec['visualization_settings']['graph.tooltip_columns']
            self.assertTrue(all(isinstance(c,str) for c in columns))
            self.assertIn(['name','Quốc gia'],[json.loads(c) for c in columns])
            self.assertIn(['name','Mặt hàng'],[json.loads(c) for c in columns])


class DashboardReadabilityTests(unittest.TestCase):
    def test_summary_starts_with_research_question(self):
        from scripts.metabase_global_supply_archetypes import cards
        p,_,_=build_profiles(fixture()); p['cluster_id']=0; p=labelled(p)
        m=dict(run_status='SUCCESS',selected_k=2,gold_batch_id='gold-test',input_sha256='a',protocol_sha256='b',code_sha256='c')
        sql=cards(m,p,vietnam_context(p))[0]['sql']
        self.assertIn('Hồ sơ Việt Nam',sql)
        self.assertIn('Bằng chứng trực tiếp',sql)
