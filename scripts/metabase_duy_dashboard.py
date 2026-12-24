#!/usr/bin/env python3
"""Create/update the F03/F07/F08 dashboard through Metabase API.
Usage: MB_API_KEY=... python3 scripts/metabase_duy_dashboard.py --apply
Default: validate queries without writes. Original state is backed up before apply.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

BASE = (os.getenv('METABASE_URL') or os.getenv('MB_BASE_URL') or 'http://localhost:3000').rstrip('/')
TITLE = 'Giá nông sản, tồn kho và bối cảnh kinh tế vĩ mô'
CARD_IDS = {40,41,42,43,44,45,46,47,48,49,50,51,52,53,54,55,56,57,58,59,60}
S = 'iceberg.gold_semantic.'
SERIES = {
    'PINK:coffee_arabica_price:MONTH:USD/KG': 'Cà phê Arabica',
    'PINK:coffee_robusta_price:MONTH:USD/KG': 'Cà phê Robusta',
    'PINK:rubber_rss3_price:MONTH:USD/KG': 'Cao su RSS3',
    'PINK:rubber_tsr20_price:MONTH:USD/KG': 'Cao su TSR20',
}
PRICE_CASE = 'CASE s.series_code ' + ' '.join("WHEN '%s' THEN '%s'" % p for p in SERIES.items()) + ' END'
SERIES_IN = '(' + ','.join("'%s'" % k for k in SERIES) + ')'
PRICE_FROM = f'''FROM {S}fact_price f
JOIN {S}dim_price_series s ON f.price_series_key=s.price_series_key
JOIN {S}dim_period p ON f.period_key=p.period_key'''
PRICE_FILTER = f'''f.is_canonical AND p.period_type='MONTH'
AND s.series_code IN {SERIES_IN} AND s.native_unit_code='USD/kg'
AND s.native_currency_code='USD' AND f.price_amount_native IS NOT NULL'''
STOCK_FROM = f'''FROM {S}fact_coffee_stock f
JOIN {S}dim_country c ON f.country_key=c.country_key
JOIN {S}dim_period p ON f.period_key=p.period_key'''
MACRO_FROM = f'''FROM {S}fact_macro_indicator f
JOIN {S}dim_country c ON f.country_key=c.country_key
JOIN {S}dim_period p ON f.period_key=p.period_key
JOIN {S}dim_macro_indicator i ON f.macro_indicator_key=i.macro_indicator_key'''


class API:
    def __init__(self):
        self.key = os.getenv('METABASE_API_KEY') or os.getenv('MB_API_KEY')
        if not self.key:
            raise ValueError('MB_API_KEY is required; never embed credentials in this file')

    def call(self, method, path, body=None):
        req = Request(BASE + '/api/' + path, data=None if body is None else json.dumps(body).encode(),
                      headers={'X-API-Key': self.key, 'Content-Type': 'application/json'}, method=method)
        try:
            with urlopen(req, timeout=180) as response:
                raw = response.read()
                return json.loads(raw) if raw else {}
        except HTTPError as exc:
            raise RuntimeError(str(exc.code) + ': ' + exc.read().decode()[:2500]) from exc

    def dataset(self, db, sql):
        r = self.call('POST', 'dataset', {'database': db, 'type': 'native',
                     'native': {'query': sql, 'template-tags': {}}})
        if r.get('status') not in (None, 'completed') or r.get('error'):
            raise RuntimeError(str(r.get('error') or r.get('status'))[:300])
        return r['data']


def card(cid, title, sql, display, tab, box, dimensions=None, metrics=None, description=''):
    settings = {}
    if dimensions:
        settings.update({'graph.dimensions': dimensions, 'graph.metrics': metrics,
                         'graph.show_values': False, 'graph.show_goal': False})
    return dict(id=cid, name=title, sql=sql, display=display, tab=tab, box=box,
                settings=settings, description=description)


def catalog(api, db):
    # Only use complete, unique monthly observations for common annual comparison.
    complete = api.dataset(db, f'''SELECT p.calendar_year, s.series_code, COUNT(*) AS n,
        COUNT(DISTINCT p.calendar_month) AS months {PRICE_FROM} WHERE {PRICE_FILTER}
        GROUP BY 1,2 HAVING COUNT(*)=12 AND COUNT(DISTINCT p.calendar_month)=12''')['rows']
    years = {k: {int(r[0]) for r in complete if r[1] == k} for k in SERIES}
    common = set.intersection(*years.values())
    current = max(common)
    prior = current-1
    if prior not in common:
        raise ValueError('No consecutive complete common price years')
    stocks = api.dataset(db, f'''SELECT p.crop_year_label, CAST(f.ending_stock_tonnes AS DOUBLE)
        {STOCK_FROM} WHERE f.is_canonical AND c.m49_code='704'
        AND p.period_type='CROP_YEAR' AND f.scenario_code='ACTUAL'
        AND f.ending_stock_tonnes IS NOT NULL ORDER BY p.crop_year_label DESC''')['rows']
    if len(stocks)<2 or len({r[0] for r in stocks}) != len(stocks):
        raise ValueError('Stock year grain missing/duplicated')
    stock_year, prev_stock = stocks[0][0], stocks[1][0]
    if int(stock_year[:4])-int(prev_stock[:4]) != 1:
        raise ValueError('Stock comparison years are not consecutive')
    forecast = api.dataset(db, f'''SELECT MAX(p.crop_year_label) {STOCK_FROM}
        WHERE f.is_canonical AND f.scenario_code='FORECAST' AND p.period_type='CROP_YEAR'
        AND f.ending_stock_tonnes IS NOT NULL''')['rows'][0][0]
    latest = {}
    for key in ['NY.GDP.MKTP.CD','NY.GDP.MKTP.KD.ZG','FP.CPI.TOTL.ZG','PA.NUS.FCRF']:
        latest[key] = int(api.dataset(db, f'''SELECT MAX(p.calendar_year) {MACRO_FROM}
            WHERE c.m49_code='704' AND p.period_type='YEAR' AND f.is_canonical
            AND i.indicator_code='{key}' AND f.indicator_value IS NOT NULL''')['rows'][0][0])
    end = max(latest.values())
    price_years = f'p.calendar_year BETWEEN {prior} AND {current}'
    annual = f'''SELECT p.calendar_year AS yr,s.series_code AS code,
        AVG(CAST(f.price_amount_native AS DOUBLE)) AS price {PRICE_FROM}
        WHERE {PRICE_FILTER} AND {price_years} GROUP BY 1,2
        HAVING COUNT(*)=12 AND COUNT(DISTINCT p.calendar_month)=12'''
    cards = []
    def add(*args, **kw):cards.append(card(*args, **kw))
    for cid, code, label, col in [(50,list(SERIES)[1],'Robusta',0),(51,list(SERIES)[0],'Arabica',8)]:
        add(cid,f'{label} {current} · USD/kg',f'''WITH annual AS ({annual})
            SELECT ROUND(price,2) AS "Giá bình quân (USD/kg)" FROM annual
            WHERE yr={current} AND code='{code}' ''','scalar',4,(2,col,8,3),
            description=f'Bình quân 12 quan sát tháng năm {current}; giá trị gốc của nguồn Pink Sheet.')
    add(52,f'Robusta {current}/{prior} · %',f'''WITH annual AS ({annual})
        SELECT ROUND(100*(MAX(CASE WHEN yr={current} THEN price END)/
          NULLIF(MAX(CASE WHEN yr={prior} THEN price END),0)-1),2) AS "Thay đổi (%)"
        FROM annual WHERE code='{list(SERIES)[1]}' ''','scalar',4,(2,16,8,3))
    add(40,'Giá thế giới · 2015–%s'%current,f'''SELECT p.period_start_date AS "Tháng",
        {PRICE_CASE} AS "Chuỗi giá", CAST(f.price_amount_native AS DOUBLE) AS "Giá (USD/kg)"
        {PRICE_FROM} WHERE {PRICE_FILTER} AND p.calendar_year BETWEEN 2015 AND {current}
        ORDER BY 1,2''','line',4,(5,0,12,7),['Tháng','Chuỗi giá'],['Giá (USD/kg)'])
    add(41,'Giá cà phê nội địa · VND/kg',f'''SELECT p.period_start_date AS "Tháng",
        COALESCE(g.geography_name,s.series_code) AS "Địa phương",
        CAST(f.price_amount_native AS DOUBLE) AS "Giá (VND/kg)"
        {PRICE_FROM} LEFT JOIN {S}dim_geography g ON f.geography_key=g.geography_key
        WHERE f.is_canonical AND s.price_type='LOCAL' AND s.native_currency_code='VND'
        AND s.native_unit_code IN ('Đồng/kg','VND/kg') AND s.canonical_unit_code='VND/kg' AND s.frequency_code='MONTH' AND p.period_type='MONTH'
        AND p.calendar_year BETWEEN 2015 AND {current} AND f.price_amount_native IS NOT NULL
        ORDER BY 1,2''','line',4,(5,12,12,7),['Tháng','Địa phương'],['Giá (VND/kg)'])
    add(42,'Robusta · thay đổi so với tháng trước',f'''WITH prices AS (
        SELECT p.period_start_date AS month,CAST(f.price_amount_native AS DOUBLE) AS price,
         LAG(p.period_start_date) OVER(ORDER BY p.period_start_date) AS previous_month,
         LAG(CAST(f.price_amount_native AS DOUBLE)) OVER(ORDER BY p.period_start_date) AS previous_price
         {PRICE_FROM} WHERE {PRICE_FILTER} AND s.series_code='{list(SERIES)[1]}')
        SELECT month AS "Tháng",CASE WHEN date_diff('month',previous_month,month)=1 AND previous_price>0
        THEN 100*(price/previous_price-1) END AS "Thay đổi (%)"
        FROM prices WHERE month BETWEEN DATE '{current-2}-01-01' AND DATE '{current}-12-01' ORDER BY 1''',
        'bar',4,(12,0,12,6),['Tháng'],['Thay đổi (%)'])
    alias = 'CASE code ' + ' '.join("WHEN '%s' THEN '%s'" % p for p in SERIES.items()) + ' END'
    add(53,f'Giá thế giới · {prior} và {current}',f'''WITH annual AS ({annual})
        SELECT {alias} AS "Chuỗi giá",ROUND(MAX(CASE WHEN yr={prior} THEN price END),2) AS "{prior} (USD/kg)",
        ROUND(MAX(CASE WHEN yr={current} THEN price END),2) AS "{current} (USD/kg)",
        ROUND(100*(MAX(CASE WHEN yr={current} THEN price END)/NULLIF(MAX(CASE WHEN yr={prior} THEN price END),0)-1),2)
        AS "Thay đổi (%)" FROM annual GROUP BY code ORDER BY code''','table',4,(12,12,12,6))
    add(54,f'Việt Nam · {stock_year} · tấn',f'''SELECT CAST(f.ending_stock_tonnes AS DOUBLE) AS "Tồn kho cuối vụ (tấn)"
        {STOCK_FROM} WHERE f.is_canonical AND c.m49_code='704' AND f.scenario_code='ACTUAL'
        AND p.crop_year_label='{stock_year}' ''','scalar',5,(2,0,8,3))
    add(55,'Thay đổi so với vụ trước · %',f'''SELECT ROUND(100*(MAX(CASE WHEN p.crop_year_label='{stock_year}'
        THEN CAST(f.ending_stock_tonnes AS DOUBLE) END)/NULLIF(MAX(CASE WHEN p.crop_year_label='{prev_stock}'
        THEN CAST(f.ending_stock_tonnes AS DOUBLE) END),0)-1),2) AS "Thay đổi (%)"
        {STOCK_FROM} WHERE f.is_canonical AND c.m49_code='704' AND f.scenario_code='ACTUAL'
        AND p.period_type='CROP_YEAR' AND p.crop_year_label IN ('{stock_year}','{prev_stock}')''','scalar',5,(2,8,8,3),
        description=f'So sánh ACTUAL {stock_year} với {prev_stock}; không cộng tồn kho qua niên vụ.')
    add(56,f'Dự báo {forecast} · số nước',f'''SELECT COUNT(DISTINCT f.country_key) AS "Quốc gia có số liệu"
        {STOCK_FROM} WHERE f.is_canonical AND f.scenario_code='FORECAST' AND p.crop_year_label='{forecast}'
        AND f.ending_stock_tonnes IS NOT NULL''','scalar',5,(2,16,8,3))
    add(43,'Việt Nam · tồn kho thực tế cuối niên vụ',f'''SELECT p.crop_year_label AS "Niên vụ",
        CAST(f.ending_stock_tonnes AS DOUBLE) AS "Tồn kho (tấn)" {STOCK_FROM}
        WHERE f.is_canonical AND c.m49_code='704' AND p.period_type='CROP_YEAR'
        AND f.scenario_code='ACTUAL' ORDER BY 1''','bar',5,(5,0,12,7),['Niên vụ'],['Tồn kho (tấn)'])
    add(44,f'Dự báo từ nguồn · {forecast}',f'''SELECT c.country_name AS "Quốc gia",
        CAST(f.ending_stock_tonnes AS DOUBLE) AS "Tồn kho dự báo (tấn)" {STOCK_FROM}
        WHERE f.is_canonical AND f.scenario_code='FORECAST' AND p.period_type='CROP_YEAR'
        AND p.crop_year_label='{forecast}' ORDER BY 2 DESC''','row',5,(5,12,12,7),['Quốc gia'],['Tồn kho dự báo (tấn)'],
        description='FORECAST của dữ liệu nguồn, không phải mô hình của nhóm. Không đại diện tồn kho toàn thế giới.')
    add(45,'Chi tiết kiểm chứng · quy đổi tồn kho',f'''SELECT p.crop_year_label AS "Niên vụ",
        CAST(f.ending_stock_thousand_bags AS DOUBLE) AS "Nghìn bao",CAST(f.bag_weight_kg AS DOUBLE) AS "kg/bao",
        CAST(f.ending_stock_tonnes AS DOUBLE) AS "Tồn kho (tấn)",
        CAST(f.ending_stock_thousand_bags*f.bag_weight_kg AS DOUBLE) AS "Quy đổi (tấn)"
        {STOCK_FROM} WHERE c.m49_code='704' AND f.is_canonical AND p.period_type='CROP_YEAR'
        AND f.scenario_code='ACTUAL' ORDER BY 1 DESC''','table',5,(17,0,24,4))
    def macro_sql(code,alias,scale=1,only=None):
        return f'''SELECT CAST(p.calendar_year AS VARCHAR) AS "Năm",
         CAST(f.indicator_value AS DOUBLE)/{scale} AS "{alias}" {MACRO_FROM}
         WHERE c.m49_code='704' AND p.period_type='YEAR' AND f.is_canonical
         AND i.indicator_code='{code}' AND p.calendar_year BETWEEN 2015 AND {end}
         AND f.indicator_value IS NOT NULL '''+(f'AND p.calendar_year={only} ' if only else '')+'ORDER BY p.calendar_year'
    specs=[(46,'NY.GDP.MKTP.CD','GDP danh nghĩa · tỷ USD','GDP (tỷ USD)',1e9,(5,0,12,6)),
           (47,'NY.GDP.MKTP.KD.ZG','Tăng trưởng GDP thực · %','Tăng trưởng (%)',1,(5,12,12,6)),
           (48,'FP.CPI.TOTL.ZG','Lạm phát CPI · %','Lạm phát (%)',1,(11,0,12,6)),
           (49,'PA.NUS.FCRF',f'Tỷ giá bình quân · đến {latest["PA.NUS.FCRF"]}','Tỷ giá (VND/USD)',1,(11,12,12,6))]
    for cid,code,title,alias,scale,box in specs:
        add(cid,title,macro_sql(code,alias,scale),'line',6,box,['Năm'],[alias])
    for cid,code,label,scale,col in [(57,'NY.GDP.MKTP.CD','GDP · tỷ USD',1e9,0),
            (58,'NY.GDP.MKTP.KD.ZG','Tăng trưởng thực · %',1,8),(59,'FP.CPI.TOTL.ZG','Lạm phát CPI · %',1,16)]:
        year=latest[code]
        add(cid,f'{label} · {year}',f'''SELECT ROUND(CAST(f.indicator_value AS DOUBLE)/{scale},2) AS "Giá trị"
         {MACRO_FROM} WHERE c.m49_code='704' AND p.period_type='YEAR' AND f.is_canonical
         AND i.indicator_code='{code}' AND p.calendar_year={year}''','scalar',6,(2,col,8,3))
    add(60,'Bối cảnh vĩ mô · các năm gần nhất',f'''SELECT CAST(p.calendar_year AS VARCHAR) AS "Năm",
        ROUND(MAX(CASE WHEN i.indicator_code='NY.GDP.MKTP.CD' THEN CAST(f.indicator_value AS DOUBLE)/1e9 END),2) AS "GDP (tỷ USD)",
        ROUND(MAX(CASE WHEN i.indicator_code='NY.GDP.MKTP.KD.ZG' THEN CAST(f.indicator_value AS DOUBLE) END),2) AS "Tăng trưởng thực (%)",
        ROUND(MAX(CASE WHEN i.indicator_code='FP.CPI.TOTL.ZG' THEN CAST(f.indicator_value AS DOUBLE) END),2) AS "CPI (%)",
        ROUND(MAX(CASE WHEN i.indicator_code='PA.NUS.FCRF' THEN CAST(f.indicator_value AS DOUBLE) END),2) AS "VND/USD"
        {MACRO_FROM} WHERE c.m49_code='704' AND p.period_type='YEAR' AND f.is_canonical
        AND p.calendar_year BETWEEN {end-4} AND {end} GROUP BY p.calendar_year ORDER BY p.calendar_year DESC''','table',6,(19,0,24,5))
    missing_vn = api.dataset(db,f'''SELECT COUNT(*) {STOCK_FROM} WHERE f.is_canonical AND c.m49_code='704'
        AND f.scenario_code='FORECAST' AND p.crop_year_label='{forecast}' ''')['rows'][0][0] == 0
    vn_note = f'Chưa có FORECAST Việt Nam vụ {forecast}; không suy ra tồn kho Việt Nam sẽ tăng hoặc giảm.' if missing_vn else 'FORECAST là số liệu từ nguồn; đọc riêng với ACTUAL.'
    notes = [
        (4,0,2,f'**Giá cà phê và cao su biến động thế nào?** So sánh năm đầy đủ {current} với {prior}; mỗi chuỗi có đủ 12 tháng.'),
        (4,18,2,f'**Phạm vi:** biểu đồ chính 2015–{current}; giá thế giới USD/kg, nội địa VND/kg. Không quy đổi tiền tệ hoặc suy quan hệ nhân quả. Năm sau chưa đầy đủ không dùng tính KPI năm.'),
        (5,0,2,f'**Tồn kho Việt Nam thay đổi thế nào?** ACTUAL mới nhất {stock_year}; so với {prev_stock}. Tồn kho là số dư cuối vụ.'),
        (5,12,3,f'**Giới hạn dự báo:** {vn_note} Tập quốc gia hiển thị không đại diện thế giới. Đây là dự báo từ nguồn, không phải dự báo ML của nhóm.'),
        (5,15,2,'**Cách dùng:** đối chiếu niên vụ và phạm vi trước khi so sánh. Bảng dưới chỉ kiểm chứng: nghìn bao × kg/bao = tấn; không cộng tồn kho xuyên thời gian.'),
        (6,0,2,f'**Bối cảnh kinh tế Việt Nam thay đổi ra sao?** Giai đoạn 2015–{end}; KPI dùng năm gần nhất riêng từng chỉ tiêu.'),
        (6,17,2,f'**Giới hạn:** tỷ giá đến {latest["PA.NUS.FCRF"]}; ô trống là chưa có dữ liệu. Tỷ giá năm không dùng thay tỷ giá tháng; GDP danh nghĩa khác tăng trưởng GDP thực. Biểu đồ không chứng minh nguyên nhân biến động giá.'),
    ]
    # Compact presentation layout at 1920x1080; supporting tables stay last.
    boxes = {40:(3,0,12,6),41:(3,12,12,6),42:(9,0,12,6),53:(9,12,12,6),
             43:(3,0,12,7),44:(3,12,12,7),45:(14,0,24,4),
             46:(3,0,12,5),47:(3,12,12,5),48:(8,0,12,5),49:(8,12,12,5),60:(15,0,24,4)}
    for c in cards:
        if c['display']=='scalar':
            _,col,w,_=c['box'];c['box']=(1,col,w,2)
        else:c['box']=boxes[c['id']]
    positions={(4,18):(15,2),(5,12):(10,2),(5,15):(12,2),(6,17):(13,2)}
    notes=[(tab,0,1,text) if row==0 else (tab,*positions[(tab,row)],text)
           for tab,row,h,text in notes]
    occupied=[]
    for c in cards:
        row,col,w,h=c['box'];occupied.append((c['tab'],row,col,w,h))
    occupied += [(tab,row,0,24,h) for tab,row,h,_ in notes]
    for index,a in enumerate(occupied):
        for b in occupied[index+1:]:
            assert not (a[0]==b[0] and a[1]<b[1]+b[4] and b[1]<a[1]+a[4]
                        and a[2]<b[2]+b[3] and b[2]<a[2]+a[3]), 'Overlapping layout'
    assert {c['id'] for c in cards}==CARD_IDS
    extra,extra_notes=analytical_extensions(api,db,current,stock_year,forecast,latest)
    # Keep the stock conversion check below the analytical change chart.
    next(c for c in cards if c['id']==45)['box']=(22,0,24,4)
    cards += extra;notes += extra_notes
    return cards,notes


def analytical_extensions(api,db,current,stock_year,forecast,latest):
    """Read-only analytical comparisons; independent series are aggregated before joins."""
    end=current
    # World reference prices and local prices are separate series with native units.
    # Indexing permits relative-change comparison, never currency conversion or margins.
    monthly=f'''SELECT p.period_start_date dt,
      CASE WHEN s.series_code='PINK:coffee_robusta_price:MONTH:USD/KG' THEN 'Robusta thế giới · USD/kg'
           ELSE COALESCE(g.geography_name,s.series_code)||' · VND/kg' END label,
      CAST(f.price_amount_native AS DOUBLE) v
      {PRICE_FROM} LEFT JOIN {S}dim_geography g ON f.geography_key=g.geography_key
      WHERE f.is_canonical AND p.period_type='MONTH' AND f.price_amount_native>0
      AND p.calendar_year BETWEEN {end-3} AND {end}
      AND (s.series_code='PINK:coffee_robusta_price:MONTH:USD/KG'
           OR (s.price_type='LOCAL' AND s.native_currency_code='VND'
               AND s.native_unit_code IN ('Đồng/kg','VND/kg') AND s.canonical_unit_code='VND/kg'))'''
    index_sql=f'''WITH b AS ({monthly}), paired AS (
        SELECT b.dt,b.label,b.v,base.v base FROM b JOIN b base ON b.label=base.label
        AND base.dt=DATE '{end-2}-01-01')
      SELECT dt AS "Tháng",label AS "Chuỗi quan sát",100*v/base AS "Chỉ số (gốc = 100)"
      FROM paired WHERE dt BETWEEN DATE '{end-2}-01-01' AND DATE '{end}-12-01' ORDER BY 1,2'''
    volatility_sql=f'''WITH b AS (SELECT s.series_code,p.period_start_date dt,
       CAST(f.price_amount_native AS DOUBLE) v,
       LAG(CAST(f.price_amount_native AS DOUBLE)) OVER(PARTITION BY s.series_code ORDER BY p.period_start_date) prev,
       LAG(p.period_start_date) OVER(PARTITION BY s.series_code ORDER BY p.period_start_date) prev_dt
       {PRICE_FROM} WHERE {PRICE_FILTER})
       SELECT CASE series_code '''+' '.join("WHEN '%s' THEN '%s'" % item for item in SERIES.items())+f''' END AS "Chuỗi giá",
       STDDEV_SAMP(100*LN(v/prev)) AS "Độ lệch chuẩn log-change (%)",COUNT(*) AS "Số thay đổi tháng"
       FROM b WHERE dt BETWEEN DATE '{end-2}-01-01' AND DATE '{end}-12-01'
       AND v>0 AND prev>0 AND date_diff('month',prev_dt,dt)=1 GROUP BY series_code ORDER BY 2 DESC'''
    trade=f'''SELECT p.calendar_year yr,
      SUM(CAST(f.trade_value_usd AS DOUBLE))/NULLIF(SUM(CAST(f.trade_quantity_tonnes AS DOUBLE)),0) v
      FROM {S}trade_total_canonical f JOIN {S}dim_period p ON f.period_key=p.period_key
      JOIN {S}dim_country r ON f.reporter_country_key=r.country_key
      JOIN {S}dim_commodity c ON f.commodity_key=c.commodity_key
      WHERE r.m49_code='704' AND c.commodity_code='COFFEE' AND p.period_type='YEAR'
      AND f.trade_flow_code='EXPORT' AND f.statistical_scope_code='SOURCE_TOTAL'
      AND f.record_source_code='faostat_tcl_trade_coffee'
      AND f.trade_quantity_tonnes>0 AND f.trade_value_usd IS NOT NULL GROUP BY 1'''
    trade_end=int(api.dataset(db,f'SELECT MAX(yr) FROM ({trade})')['rows'][0][0])
    reference=f'''SELECT p.calendar_year yr,{PRICE_CASE} label,
       AVG(CAST(f.price_amount_native AS DOUBLE)) v {PRICE_FROM}
       WHERE {PRICE_FILTER} AND s.series_code IN ('{list(SERIES)[0]}','{list(SERIES)[1]}')
       GROUP BY p.calendar_year,s.series_code HAVING COUNT(*)=12 AND COUNT(DISTINCT p.calendar_month)=12'''
    trade_sql=f'''WITH t AS ({trade}),r AS ({reference}), combined AS (
      SELECT yr,'USD/tấn xuất khẩu cà phê · FAOSTAT' label,v FROM t
      UNION ALL SELECT yr,label||' · giá tham chiếu' label,v FROM r),
      change AS (SELECT yr,label,v,LAG(v) OVER(PARTITION BY label ORDER BY yr) prev,
        LAG(yr) OVER(PARTITION BY label ORDER BY yr) prev_yr FROM combined)
      SELECT CAST(yr AS VARCHAR) AS "Năm",label AS "Chỉ tiêu",
       100*(v/prev-1) AS "Thay đổi so với năm trước (%)"
      FROM change WHERE yr BETWEEN {trade_end-4} AND {trade_end} AND prev>0 AND yr-prev_yr=1 ORDER BY yr,label'''
    stock_sql=f'''WITH b AS (SELECT p.crop_year_label cy,CAST(f.ending_stock_tonnes AS DOUBLE) stock
      {STOCK_FROM} WHERE f.is_canonical AND c.m49_code='704' AND f.scenario_code='ACTUAL'
      AND p.period_type='CROP_YEAR' AND f.ending_stock_tonnes IS NOT NULL),
      delta AS (SELECT cy,stock,LAG(cy) OVER(ORDER BY cy) prev_cy,LAG(stock) OVER(ORDER BY cy) prev_stock FROM b)
      SELECT cy AS "Niên vụ",stock-prev_stock AS "Thay đổi tồn kho (tấn)",stock AS "Tồn kho cuối vụ (tấn)"
      FROM delta WHERE CAST(SUBSTR(cy,1,4) AS INTEGER)-CAST(SUBSTR(prev_cy,1,4) AS INTEGER)=1 ORDER BY cy'''
    fx_end=latest['PA.NUS.FCRF']
    fx=f'''SELECT p.calendar_year yr,'Tỷ giá bình quân VND/USD' label,CAST(f.indicator_value AS DOUBLE) v
      {MACRO_FROM} WHERE c.m49_code='704' AND p.period_type='YEAR' AND f.is_canonical
      AND i.indicator_code='PA.NUS.FCRF' AND f.indicator_value>0'''
    # Annualize native prices independently. Do not convert monthly prices using annual FX.
    annual_prices=f'''SELECT p.calendar_year yr,
       CASE WHEN s.series_code='PINK:coffee_robusta_price:MONTH:USD/KG' THEN 'Robusta thế giới · USD/kg'
            ELSE COALESCE(g.geography_name,s.series_code)||' · VND/kg' END label,
       AVG(CAST(f.price_amount_native AS DOUBLE)) v
       {PRICE_FROM} LEFT JOIN {S}dim_geography g ON f.geography_key=g.geography_key
       WHERE f.is_canonical AND p.period_type='MONTH' AND f.price_amount_native>0
       AND (s.series_code='PINK:coffee_robusta_price:MONTH:USD/KG' OR
            (s.price_type='LOCAL' AND s.native_currency_code='VND' AND s.native_unit_code IN ('Đồng/kg','VND/kg')))
       GROUP BY p.calendar_year,s.series_code,g.geography_name
       HAVING COUNT(*)=12 AND COUNT(DISTINCT p.calendar_month)=12'''
    fx_sql=f'''WITH combined AS ({fx} UNION ALL {annual_prices}),
      change AS (SELECT yr,label,v,LAG(v) OVER(PARTITION BY label ORDER BY yr) prev,
        LAG(yr) OVER(PARTITION BY label ORDER BY yr) prev_yr FROM combined)
      SELECT CAST(yr AS VARCHAR) AS "Năm",label AS "Chỉ tiêu",100*(v/prev-1) AS "Thay đổi (%)"
      FROM change WHERE yr BETWEEN {fx_end-4} AND {fx_end} AND prev>0 AND yr-prev_yr=1 ORDER BY yr,label'''
    extra=[
      card(-201,f'Giá tương đối · 01/{end-2}=100',index_sql,'line',4,(19,0,12,7),
           ['Tháng','Chuỗi quan sát'],['Chỉ số (gốc = 100)'],
           'Giá tháng chia giá tháng 1 năm gốc ×100; chỉ so sánh biến động tương đối. Không đổi tiền, không suy biên lợi nhuận hay truyền dẫn giá.'),
      card(-202,f'Chuỗi nào biến động mạnh hơn · {end-2}–{end}',volatility_sql,'row',4,(19,12,12,7),
           ['Chuỗi giá'],['Độ lệch chuẩn log-change (%)'],
           'Độ lệch chuẩn mẫu của 100×ln(giá tháng/giá tháng trước), cùng cửa sổ và tháng liên tiếp. Không phải mức tăng giá hoặc dự báo rủi ro.'),
      card(-203,f'Giá tham chiếu và USD/tấn xuất khẩu · đến {trade_end}',trade_sql,'line',4,(26,0,24,7),
           ['Năm','Chỉ tiêu'],['Thay đổi so với năm trước (%)'],
           'Đối chiếu F03 với F04 sau tổng hợp độc lập theo năm. USD/tấn = tổng kim ngạch / tổng lượng cùng phạm vi FAOSTAT; khác định nghĩa, quy cách và cơ cấu với giá tham chiếu. Không tính premium, margin hoặc tác động nhân quả.'),
      card(-204,'Việt Nam · tồn kho tăng hay giảm giữa hai vụ?',stock_sql,'bar',5,(14,0,24,6),
           ['Niên vụ'],['Thay đổi tồn kho (tấn)'],
           'Tồn kho cuối vụ trừ cuối vụ trước khi niên vụ liên tiếp. Đây là thay đổi số dư, không phải sản lượng/tiêu dùng/xuất khẩu hay đồng nhất thức cân đối nguồn cung.'),
      card(-205,f'Cùng năm: tỷ giá và biến động giá · đến {fx_end}',fx_sql,'line',6,(21,0,24,7),
           ['Năm','Chỉ tiêu'],['Thay đổi (%)'],
           'Tăng trưởng năm của tỷ giá và bình quân 12 giá tháng; chỉ các năm chung có đủ dữ liệu. Không lấy tỷ giá năm để đổi từng giá tháng; không ước lượng tác động hoặc độ truyền dẫn.'),
    ]
    extra[0]['legacy_name']=f'Giá nội địa và Robusta · {end-2}=100'
    # Dynamic factual conclusions, derived from the checked datasets rather than a narrative model.
    vol=api.dataset(db,volatility_sql)['rows']
    export_rows=api.dataset(db,trade_sql)['rows']
    end_rows=[r for r in export_rows if str(r[0])==str(trade_end)]
    trade_summary='; '.join(f'{r[1]} {r[2]:+.2f}%' for r in end_rows)
    delta=api.dataset(db,stock_sql)['rows'];last_delta=next(r for r in delta if r[0]==stock_year)
    fx_rows=api.dataset(db,fx_sql)['rows'];fx_values=[r for r in fx_rows if str(r[0])==str(fx_end)]
    fx_summary='; '.join(f'{r[1]} {r[2]:+.2f}%' for r in fx_values)
    notes=[
      (4,17,2,f'**Đọc sâu:** so sánh biến động tương đối bằng chỉ số, không đổi đơn vị tiền tệ. Trong {end-2}–{end}, {vol[0][0]} có độ biến động tháng lớn nhất trong bốn chuỗi ({vol[0][1]:.2f}% log-change; {vol[0][2]} kỳ).'),
      (4,33,3,f'**Liên hệ phần Dư — năm {trade_end}:** {trade_summary}. Đồng biến không chứng minh truyền dẫn; giá tham chiếu khác USD/tấn xuất khẩu, nên không suy lợi nhuận hoặc chênh lệch giá bán.'),
      (5,20,2,f'**Phát hiện:** tồn kho ACTUAL Việt Nam vụ {stock_year} thay đổi {last_delta[1]:+,.0f} tấn so với vụ trước. Biểu đồ giúp nhận diện năm tích lũy/giảm số dư; chưa có đủ cấu phần để giải thích vì sao.'),
      (6,19,2,'**Đối chiếu cùng kỳ:** tổng hợp giá tháng thành bình quân năm có đủ 12 tháng trước khi đặt cạnh tỷ giá năm. Không ghép năm chưa có tỷ giá, không dùng phép đổi tiền để tạo insight.'),
      (6,28,3,f'**Năm {fx_end}:** {fx_summary}. Các chuỗi không biến động cùng mức; dữ liệu mô tả chưa xác định tỷ giá giải thích bao nhiêu phần thay đổi giá.'),
    ]
    return extra,notes


def listing(value):
    return value.get('data', []) if isinstance(value, dict) else value


def unique(items, label):
    if len(items) > 1:
        raise ValueError('Có nhiều ' + label + '; hãy chỉ định ID bằng tham số.')
    return items[0] if items else None


def main():
    global BASE
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--url', default=BASE, help='URL Metabase trên máy đích.')
    p.add_argument('--dashboard-id', type=int, help='Chỉ định dashboard nếu đã đổi tên.')
    p.add_argument('--database-id', type=int, help='Chọn kết nối Trino khi có nhiều kết nối.')
    group=p.add_mutually_exclusive_group();group.add_argument('--apply',action='store_true');group.add_argument('--verify',action='store_true')
    args=p.parse_args();BASE=args.url.rstrip('/');api=API()
    if args.dashboard_id:
        d=api.call('GET',f'dashboard/{args.dashboard_id}')
    else:
        match=unique([x for x in listing(api.call('GET','dashboard'))
                      if x.get('name','').casefold()==TITLE.casefold()], 'dashboard cùng tên')
        d=api.call('GET',f"dashboard/{match['id']}") if match else None
    if args.verify and d is None:
        raise ValueError('Dashboard chưa tồn tại; chạy --apply trước.')
    actual={c['card_id'] for c in d['dashcards'] if c.get('card_id')} if d else set()
    prior={i:api.call('GET',f'card/{i}') for i in actual}
    dbs={c['dataset_query']['database'] for c in prior.values()}
    if len(dbs)>1:raise ValueError('Dashboard đang sử dụng nhiều database.')
    databases=listing(api.call('GET','database'))
    if args.database_id:
        target=unique([x for x in databases if x['id']==args.database_id], 'database')
    elif dbs:
        target=next((x for x in databases if x['id'] in dbs),None)
    else:
        target=unique([x for x in databases if x.get('engine') in ('trino','starburst')], 'kết nối Trino')
    if not target or target.get('engine') not in ('trino','starburst'):
        raise ValueError('Cần kết nối Trino đã cấu hình; dùng --database-id ID.')
    db=target['id']
    if dbs and dbs!={db}:raise ValueError('Database chỉ định khác database của dashboard.')
    cards,notes=catalog(api,db)
    tabs=sorted(d.get('tabs',[]),key=lambda t:t.get('position',0)) if d else []
    if d and len(tabs)!=3:raise ValueError('Dashboard phải có đúng ba tab.')
    if not tabs:
        tabs=[{'id':-10-i,'name':name} for i,name in enumerate(['Giá nông sản','Tồn kho cà phê','Kinh tế vĩ mô'])]
    tabmap=dict(zip((4,5,6),(t['id'] for t in tabs)))
    old_slots={(c.get('dashboard_tab_id'),c['row'],c['col']):c['card_id']
               for c in d['dashcards'] if c.get('card_id')} if d else {}
    collection_id=d.get('collection_id') if d else None
    items=listing(api.call('GET',f"collection/{collection_id if collection_id is not None else 'root'}/items?limit=1000"))
    for index,c in enumerate(cards):
        c['tab']=tabmap[c['tab']]
        matches=[x for x in prior.values() if x['name'] in (c['name'],c.get('legacy_name'))]
        old=unique(matches,'câu hỏi cùng tên')
        # Existing base questions retain IDs even when year-based titles change.
        if old is None and c['id']>0:
            slot=old_slots.get((c['tab'],c['box'][0],c['box'][1]))
            old=prior.get(slot)
        if old is None:
            match=unique([x for x in items if x.get('model')=='card' and
                          x.get('name') in (c['name'],c.get('legacy_name'))], 'câu hỏi trong bộ sưu tập')
            if match:old=api.call('GET',f"card/{match['id']}")
        c['id']=old['id'] if old else -1000-index
        if old:prior[old['id']]=old
    notes=[(tabmap[tab],row,h,text) for tab,row,h,text in notes]
    known={c['id'] for c in cards if c['id']>0}
    if actual-known:raise ValueError('Có câu hỏi ngoài phạm vi; dừng để giữ nguyên nội dung khác.')
    for c in cards:
        result=api.dataset(db,c['sql'])
        names={x['name'] for x in result['cols']}
        required=set(c['settings'].get('graph.dimensions',[])+c['settings'].get('graph.metrics',[]))
        if not result['rows'] or not required<=names:raise ValueError('Empty or unbound card '+c['name'])
        if c['display']=='scalar' and (len(result['rows'])!=1 or result['rows'][0][0] is None):raise ValueError('Invalid KPI')
        print('SQL PASS',c['id'],c['name'],len(result['rows']),flush=True)
    if args.verify:
        assert actual=={c['id'] for c in cards} and len(d['tabs'])==3
        for c in cards:
            saved=prior[c['id']]
            assert saved['name']==c['name'],c['id']
            query=saved['dataset_query']
            sql=query.get('native',{}).get('query') or query['stages'][0]['native']
            assert sql==c['sql'],c['id']
        assert len([x for x in d['dashcards'] if not x.get('card_id')])==len(notes)
        print('VERIFIED',BASE+f"/dashboard/{d['id']}");return
    if not args.apply:print('DRY_RUN_PASS');return
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup=Path(__file__).resolve().parent/f'metabase_duy_backup_{stamp}.json'
    backup.write_text(json.dumps({'dashboard':d,'cards':prior},ensure_ascii=False));backup.chmod(0o600)
    if d is None:
        d=api.call('POST','dashboard',{'name':TITLE,'collection_id':collection_id})
        d=api.call('GET',f"dashboard/{d['id']}")
    layout=[];old={c['card_id']:c for c in d['dashcards'] if c.get('card_id')}
    for c in cards:
        body={'name':c['name'],'description':c['description'],'display':c['display'],
              'collection_id':collection_id,
              'dataset_query':{'database':db,'type':'native','native':{'query':c['sql'],'template-tags':{}}},
              'visualization_settings':c['settings']}
        if c['id']<0:
            c['id']=api.call('POST','card',body)['id']
        else:api.call('PUT',f"card/{c['id']}",body)
        row,col,w,h=c['box']
        layout.append({'id':old.get(c['id'],{}).get('id',-2000-c['id']),'card_id':c['id'],'dashboard_tab_id':c['tab'],
                       'row':row,'col':col,'size_x':w,'size_y':h,'parameter_mappings':[],
                       'visualization_settings':{}})
    old_notes={(c.get('dashboard_tab_id'),c['row']):c['id'] for c in d['dashcards'] if not c.get('card_id')}
    for index,(tab,row,h,text) in enumerate(notes):
        layout.append({'id':old_notes.get((tab,row),-100-index),'card_id':None,'dashboard_tab_id':tab,
          'row':row,'col':0,'size_x':24,'size_y':h,'parameter_mappings':[],
          'visualization_settings':{'virtual_card':{'display':'text'},'text':text}})
    api.call('PUT',f"dashboard/{d['id']}",{'name':'Giá nông sản, tồn kho và bối cảnh kinh tế vĩ mô',
       'description':'Ba tab phân tích giá, tồn kho và bối cảnh vĩ mô từ Gold đã công bố; mỗi chỉ tiêu có kỳ và đơn vị riêng.',
       'parameters':[],'tabs':[{'id':t['id'],'name':t['name']} for t in tabs], 'dashcards':layout})
    print('APPLIED',BASE+f"/dashboard/{d['id']}",'backup',backup)

if __name__=='__main__':main()
