"""Backup/restore specification for the Metabase dashboard maintained through its GUI.

The Python specification preserves the agreed SQL, filters and layout. It is an
optional recovery tool, not a runtime dependency of the existing dashboard.
Immutable ML run artifacts supply the SQL VALUES; GUI edits must be reflected
in this backup explicitly before it can restore those newer edits.

No warehouse writes, no shared collection updates. --inventory is read-only.
Use METABASE_URL and METABASE_API_KEY (or METABASE_SESSION) from the caller.
"""
import argparse
import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from ml.models.global_supply_archetypes.train import verify_run
from ml.models.global_supply_archetypes.clustering import country_observation, reference_context, LABEL_CAVEAT

LEGACY_TITLE='Hồ sơ cạnh tranh nguồn cung toàn cầu'
TITLE='Hồ sơ nguồn cung nông sản toàn cầu'
OWNER='tlcn:global_supply_archetypes:v1'
COMMODITIES={'COFFEE':'Cà phê','PEPPER':'Hồ tiêu','RUBBER':'Cao su'}



def literal(value):
    if value is None or pd.isna(value): return 'NULL'
    if isinstance(value,(int,float)): return str(float(value))
    return "'"+str(value).replace("'","''")+"'"


def inline_sql(frame):
    if frame.empty: raise ValueError('No dashboard rows')
    columns=', '.join('"'+c.replace('"','""')+'"' for c in frame.columns)
    rows=',\n'.join('('+','.join(literal(v) for v in r)+')' for r in frame.itertuples(index=False,name=None))
    return f'SELECT * FROM (VALUES {rows}) AS supply ({columns}) WHERE "Mặt hàng" = {{{{commodity}}}}'


VOLATILITY='Độ biến động tăng trưởng sản lượng hằng năm'


def commodity_parameter():
    return {'id':'commodity','name':'Mặt hàng','slug':'commodity','type':'category',
            'default':['Cà phê'],'required':True,'isMultiSelect':False,'values_query_type':'list',
            'values_source_type':'static-list','values_source_config':{'values':[['Cà phê'],['Hồ tiêu'],['Cao su']]}}


def cards(metrics,profiles,context):
    window=metrics.get('historical_window','mười năm của run đã xác thực')
    limits=f'Cửa sổ lịch sử: {window}. Tỷ trọng = sản lượng nước / tổng sản lượng các COUNTRY có đủ ba measure dương, hữu hạn trong năm, kể cả nước thiếu chuỗi 10 năm; phản ánh phạm vi Gold Production, không phải thị phần xuất khẩu. Chỉ phân nhóm hồ sơ tương đồng; không dự báo và không chứng minh nguyên nhân. Nhóm có thể mất cân đối; không phải taxonomy toàn cầu. Nhãn mô tả trung vị trên mẫu hiện tại, có thể đổi khi thay đổi thành viên. Giới hạn nhất quán measure được ghi trong tooltip của hồ sơ tương ứng. Xem notebook để kiểm tra chất lượng và nguồn tái lập.'
    if metrics.get('run_status')!='SUCCESS' or metrics.get('selected_k') not in [2,3,4]:
        reasons=metrics.get('model_selection',[])
        source_failure=metrics.get('run_status')=='DATA_QUALITY_FAILED' or any(r.get('source_pass') is False for r in reasons)
        model_failure=any(r.get('bootstrap_pass') is False or r.get('jackknife_pass') is False for r in reasons)
        message='Chưa đủ bằng chứng để phân cụm ổn định.'
        reason=('Có vi phạm hợp đồng hoặc lineage nguồn đã được xác minh. ' if source_failure else '')+('Kiểm tra độ ổn định membership của từng nhóm chưa đạt. ' if model_failure else '')
        if not reason:reason='Dữ liệu hoặc các kiểm tra mô hình chưa đáp ứng protocol.'
        def failure_card(name,column,value):
            frame=pd.DataFrame([{'Mặt hàng':label,column:value} for label in COMMODITIES.values()])
            return dict(name=name,sql=inline_sql(frame),display='table',visualization_settings={'column_settings':{json.dumps(['name',column],ensure_ascii=False,separators=(',',':')):{'text_wrapping':True}}},description='Chỉ trạng thái kiểm định; giá trị mặt hàng ngoài danh sách trả không có dữ liệu.')
        return [failure_card('Kết luận nhanh','Trạng thái và lý do',message+' '+reason+' Không công bố nhãn nhóm, vị thế Việt Nam hoặc quốc gia cùng hồ sơ; không dùng kết quả cũ.'),
                failure_card('Cách đọc và giới hạn','Cách đọc',f'Cửa sổ lịch sử: {window}. Kết quả hiện hành chưa được chấp nhận. Đây là hồ sơ lịch sử, không dự báo, không chứng minh nguyên nhân. Xem notebook để đọc source audit, độ ổn định nhóm và ảnh hưởng từng hồ sơ.')]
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
    if profiles.groupby('cluster_id').size().max()/len(profiles)>=.60:
        limits+=' '+LABEL_CAVEAT+' Cấu trúc gồm khối nguồn cung phổ biến và các nhóm nổi bật, không phải các nhóm ngang hàng.'
    t=table(profiles);summary=[];peer_rows=[]
    references=reference_context(profiles)
    for c,g in profiles.groupby('commodity_code',sort=True):
        v=g[g.country_m49_code.eq('704')].iloc[0]
        summary.append({'Mặt hàng':COMMODITIES[c],
                        'Hồ sơ Việt Nam':v.cluster_short_label+'\n'+LABEL_CAVEAT,
                        'Bằng chứng trực tiếp':f'{int(v.window_start_year)}–{int(v.window_end_year)}; sản lượng cuối kỳ {v.production_tonnes_end:,.0f} tấn. '+country_observation(v)})
        vietnam=table(g[g.country_m49_code.eq('704')]).copy();vietnam.insert(1,'Vai trò','Việt Nam');peer_rows.append(vietnam)
        selected=references[references.commodity_code.eq(c)]
        for _,r in selected.iterrows():
            item=table(g[g.country_m49_code.eq(r.country_m49_code)]).copy()
            role='Cùng nhóm, gần nhất đa biến' if r.reference_role=='SAME_GROUP_NEAREST' else 'Nhà sản xuất lớn (bối cảnh)'
            item.insert(1,'Vai trò',role);peer_rows.append(item)
    growth=t.groupby(['Mặt hàng','Hồ sơ nguồn cung'],as_index=False)[['Tăng trưởng sản lượng (%/năm)','Tăng trưởng diện tích (%/năm)','Tăng trưởng năng suất (%/năm)']].median()
    growth=growth.melt(id_vars=['Mặt hàng','Hồ sơ nguồn cung'],var_name='Chỉ tiêu',value_name='Tăng trưởng (%/năm)')
    def card(name,frame,display,settings=None,description=''):
        return dict(name=name,sql=inline_sql(frame),display=display,visualization_settings=settings or ({'column_settings':{json.dumps(['name',c],ensure_ascii=False,separators=(',',':')):{'text_wrapping':True} for c in frame.columns}} if display=='table' else {}),description=description)
    tooltip=[json.dumps(['name',c],ensure_ascii=False,separators=(',',':')) for c in t if c not in ['Bằng chứng nhãn','Trung vị nhóm','Cách đọc biến động']]
    return [card('Kết luận nhanh',pd.DataFrame(summary),'table',{'table.column_widths':[100,300,650],'column_settings':{json.dumps(['name',c],ensure_ascii=False,separators=(',',':')):{'text_wrapping':True} for c in ['Hồ sơ Việt Nam','Bằng chứng trực tiếp']}}),
        card('Nguồn tăng trưởng theo quốc gia',t,'scatter',{
            'graph.dimensions':['Tăng trưởng diện tích (%/năm)','Nhóm hiển thị'],
            'graph.metrics':['Tăng trưởng năng suất (%/năm)'],'scatter.bubble':'Tỷ trọng trong sản lượng toàn cầu (%)','graph.tooltip_columns':tooltip},
            'Diện tích và năng suất là các trục mô tả; kích thước bong bóng thể hiện tỷ trọng trong sản lượng toàn cầu của mặt hàng.'),
        card('Quy mô và biến động nguồn cung',t,'scatter',{
            'graph.dimensions':['Tỷ trọng trong sản lượng toàn cầu (%)','Nhóm hiển thị'],
            'graph.metrics':[VOLATILITY],'scatter.bubble':'Sản lượng năm cuối (tấn)','graph.tooltip_columns':tooltip},
            'Độ biến động là độ lệch chuẩn tăng trưởng log hằng năm, không phải xác suất hoặc tỷ lệ thiệt hại.'),
        card('Trung vị hồ sơ các quốc gia thuộc nhóm trong mặt hàng đang xem',growth,'bar',{
            'graph.dimensions':['Hồ sơ nguồn cung','Chỉ tiêu'],'graph.metrics':['Tăng trưởng (%/năm)'],'stackable.stack_type':None},
            'Trung vị của tập quốc gia sau lọc mặt hàng; không phải centroid KMeans toàn cục.'),
        card('Vị thế Việt Nam và quốc gia cùng hồ sơ',pd.concat(peer_rows,ignore_index=True)[['Mặt hàng','Vai trò','Quốc gia','Tỷ trọng trong sản lượng toàn cầu (%)','Thay đổi tỷ trọng sản lượng (điểm phần trăm)','Tăng trưởng sản lượng (%/năm)']].rename(columns={'Tỷ trọng trong sản lượng toàn cầu (%)':'Tỷ trọng sản lượng (%)','Thay đổi tỷ trọng sản lượng (điểm phần trăm)':'Đổi tỷ trọng (điểm phần trăm)','Tăng trưởng sản lượng (%/năm)':'CAGR sản lượng (%/năm)'}),'table',{'table.column_widths':[90,230,150,180,220,180]}),
        card('Cách đọc và giới hạn',pd.DataFrame([{'Mặt hàng':label,'Cách đọc':limits} for label in COMMODITIES.values()]),'table')]


def median_context(evidence):
    raw=evidence['median_raw_values'];iqr=evidence['iqr_raw_values']
    return f"Toàn nhóm: n={evidence['member_count']}; trung vị/IQR CAGR sản lượng {raw['production_cagr_10y']:.2%}/{iqr['production_cagr_10y']:.2%}; diện tích {raw['area_harvested_cagr_10y']:.2%}; năng suất {raw['yield_cagr_10y']:.2%}."


def evidence_text(evidence):
    branch={'CORE_LOW_GROWTH':'Nhóm lớn nhất, chiếm ít nhất 60% hồ sơ; trung vị tăng trưởng sản lượng trong ±1% và biến động không cao nhất',
            'EXPANDING_GAINING_SHARE':'Trung vị tăng trưởng sản lượng và diện tích ít nhất 1%; trung vị thay đổi tỷ trọng sản lượng dương',
            'CONTRACTING_VOLATILE':'Trung vị tăng trưởng sản lượng và diện tích âm; biến động trung vị cao hơn toàn population',
            'DISTINCT_PROFILE':'Không khớp ba mô tả ưu tiên; giữ mô tả khác biệt'}[evidence['rule_branch']]
    return branch+'. '+median_context(evidence)+' Mô tả lịch sử; nhãn không phải kiểm định membership.'


class API:
    def __init__(self):
        self.url=os.environ.get('METABASE_URL','http://127.0.0.1:3000').rstrip('/')
        key=os.environ.get('METABASE_API_KEY'); session=os.environ.get('METABASE_SESSION')
        self.headers={'Content-Type':'application/json'}
        if key: self.headers['X-API-Key']=key
        elif session: self.headers['X-Metabase-Session']=session
        else: raise RuntimeError('Set METABASE_API_KEY or METABASE_SESSION')
    def call(self,method,path,data=None):
        request=Request(self.url+'/api/'+path,data=None if data is None else json.dumps(data,ensure_ascii=False).encode(),headers=self.headers,method=method)
        with urlopen(request,timeout=90) as response: return json.load(response)


def normalized_query(query):
    """Metabase may rewrite legacy native queries to MBQL v5 on persistence."""
    stages=query.get('stages')
    if stages is not None:
        if len(stages)!=1 or stages[0].get('lib/type')!='mbql.stage/native': return query
        stage=stages[0]
        return {'type':'native','database':query['database'],
                'native':{'query':stage['native'],'template-tags':{t['name']:t for t in stage.get('template-tags',[])}}}
    return query


def card_matches(actual,expected):
    return all((normalized_query(actual.get(k,{}))==normalized_query(v) if k=='dataset_query'
                else actual.get(k)==v) for k,v in expected.items())


def provision(api,specs,database_id,mode):
    dashboards=api.call('GET','dashboard')
    matches=[d for d in dashboards if d.get('name') in [TITLE,LEGACY_TITLE] and d.get('description')==OWNER]
    if len(matches)>1: raise RuntimeError('Duplicate owned dashboards; manual review required')
    if not matches:
        if mode=='verify': raise RuntimeError('Owned dashboard missing')
        if len(specs)==2: raise RuntimeError('Failure state only updates an existing owned dashboard')
        dashboard=api.call('POST','dashboard',{'name':TITLE,'description':OWNER,'parameters':[]})
    else: dashboard=api.call('GET',f"dashboard/{matches[0]['id']}")
    dashboard_id=dashboard['id']
    if dashboard.get('name')!=TITLE:
        if mode=='verify': raise RuntimeError('Dashboard title differs')
        api.call('PUT',f'dashboard/{dashboard_id}',{'name':TITLE})
    existing=api.call('GET',f'dashboard/{dashboard_id}').get('dashcards',[])
    by_name={d['card']['name']:d for d in existing if d.get('card_id') and d.get('card')}
    if any(d.get('card_id') and d.get('card') and d['card'].get('description','').split('\n')[0]!=OWNER for d in existing):
        raise RuntimeError('Dashboard contains an unowned card; refuse mutation')
    parameter=commodity_parameter()
    layout=[]
    for i,spec in enumerate(specs):
        if 'text' in spec:
            text_row=(0 if i==0 else 6) if len(specs)==2 else 24
            payload=dict(id=-(i+1),card_id=None,row=text_row,col=0,size_x=24,size_y=6,
                         parameter_mappings=[{'parameter_id':'commodity','target':['text-tag','commodity']}],visualization_settings={'text':spec['text'],'virtual_card':{'display':'text','name':spec['name'],'dataset_query':{},'visualization_settings':{}}})
            old_text=[d for d in existing if not d.get('card_id') and d.get('visualization_settings',{}).get('virtual_card',{}).get('name')==spec['name']]
            if old_text: payload['id']=old_text[0]['id']
            layout.append(payload); continue
        body=dict(name=spec['name'],description=OWNER+'\n'+spec.get('description',''),display=spec['display'],
                  visualization_settings=spec['visualization_settings'],dataset_query={'type':'native','database':database_id,
                  'native':{'query':spec['sql'],'template-tags':{'commodity':{'id':'commodity','name':'commodity','display-name':'Mặt hàng','type':'text','required':True,'default':'Cà phê'}}}})
        # Position reuse can alias the failure limits card with a restored chart.
        # Stable owned names identify cards; retired questions remain historical.
        old=by_name.get(spec['name'])
        if mode=='verify':
            if not old: raise RuntimeError('Card missing: '+spec['name'])
            actual=api.call('GET',f"card/{old['card_id']}")
            if not card_matches(actual,body): raise RuntimeError('Card differs: '+spec['name'])
            response=api.call('POST',f"card/{old['card_id']}/query",{'parameters':[{'id':'commodity','type':'category','target':['variable',['template-tag','commodity']],'value':'Cà phê'}]})
            if response.get('error') or response.get('status')=='failed': raise RuntimeError('Card query failed: '+spec['name'])
            card_id=old['card_id']
        elif old:
            actual=api.call('GET',f"card/{old['card_id']}")
            if not card_matches(actual,body): api.call('PUT',f"card/{old['card_id']}",body)
            card_id=old['card_id']
        else: card_id=api.call('POST','card',body)['id']
        row,col,sx,sy=([(0,0,24,6),(6,0,24,6)] if len(specs)==2 else [(0,0,24,5),(5,0,12,7),(5,12,12,7),(12,0,24,5),(17,0,24,6),(23,0,24,5)])[i]
        layout.append(dict(id=old['id'] if old else -(i+1),card_id=card_id,row=row,col=col,size_x=sx,size_y=sy,
            parameter_mappings=[{'parameter_id':'commodity','card_id':card_id,'target':['variable',['template-tag','commodity']]}],visualization_settings={'card.description':spec.get('description','')}))
    if mode=='verify':
        if len(existing)!=len(specs) or dashboard.get('parameters')!=[parameter]: raise RuntimeError('Invalid layout/filter')
        fields=['card_id','row','col','size_x','size_y','parameter_mappings','visualization_settings']
        expected={c['id']:c for c in layout}
        for actual in existing:
            wanted=expected.get(actual['id'])
            if wanted is None or any(actual.get(k)!=wanted[k] for k in fields): raise RuntimeError('Layout/text differs')
    else:
        def normalize(items):
            return [{k:v for k,v in d.items() if k in ['id','card_id','row','col','size_x','size_y','parameter_mappings','visualization_settings']} for d in items]
        if dashboard.get('parameters')!=[parameter] or sorted(normalize(existing),key=lambda c:c['id'])!=sorted(normalize(layout),key=lambda c:c['id']):
            api.call('PUT',f'dashboard/{dashboard_id}',{'parameters':[parameter],'dashcards':layout})
    return {'dashboard_id':dashboard_id,'card_ids':[c['card_id'] for c in layout if c['card_id']], 'mode':mode}


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--run-dir'); parser.add_argument('--database-id',type=int)
    parser.add_argument('--mode',choices=['dry-run','verify','apply','inventory'],default='dry-run')
    args=parser.parse_args()
    if args.mode=='inventory':
        api=API(); dashboards=api.call('GET','dashboard'); cards_all=api.call('GET','card')
        usage={}
        for d in dashboards:
            detail=api.call('GET',f"dashboard/{d['id']}")
            for c in detail.get('dashcards',[]): usage.setdefault(c.get('card_id'),[]).append(d['id'])
        terms=['market_risk','robusta_price','xgboost','logistic','expected loss','forecast']
        print(json.dumps([dict(id=c['id'],name=c['name'],dashboard_ids=usage.get(c['id'],[]),decision='RETAIN_PENDING_OWNERSHIP_REVIEW') for c in cards_all if any(t in json.dumps(c).lower() for t in terms)],ensure_ascii=False,indent=2)); return
    if not args.run_dir: parser.error('--run-dir required')
    m=verify_run(args.run_dir); root=Path(args.run_dir)
    feasibility=json.loads((root/'feasibility_report.json').read_text())
    m['historical_window']=f"{feasibility['window_start_year']}–{feasibility['window_end_year']}"
    success=m['run_status']=='SUCCESS'
    specs=cards(m,pd.read_csv(root/'country_commodity_profiles.csv',dtype={'country_m49_code':str}) if success else pd.DataFrame(),pd.read_csv(root/'vietnam_competitor_context.csv',dtype={'country_m49_code':str}) if success else pd.DataFrame())
    if args.mode=='dry-run': print(json.dumps(specs,ensure_ascii=False,indent=2)); return
    if not args.database_id: parser.error('--database-id required')
    print(json.dumps(provision(API(),specs,args.database_id,args.mode)))


if __name__=='__main__': main()
