"""Configure the Metabase dashboard from already published Iceberg reporting tables."""
import argparse
import copy
import json
import os
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.kmeans_reporting import load_publication, verify_publication, literal

OWNER = 'tlcn:global_supply_archetypes:v1'
COMMODITIES = ['Cà phê', 'Hồ tiêu', 'Cao su']


def commodity_parameter():
    return {'id': 'commodity', 'name': 'Mặt hàng', 'slug': 'commodity',
            'type': 'category', 'default': ['Cà phê'], 'required': True,
            'isMultiSelect': False, 'values_query_type': 'list',
            'values_source_type': 'static-list',
            'values_source_config': {'values': [[name] for name in COMMODITIES]}}


def group_label(column):
    """Presentation names match the reference charts; model labels stay unchanged."""
    return (f'CASE "{column}" '
            "WHEN 'Khối phổ biến' THEN 'Nhóm phổ biến' "
            "WHEN 'Mở rộng, tăng thị phần' THEN 'Trung vị mở rộng' "
            "WHEN 'Thu hẹp, biến động cao' THEN 'Trung vị thu hẹp' "
            f'ELSE "{column}" END')


def group_order(column):
    return (f'CASE "{column}" '
            "WHEN 'Khối phổ biến' THEN 0 WHEN 'Nhóm phổ biến' THEN 0 "
            "WHEN 'Mở rộng, tăng thị phần' THEN 1 WHEN 'Trung vị mở rộng' THEN 1 "
            "WHEN 'Thu hẹp, biến động cao' THEN 2 WHEN 'Trung vị thu hẹp' THEN 2 "
            'ELSE 3 END')


def dashboard_spec():
    """Four charts defined entirely in Python; no exported JSON dependency."""
    share = 'Tỷ trọng trong sản lượng toàn cầu (%)'
    area = 'Tăng trưởng diện tích (%/năm)'
    yield_growth = 'Tăng trưởng năng suất (%/năm)'
    volatility = 'Độ biến động tăng trưởng sản lượng hằng năm'
    profile_columns = ['Mặt hàng', 'Quốc gia', 'Hồ sơ nguồn cung', 'Nhóm hiển thị',
                       'Nhận xét quốc gia', 'Độ nhất quán các measure',
                       'Biến động tăng trưởng năng suất',
                       'Thay đổi tỷ trọng sản lượng (điểm phần trăm)',
                       'Tăng trưởng sản lượng (%/năm)', area, yield_growth, share,
                       volatility, 'Sản lượng năm cuối (tấn)']
    select_profiles = ', '.join(
        group_label(c) + f' AS "{c}"' if c in ('Hồ sơ nguồn cung', 'Nhóm hiển thị')
        else '"' + c + '"' for c in profile_columns)
    where = ''' WHERE "Mặt hàng" = {{commodity}} AND run_id = '__RUN__' '''
    profiles_sql = ('SELECT ' + select_profiles
                    + ' FROM iceberg.ml_reporting.kmeans_profiles' + where
                    + ' ORDER BY ' + group_order('Nhóm hiển thị') + ', "Quốc gia"')
    medians_sql = ('SELECT "Mặt hàng", ' + group_label('Hồ sơ nguồn cung')
                   + ' AS "Hồ sơ nguồn cung", "Chỉ tiêu", "Tăng trưởng (%/năm)" '
                   + 'FROM iceberg.ml_reporting.kmeans_medians' + where
                   + ' ORDER BY ' + group_order('Hồ sơ nguồn cung')
                   + ', CASE "Chỉ tiêu" WHEN \'Tăng trưởng sản lượng (%/năm)\' THEN 0 '
                   + 'WHEN \'Tăng trưởng diện tích (%/năm)\' THEN 1 ELSE 2 END')
    peers_sql = ('''SELECT "Mặt hàng", "Vai trò", "Quốc gia", "Tỷ trọng sản lượng (%)",
        "Đổi tỷ trọng (điểm phần trăm)", "CAGR sản lượng (%/năm)"
        FROM iceberg.ml_reporting.kmeans_peers''' + where
        + ''' ORDER BY CASE "Vai trò" WHEN 'Việt Nam' THEN 0
        WHEN 'Cùng nhóm, gần nhất đa biến' THEN 1 ELSE 2 END,
        "Tỷ trọng sản lượng (%)" DESC, "Quốc gia"''')
    colors = ['#FDB58D', '#A6DFE0', '#8C88BA', '#5BA3E3']
    series = {'Nhóm phổ biến': {'color': colors[0]},
              'Trung vị mở rộng': {'color': colors[1]},
              'Trung vị thu hẹp': {'color': colors[2]},
              '★ Việt Nam': {'color': colors[3], 'title': 'Việt Nam'}}
    tooltips = [json.dumps(['name', c], ensure_ascii=False, separators=(',', ':'))
                for c in profile_columns]
    def scatter(x, y, bubble):
        return {'graph.dimensions': [x, 'Nhóm hiển thị'], 'graph.metrics': [y],
                'scatter.bubble': bubble, 'graph.tooltip_columns': tooltips,
                'graph.x_axis.scale': 'linear', 'graph.colors': colors,
                'series_settings': copy.deepcopy(series)}
    definitions = [
        ('Nguồn tăng trưởng theo quốc gia', profiles_sql, 'scatter',
         scatter(area, yield_growth, share), (0, 0, 12, 7)),
        ('Quy mô và biến động nguồn cung', profiles_sql, 'scatter',
         scatter(share, volatility, 'Sản lượng năm cuối (tấn)'), (0, 12, 12, 7)),
        ('Trung vị hồ sơ các quốc gia thuộc nhóm trong mặt hàng đang xem',
         medians_sql, 'bar', {'graph.dimensions': ['Hồ sơ nguồn cung', 'Chỉ tiêu'],
         'graph.metrics': ['Tăng trưởng (%/năm)'], 'stackable.stack_type': None,
         'graph.colors': ['#817DB6', '#F58B8F', '#F7D65D'],
         'graph.show_values': False}, (7, 0, 24, 6)),
        ('Vị thế Việt Nam và quốc gia cùng hồ sơ', peers_sql, 'table',
         {'table.column_widths': [80, 225, 145, 170, 210, 170]}, (13, 0, 24, 6))]
    cards, layout = [], []
    for logical_id, (name, sql, display, settings, box) in enumerate(definitions, 1):
        description = 'Hồ sơ nguồn cung lịch sử 2015–2024; phân nhóm mô tả, không dự báo và không chứng minh nhân quả.'
        cards.append({'id': logical_id, 'name': name, 'description': OWNER + '\n' + description,
                      'display': display, 'visualization_settings': settings,
                      'dataset_query': {'type': 'native', 'database': None,
                                        'native': {'query': sql}}})
        row, col, width, height = box
        layout.append({'id': -logical_id, 'card_id': logical_id, 'row': row, 'col': col,
                       'size_x': width, 'size_y': height, 'dashboard_tab_id': None,
                       'parameter_mappings': [{'parameter_id': 'commodity', 'card_id': logical_id,
                           'target': ['variable', ['template-tag', 'commodity']]}],
                       'visualization_settings': {}})
    return {'dashboard': {'name': 'Hồ sơ nguồn cung nông sản toàn cầu',
                          'parameters': [commodity_parameter()]},
            'cards': cards, 'dashcards': layout}

class API:
    def __init__(self):
        self.url = os.environ.get('METABASE_URL', 'http://localhost:3000').rstrip('/')
        key = os.environ.get('METABASE_API_KEY') or os.environ.get('MB_API_KEY')
        session = os.environ.get('METABASE_SESSION')
        if not key and not session:
            raise ValueError('Set METABASE_API_KEY or METABASE_SESSION')
        self.headers = {'Content-Type': 'application/json'}
        self.headers.update({'X-API-Key': key} if key else {'X-Metabase-Session': session})

    def call(self, method, path, body=None):
        req = Request(self.url + '/api/' + path, method=method, headers=self.headers,
                      data=None if body is None else json.dumps(body, ensure_ascii=False).encode())
        with urlopen(req, timeout=120) as response:
            return json.load(response)


def sql_of(question):
    q = question['dataset_query']
    return q['native']['query'] if 'native' in q else q['stages'][0]['native']


def normalized_query(question):
    query = question['dataset_query']
    if 'native' in query:
        return query
    stage = query['stages'][0]
    return {'database': query['database'], 'type': 'native',
            'native': {'query': stage['native'], 'template-tags': {
                tag['name']: tag for tag in stage.get('template-tags', [])}}}


def configure(api, snapshot, tables, run_id, mode, database_id=None):
    databases = api.call('GET', 'database')['data']
    if database_id is None:
        candidates = [d for d in databases if d.get('engine') in ('starburst', 'trino')]
        if len(candidates) != 1:
            raise ValueError('Supply --database-id for the existing Trino connection')
        database_id = candidates[0]['id']
    if not any(d['id'] == database_id and d.get('engine') in ('starburst', 'trino') for d in databases):
        raise ValueError('Expected an existing Trino database')
    desired_cards = copy.deepcopy(snapshot['cards'])
    # The two scatter cards share the profile table; the remaining cards use medians and peers.
    for card, table in zip(desired_cards, [tables[0], tables[0], tables[1], tables[2]]):
        sql = re.sub(r'iceberg\.ml_reporting\.\w+', table, sql_of(card))
        sql = re.sub(r"run_id\s*=\s*'[^']*'", 'run_id = ' + literal(run_id), sql)
        card['dataset_query'] = {'database': database_id, 'type': 'native',
                                 'native': {'query': sql, 'template-tags': {
                                     'commodity': {'id': 'commodity', 'name': 'commodity',
                                                   'display-name': 'Mặt hàng', 'type': 'text',
                                                   'required': True, 'default': 'Cà phê'}}}}
        for commodity in COMMODITIES:
            result = api.call('POST', 'dataset', {'database': database_id, 'type': 'native',
                              'native': {'query': sql.replace('{{commodity}}', literal(commodity))}})
            if result.get('status') != 'completed' or not result.get('data', {}).get('rows'):
                raise ValueError('Dashboard query failed: ' + card['name'])
    matches = [d for d in api.call('GET', 'dashboard') if d.get('description') == OWNER]
    if len(matches) > 1:
        raise ValueError('Duplicate owned dashboards')
    if mode == 'verify' and not matches:
        raise ValueError('Dashboard missing')
    collections = [c for c in api.call('GET', 'collection') if c['name'] == 'ML - Kmeans']
    if len(collections) > 1:
        raise ValueError('Duplicate ML collections')
    if not collections:
        if mode == 'verify':
            raise ValueError('ML collection missing')
        collections = [api.call('POST', 'collection', {'name': 'ML - Kmeans'})]
    collection = collections[0]['id']
    if matches:
        dashboard = api.call('GET', f"dashboard/{matches[0]['id']}")
    else:
        dashboard = api.call('POST', 'dashboard', {'name': snapshot['dashboard']['name'],
                             'description': OWNER, 'collection_id': collection})
        dashboard = api.call('GET', f"dashboard/{dashboard['id']}")
    old = dashboard.get('dashcards', [])
    if any(c.get('card_id') and not (c.get('card', {}).get('description') or '').startswith(OWNER) for c in old):
        raise ValueError('Dashboard contains an unowned question')
    saved = api.call('GET', 'card')
    id_map = {}
    for card in desired_cards:
        body = {k: card[k] for k in ('name', 'description', 'display', 'dataset_query', 'visualization_settings')}
        body['collection_id'] = collection
        candidates = [c for c in saved if c['name'] == card['name'] and (c.get('description') or '').startswith(OWNER)]
        if len(candidates) > 1:
            raise ValueError('Duplicate owned question: ' + card['name'])
        if candidates:
            current = api.call('GET', f"card/{candidates[0]['id']}")
            equal = (normalized_query(current) == normalized_query(card)
                     and all(current.get(k) == v for k, v in body.items() if k != 'dataset_query'))
            if not equal:
                if mode == 'verify':
                    raise ValueError('Question differs: ' + card['name'])
                api.call('PUT', f"card/{current['id']}", body)
            cid = current['id']
        else:
            if mode == 'verify':
                raise ValueError('Question missing: ' + card['name'])
            cid = api.call('POST', 'card', body)['id']
        id_map[card['id']] = cid
    layout = []
    for index, dc in enumerate(snapshot['dashcards']):
        item = copy.deepcopy(dc)
        item['id'] = -(index + 1)
        if item.get('card_id'):
            item['card_id'] = id_map[item['card_id']]
            found = next((c for c in old if c.get('card_id') == item['card_id']), None)
            for parameter in item.get('parameter_mappings') or []:
                parameter['card_id'] = item['card_id']
        else:
            found = next((c for c in old if not c.get('card_id') and c['row'] == item['row']), None)
        if found:
            item['id'] = found['id']
        layout.append(item)
    fields = ('id', 'card_id', 'row', 'col', 'size_x', 'size_y', 'dashboard_tab_id',
              'parameter_mappings', 'visualization_settings')
    def normalize(items):
        return sorted(({k: d.get(k) for k in fields} for d in items), key=lambda d: d['id'])
    body = {'name': snapshot['dashboard']['name'], 'description': OWNER,
            'collection_id': collection, 'parameters': snapshot['dashboard']['parameters'], 'dashcards': layout}
    equal = (normalize(old) == normalize(layout)
             and all(dashboard.get(k) == v for k, v in body.items() if k != 'dashcards'))
    if not equal:
        if mode == 'verify':
            raise ValueError('Dashboard layout/filter differs')
        api.call('PUT', f"dashboard/{dashboard['id']}", body)
    return {'url': api.url + f"/dashboard/{dashboard['id']}", 'cards': list(id_map.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publication', type=Path, help='Receipt do bước nạp dữ liệu tạo; mặc định run đã ghim')
    parser.add_argument('--mode', choices=['dry-run', 'apply', 'verify'], default='dry-run')
    parser.add_argument('--database-id', type=int)
    args = parser.parse_args()
    receipt = load_publication(args.publication)
    # This step only SELECTs existing tables; it cannot create or load them.
    verify_publication(receipt)
    if receipt['selected_k'] != 3 or receipt['science_fingerprint'] != 'fc65a34a8b5626728bc0347adf21f8caebf851ee82a8c4bf8d71e9b75e3dc84f':
        raise ValueError('Review the Markdown conclusions for this different ML result before applying')
    tables = [entry['table'] for entry in receipt['tables']]
    print(json.dumps({'run_id': receipt['run_id'], 'tables': tables,
                      'counts': [entry['row_count'] for entry in receipt['tables']]}))
    if args.mode in ('apply', 'verify'):
        snapshot = dashboard_spec()
        print(json.dumps(configure(API(), snapshot, tables, receipt['run_id'], args.mode, args.database_id)))


if __name__ == '__main__':
    main()
