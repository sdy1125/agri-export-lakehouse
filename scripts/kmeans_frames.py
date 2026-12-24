"""Presentation frames copied from the historical dashboard, without model fitting."""
import json
import pandas as pd

COMMODITIES={'COFFEE':'Cà phê','PEPPER':'Hồ tiêu','RUBBER':'Cao su'}
VOLATILITY='Độ biến động tăng trưởng sản lượng hằng năm'


def country_observation(row):
    return (f"Sản lượng tăng {row.production_cagr_10y:.2%}/năm; "
            f"diện tích {row.area_harvested_cagr_10y:.2%}/năm; "
            f"năng suất {row.yield_cagr_10y:.2%}/năm.")


def median_context(evidence):
    raw=evidence['median_raw_values'];iqr=evidence['iqr_raw_values']
    return f"Toàn nhóm: n={evidence['member_count']}; trung vị/IQR CAGR sản lượng {raw['production_cagr_10y']:.2%}/{iqr['production_cagr_10y']:.2%}; diện tích {raw['area_harvested_cagr_10y']:.2%}; năng suất {raw['yield_cagr_10y']:.2%}."


def evidence_text(evidence):
    branch={'CORE_LOW_GROWTH':'Nhóm lớn nhất, chiếm ít nhất 60% hồ sơ; trung vị tăng trưởng sản lượng trong ±1% và biến động không cao nhất',
            'EXPANDING_GAINING_SHARE':'Trung vị tăng trưởng sản lượng và diện tích ít nhất 1%; trung vị thay đổi tỷ trọng sản lượng dương',
            'CONTRACTING_VOLATILE':'Trung vị tăng trưởng sản lượng và diện tích âm; biến động trung vị cao hơn toàn population',
            'DISTINCT_PROFILE':'Không khớp ba mô tả ưu tiên; giữ mô tả khác biệt'}[evidence['rule_branch']]
    return branch+'. '+median_context(evidence)+' Mô tả lịch sử; nhãn không phải kiểm định membership.'


def select_references(profiles, context):
    """Display two nearest same-cluster peers and one large-producer context.

    Distance uses the six scaled coordinates already saved by training.
    This changes only the display subset, never model assignments.
    """
    coordinates = ['scaled_' + f for f in (
        'area_harvested_cagr_10y', 'yield_cagr_10y',
        'production_growth_volatility_10y', 'yield_growth_volatility_10y',
        'global_production_share_end', 'global_production_share_change_pp_10y')]
    selected = []
    for commodity, group in profiles.groupby('commodity_code', sort=True):
        vietnam = group[group.country_m49_code.eq('704')].iloc[0]
        allowed = set(context.loc[context.commodity_code.eq(commodity), 'country_m49_code'])
        others = group[~group.country_m49_code.eq('704') & group.country_m49_code.isin(allowed)].copy()
        others['distance'] = ((others[coordinates] - vietnam[coordinates].astype(float)) ** 2).sum(axis=1) ** .5
        peers = others[others.cluster_id.eq(vietnam.cluster_id)].sort_values(
            ['distance', 'country_m49_code']).head(2).copy()
        peers['reference_role'] = 'SAME_GROUP_NEAREST'
        selected.append(peers)
        largest = others[~others.country_m49_code.isin(peers.country_m49_code)].sort_values(
            ['global_production_share_end', 'country_m49_code'], ascending=[False, True]).head(1).copy()
        largest['reference_role'] = 'LARGE_PRODUCER_CONTEXT'
        selected.append(largest)
    return pd.concat(selected, ignore_index=True)


def build_frames(profiles, context):
    def table(f):
        out=pd.DataFrame({'Mặt hàng':f.commodity_code.map(COMMODITIES),'Quốc gia':f.country_name})
        out['Hồ sơ nguồn cung']=f.cluster_short_label
        out['Nhóm hiển thị']=f.cluster_short_label.where(~f.country_m49_code.eq('704'),'★ Việt Nam')
        out['Nhận xét quốc gia']=f.apply(country_observation,axis=1)
        out['Độ nhất quán các measure']=f['audit_status'].map({'COHERENT':'Các measure nhất quán theo kiểm tra số học','MEASURE_COHERENCE_LIMITATION':'Có giới hạn nhất quán giữa các measure; giữ yield Gold, không kết luận lỗi nguồn'}) if 'audit_status' in f else 'Không ghi nhận giới hạn coherence'
        out['Trung vị nhóm']=f.interpretation_evidence.map(lambda value: median_context(json.loads(value)))
        out['Biến động tăng trưởng năng suất']=f.yield_growth_volatility_10y
        out['Thay đổi tỷ trọng sản lượng (điểm phần trăm)']=f.global_production_share_change_pp_10y*100
        out['Bằng chứng nhãn']=f.interpretation_evidence.map(lambda s: evidence_text(json.loads(s)))
        for field,label in [('production_cagr_10y','Tăng trưởng sản lượng (%/năm)'),('area_harvested_cagr_10y','Tăng trưởng diện tích (%/năm)'),('yield_cagr_10y','Tăng trưởng năng suất (%/năm)'),('global_production_share_end','Tỷ trọng trong sản lượng toàn cầu (%)')]: out[label]=f[field]*100
        out[VOLATILITY]=f.production_growth_volatility_10y
        out['Cách đọc biến động']='Độ lệch chuẩn của 9 tăng trưởng log hằng năm (ddof=1); đơn vị log growth.'
        out['Sản lượng năm cuối (tấn)']=f.production_tonnes_end
        return out
    t=table(profiles);peer_rows=[]
    references=select_references(profiles, context)
    for c,g in profiles.groupby('commodity_code',sort=True):
        vietnam=table(g[g.country_m49_code.eq('704')]).copy();vietnam.insert(1,'Vai trò','Việt Nam');peer_rows.append(vietnam)
        selected=references[references.commodity_code.eq(c)]
        for _,r in selected.iterrows():
            item=table(g[g.country_m49_code.eq(r.country_m49_code)]).copy()
            role='Cùng nhóm, gần nhất đa biến' if r.reference_role=='SAME_GROUP_NEAREST' else 'Nhà sản xuất lớn (bối cảnh)'
            item.insert(1,'Vai trò',role);peer_rows.append(item)
    growth=t.groupby(['Mặt hàng','Hồ sơ nguồn cung'],as_index=False)[['Tăng trưởng sản lượng (%/năm)','Tăng trưởng diện tích (%/năm)','Tăng trưởng năng suất (%/năm)']].median()
    growth=growth.melt(id_vars=['Mặt hàng','Hồ sơ nguồn cung'],var_name='Chỉ tiêu',value_name='Tăng trưởng (%/năm)')
    return [t, growth, pd.concat(peer_rows,ignore_index=True)[['Mặt hàng','Vai trò','Quốc gia','Tỷ trọng trong sản lượng toàn cầu (%)','Thay đổi tỷ trọng sản lượng (điểm phần trăm)','Tăng trưởng sản lượng (%/năm)']].rename(columns={'Tỷ trọng trong sản lượng toàn cầu (%)':'Tỷ trọng sản lượng (%)','Thay đổi tỷ trọng sản lượng (điểm phần trăm)':'Đổi tỷ trọng (điểm phần trăm)','Tăng trưởng sản lượng (%/năm)':'CAGR sản lượng (%/năm)'})]
