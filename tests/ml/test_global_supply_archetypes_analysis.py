"""Analytical meaning and endpoint QA, independent of statistical acceptance."""
import json
import unittest
import numpy as np
import pandas as pd
from tests.ml.test_global_supply_archetypes import fixture,labelled
from ml.models.global_supply_archetypes.features import build_profiles,standardize,FEATURES
from ml.models.global_supply_archetypes.clustering import (
    country_observation, reference_context, vietnam_insights, baseline_comparison,
    window_sensitivity, LABEL_CAVEAT,
)


def prepared():
    frame=fixture();p,_,r=build_profiles(frame);x,z,names,scaler=standardize(p,r)
    p['cluster_id']=0
    for i,f in enumerate(names):p['scaled_'+f]=x[:,i]
    return frame,labelled(p),dict(clustering_features=names,scaler=dict(mean=scaler.mean_.tolist(),scale=scaler.scale_.tolist(),within_commodity=scaler.within_commodity_stats_))


class AnalysisTests(unittest.TestCase):
    def test_country_signs_do_not_inherit_cluster_label(self):
        _,p,_=prepared()
        # All commodities and all members, including deliberate label/sign disagreements.
        for i,r in p.iterrows():
            r=r.copy();r['cluster_display_label']='Trung vị mở rộng'
            for f in FEATURES[:3]:r[f]=-.0123 if i%2 else .0123
            r[FEATURES[6]]=-.0315
            text=country_observation(r)
            self.assertIn('Sản lượng '+('giảm' if i%2 else 'tăng')+' 1.23%/năm',text)
            self.assertIn('giảm 3.15 điểm phần trăm',text)
            self.assertNotIn('mở rộng',text)
            self.assertNotIn('thị phần',text)

    def test_reference_order_matches_actual_six_feature_distance(self):
        _,p,_=prepared();refs=reference_context(p)
        for c,g in p.groupby('commodity_code'):
            v=g[g.country_m49_code.eq('704')].iloc[0]
            cols=['scaled_'+f for f in FEATURES[1:]]
            candidates=g[~g.country_m49_code.eq('704')].copy()
            candidates['distance']=np.sqrt(((candidates[cols].to_numpy()-v[cols].to_numpy(float))**2).sum(axis=1))
            expected=candidates.sort_values(['distance','country_m49_code']).head(2)
            actual=refs[(refs.commodity_code==c)&(refs.reference_role=='SAME_GROUP_NEAREST')]
            self.assertEqual(actual.country_m49_code.tolist(),expected.country_m49_code.tolist())
            self.assertTrue(actual.cluster_id.eq(v.cluster_id).all())
            self.assertEqual(len(refs[refs.commodity_code.eq(c)]),3)

    def test_median_scope_is_commodity_and_cluster(self):
        _,p,_=prepared();p.loc[p.commodity_code.eq('PEPPER'),'production_cagr_10y']=.9
        result=vietnam_insights(p).set_index('commodity_code')
        self.assertEqual(result.loc['PEPPER','group_commodity_median_production_cagr_10y'],.9)
        self.assertLess(result.loc['COFFEE','group_commodity_median_production_cagr_10y'],.9)
        self.assertTrue(result.group_commodity_n.eq(12).all())

    def test_baseline_reproduces_simple_statistics(self):
        _,p,_=prepared();p.loc[p.index[0],'production_cagr_10y']=0
        out,pairs,dispersion=baseline_comparison(p)
        self.assertEqual(out.iloc[0].growth_sign,0)
        self.assertEqual(out.loc[out.commodity_code.eq('COFFEE'),'production_rank'].min(),1)
        self.assertEqual(len(dispersion),3)
        self.assertTrue(pairs.empty) # One group cannot show different-group pairs.

    def test_frozen_window_uses_eight_intervals_and_annual_denominator(self):
        annual,p,manifest=prepared();before=annual.copy(deep=True)
        out,report=window_sensitivity(annual,p,manifest)
        self.assertEqual(report['common_population'],36)
        self.assertEqual(report['official_excluded'],0)
        self.assertEqual(len(out),72)
        for _,r in out[out.country_m49_code.eq('704')].iterrows():
            g=annual[(annual.commodity_code==r.commodity_code)&(annual.country_m49_code=='704')&annual.calendar_year.between(r.window_start_year,r.window_end_year)].sort_values('calendar_year')
            self.assertAlmostEqual(r.production_cagr_10y,(g.production_tonnes.iloc[-1]/g.production_tonnes.iloc[0])**(1/8)-1)
            total=annual[(annual.commodity_code==r.commodity_code)&(annual.calendar_year==r.window_end_year)].production_tonnes.sum()
            self.assertAlmostEqual(r.global_production_share_end,g.production_tonnes.iloc[-1]/total)
        pd.testing.assert_frame_equal(annual,before)

    def test_dashboard_summary_has_country_change_and_visible_label_caveat(self):
        from scripts.metabase_global_supply_archetypes import cards
        _,p,_=prepared();p.loc[p.country_m49_code.eq('704'),'global_production_share_change_pp_10y']=-.0315
        specs=cards({'run_status':'SUCCESS','selected_k':3},p,pd.DataFrame())
        self.assertIn('giảm 3.15 điểm phần trăm',specs[0]['sql'])
        self.assertIn(LABEL_CAVEAT,specs[0]['sql'])
        self.assertNotIn('thị phần toàn cầu',' '.join(s['sql'] for s in specs))
        self.assertIn('Cùng nhóm, gần nhất đa biến',specs[4]['sql'])
        self.assertIn('Nhà sản xuất lớn (bối cảnh)',specs[4]['sql'])
        self.assertTrue(all('WHERE "Mặt hàng" = {{commodity}}' in s['sql'] for s in specs))
