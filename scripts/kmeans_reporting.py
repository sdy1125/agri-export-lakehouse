"""Validate the historical run and publish immutable Iceberg reporting tables."""
import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
LINEAGE = ('gold_batch_id', 'input_sha256', 'protocol_sha256', 'code_sha256')


def resolve_run(directory=None):
    if directory is None:
        base = ROOT / 'ml/models/global_supply_archetypes/outputs'
        candidates = sorted(base.glob('*/*/completion.json'),
                            key=lambda p: (p.stat().st_mtime_ns, str(p.parent)), reverse=True)
        errors = []
        for completion in candidates:
            try:
                load_run(completion.parent)
                return completion.parent.resolve()
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(f'{completion.parent.name}: {exc}')
        detail = '; '.join(errors[:3])
        raise ValueError('Không có run SUCCESS hợp lệ trong ML outputs của project. ' + detail)
    directory = Path(directory).expanduser()
    if not directory.is_absolute():
        directory = ROOT / directory
    directory = directory.resolve()
    if not directory.is_relative_to((ROOT / 'ml/models/global_supply_archetypes/outputs').resolve()):
        raise ValueError('Run must be inside the project ML outputs directory')
    return directory


def load_run(directory=None):
    from ml.models.global_supply_archetypes.train import verify_run
    directory = resolve_run(directory)
    hashes = json.loads((directory / 'completion.json').read_text())['artifact_sha256']
    required = {'metrics.json', 'feature_manifest.json', 'feasibility_report.json',
                'input_manifest.json', 'country_commodity_profiles.csv', 'vietnam_competitor_context.csv'}
    if not required <= hashes.keys():
        raise ValueError('Incomplete reporting artifacts in run')
    metrics = verify_run(directory, require_current=False)
    if metrics['run_status'] != 'SUCCESS':
        raise ValueError('Reporting requires a successful ML run')
    profiles = pd.read_csv(directory / 'country_commodity_profiles.csv', dtype={'country_m49_code': str})
    context = pd.read_csv(directory / 'vietnam_competitor_context.csv', dtype={'country_m49_code': str})
    if profiles.duplicated(['commodity_code', 'country_m49_code']).any():
        raise ValueError('Duplicate profile grain')
    report = json.loads((directory / 'feasibility_report.json').read_text())
    if len(profiles) != report['eligible_profiles']:
        raise ValueError('Population differs from feasibility report')
    if profiles.groupby('commodity_code').size().to_dict() != report['eligible_by_commodity']:
        raise ValueError('Commodity population differs from feasibility report')
    if profiles[profiles.country_m49_code.eq('704')].commodity_code.nunique() != 3:
        raise ValueError('Expected three Vietnam profiles')
    if context.duplicated(['commodity_code', 'country_m49_code']).any():
        raise ValueError('Duplicate reference grain')
    population = set(zip(profiles.commodity_code, profiles.country_m49_code))
    if not set(zip(context.commodity_code, context.country_m49_code)) <= population:
        raise ValueError('Reference outside population')
    return metrics, profiles, context


def query(sql):
    headers = {'X-Trino-User': os.environ.get('ML_TRINO_USER', 'ml-reporting')}
    request = Request(os.environ.get('ML_TRINO_URL', 'http://127.0.0.1:8082/v1/statement'),
                      data=sql.encode(), headers=headers)
    rows = []
    while True:
        with urlopen(request, timeout=120) as response:
            page = json.load(response)
        if page.get('error'):
            raise RuntimeError(page['error']['message'])
        rows.extend(page.get('data', []))
        if not page.get('nextUri'):
            return rows
        request = Request(page['nextUri'], headers=headers)


def literal(value):
    if value is None or pd.isna(value):
        return 'NULL'
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise ValueError('Non-finite reporting value')
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def quoted(column):
    return '"' + column.replace('"', '""') + '"'


def publish(frames, metrics, mode='dry-run'):
    if mode not in ('dry-run', 'verify', 'apply'):
        raise ValueError('Unknown publishing mode')
    run_id = '--'.join(metrics[k] for k in LINEAGE)
    tables = []
    for frame in frames:
        if frame.empty:
            raise ValueError('Empty reporting frame')
        digest = hashlib.sha256((run_id + frame.to_json(orient='split', double_precision=15)).encode()).hexdigest()
        table = 'iceberg.ml_reporting.kmeans_' + digest[:24]
        tables.append(table)
        if mode == 'dry-run':
            continue
        exists = query("SELECT table_name FROM iceberg.information_schema.tables "
                       "WHERE table_schema='ml_reporting' AND table_name=" + literal(table.split('.')[-1]))
        if not exists:
            if mode == 'verify':
                raise ValueError('Reporting table missing: ' + table)
            query("CREATE SCHEMA IF NOT EXISTS iceberg.ml_reporting WITH (location='s3://warehouse/ml_reporting/')")
            columns = ', '.join(quoted(c) for c in frame.columns)
            values = ','.join('(' + ','.join(literal(v) for v in r) + ')'
                              for r in frame.itertuples(index=False, name=None))
            fields = ', '.join(literal(metrics[k]) + ' AS ' + k for k in LINEAGE)
            query(f'CREATE TABLE {table} AS SELECT {columns}, {literal(run_id)} AS run_id, {fields} '
                  f'FROM (VALUES {values}) AS source ({columns})')
        columns = ', '.join(quoted(c) for c in frame.columns)
        rows = query(f'SELECT {columns}, run_id, ' + ', '.join(LINEAGE) + f' FROM {table}')
        def normalize(values):
            return sorted(json.dumps([
                None if v is None or pd.isna(v) else round(float(v), 9)
                if i < len(frame.columns) and pd.api.types.is_numeric_dtype(frame.iloc[:, i]) else str(v)
                for i, v in enumerate(row)], ensure_ascii=False) for row in values)
        expected = [list(r) + [run_id] + [metrics[k] for k in LINEAGE]
                    for r in frame.itertuples(index=False, name=None)]
        if normalize(rows) != normalize(expected):
            raise ValueError('Stored content or lineage differs; refuse overwrite: ' + table)
    return tables, run_id


def rows_digest(rows, columns, numeric):
    canonical = sorted(json.dumps([
        None if v is None or pd.isna(v) else round(float(v), 9) if c in numeric else str(v)
        for c, v in zip(columns, row)], ensure_ascii=False)
        for row in rows)
    return hashlib.sha256(json.dumps(canonical, ensure_ascii=False).encode()).hexdigest()


def publication_path(run_id):
    key = hashlib.sha256(run_id.encode()).hexdigest()
    return ROOT / 'ml/data/global_supply_archetypes/reporting' / (key + '.json')


def make_publication(frames, metrics, tables, run_id):
    entries = []
    for table, frame in zip(tables, frames):
        columns = list(frame.columns) + ['run_id'] + list(LINEAGE)
        numeric = [c for c in frame if pd.api.types.is_numeric_dtype(frame[c])]
        rows = [list(row) + [run_id] + [metrics[k] for k in LINEAGE]
                for row in frame.itertuples(index=False, name=None)]
        entries.append(dict(table=table, row_count=len(frame), columns=columns,
                            numeric_columns=numeric, sha256=rows_digest(rows, columns, numeric)))
    return dict(run_id=run_id, lineage={k: metrics[k] for k in LINEAGE},
                selected_k=metrics['selected_k'], tables=entries)


def load_publication(path=None):
    if path is None:
        base = ROOT / 'ml/data/global_supply_archetypes/reporting'
        candidates = sorted(base.glob('*.json'),
                            key=lambda p: (p.stat().st_mtime_ns, str(p)), reverse=True)
        for candidate in candidates:
            try:
                return load_publication(candidate)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        raise ValueError('Chưa có bản nạp hợp lệ. Chạy scripts/kmeans_reporting.py --mode apply trước.')
    path = Path(path)
    path = (path if path.is_absolute() else ROOT / path).resolve()
    if not path.is_relative_to(ROOT):
        raise ValueError('Publication receipt must be inside the project')
    if not path.is_file():
        raise ValueError('Chưa nạp bảng cho run này. Chạy scripts/kmeans_reporting.py --mode apply trước.')
    receipt = json.loads(path.read_text())
    if receipt['run_id'] != '--'.join(receipt['lineage'][k] for k in LINEAGE) or len(receipt['tables']) != 3:
        raise ValueError('Invalid reporting publication receipt')
    for entry in receipt['tables']:
        if not re.fullmatch(r'iceberg\.ml_reporting\.kmeans_[0-9a-f]{24}', entry['table']):
            raise ValueError('Unexpected reporting table')
        if entry['columns'][-5:] != ['run_id', *LINEAGE]:
            raise ValueError('Missing reporting lineage columns')
    return receipt


def verify_publication(receipt):
    """Read-only validation of published tables; never reads ML output files."""
    for entry in receipt['tables']:
        table = entry['table']
        exists = query("SELECT table_name FROM iceberg.information_schema.tables "
                       "WHERE table_schema='ml_reporting' AND table_name=" + literal(table.split('.')[-1]))
        if not exists:
            raise ValueError('Thiếu bảng ' + table + '. Chạy scripts/kmeans_reporting.py --mode apply trước.')
        rows = query('SELECT ' + ', '.join(quoted(c) for c in entry['columns']) + ' FROM ' + table)
        if len(rows) != entry['row_count'] or rows_digest(rows, entry['columns'], entry['numeric_columns']) != entry['sha256']:
            raise ValueError('Published reporting content or lineage differs: ' + table)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, help='Output ML trong project; mặc định chọn run SUCCESS hợp lệ mới nhất')
    parser.add_argument('--mode', choices=['dry-run', 'apply', 'verify'], default='dry-run')
    args = parser.parse_args()
    from scripts.kmeans_frames import build_frames
    from ml.models.global_supply_archetypes.features import FEATURES
    metrics, profiles, peers = load_run(args.run_dir)
    frames = build_frames(profiles, peers)
    tables, run_id = publish(frames, metrics, args.mode)
    receipt = make_publication(frames, metrics, tables, run_id)
    columns = ['commodity_code', 'country_m49_code', 'window_start_year', 'window_end_year'] + FEATURES
    science = profiles.sort_values(['commodity_code', 'country_m49_code'])[columns].reset_index(drop=True)
    receipt['science_fingerprint'] = hashlib.sha256(science.to_json(orient='split', double_precision=8).encode()).hexdigest()
    path = publication_path(run_id)
    if args.mode == 'apply':
        content = json.dumps(receipt, ensure_ascii=False, indent=2) + '\n'
        if path.exists() and path.read_text() != content:
            raise ValueError('Publication receipt differs; refuse overwrite')
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
    print(json.dumps({'mode': args.mode, 'run_id': run_id, 'tables': tables,
                      'counts': [len(f) for f in frames], 'publication': str(path.relative_to(ROOT))}))


if __name__ == '__main__':
    main()
