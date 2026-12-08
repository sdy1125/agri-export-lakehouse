"""Read-only Trino export, pointer pinning and atomic immutable local input."""
import argparse
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
POINTER_SQL = "SELECT active_gold_batch_id,generation FROM iceberg.gold_meta.publication_pointer WHERE pointer_id='gold'"
SOURCE_MAP = {c: 'faostat_production_' + c.lower() for c in ('COFFEE','PEPPER','RUBBER')}
FIELDS = ['country_m49_code','country_name','country_type','commodity_code','commodity_name',
          'calendar_year','production_tonnes','area_harvested_ha','yield_kg_ha',
          'record_source_code','observation_set_id']
GRAIN = ['country_m49_code','commodity_code','calendar_year']


def sha(content):
    return hashlib.sha256(content).hexdigest()


def json_bytes(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()


def query(sql, trino_url=None):
    headers={'X-Trino-User':'ml-global-supply-archetypes','X-Trino-Catalog':'iceberg'}
    request=Request(trino_url or os.environ.get('ML_TRINO_URL','http://127.0.0.1:8082/v1/statement'),data=sql.encode(),headers=headers)
    rows=[]; columns=None
    for _ in range(10000):
        with urlopen(request,timeout=90) as response: page=json.load(response)
        if page.get('error'): raise RuntimeError(page['error']['message'])
        if page.get('columns'): columns=[c['name'] for c in page['columns']]
        rows.extend(page.get('data',[]))
        if not page.get('nextUri'):
            if columns is None: raise RuntimeError('Trino returned no columns')
            return [dict(zip(columns,r)) for r in rows]
        request=Request(page['nextUri'],headers=headers)
    raise RuntimeError('Trino pagination exceeded limit')


class DuplicateGrainError(ValueError):
    def __init__(self, frame):
        super().__init__('EXCLUDED_DUPLICATE_GRAIN: duplicate country-commodity-year contract')
        self.audit=frame[GRAIN].copy()
        self.audit['status']=np.where(frame.duplicated(GRAIN,keep=False),
                                      'EXCLUDED_DUPLICATE_GRAIN','RETAINED')


def validate_contract(frame):
    if set(FIELDS)-set(frame.columns): raise ValueError('Missing required Gold input columns')
    if not frame.commodity_code.isin(SOURCE_MAP).all(): raise ValueError('Unknown commodity')
    if not frame.record_source_code.eq(frame.commodity_code.map(SOURCE_MAP)).all():
        raise ValueError('Source/commodity mismatch')
    country=frame.country_type.eq('COUNTRY')
    if not frame.loc[country,'country_m49_code'].astype(str).str.fullmatch(r'\d{3}').all():
        raise ValueError('Invalid source-native country M49')
    for field in ['country_name','commodity_name','observation_set_id']:
        if frame[field].isna().any() or frame[field].astype(str).str.len().eq(0).any():
            raise ValueError('Missing identity/lineage: '+field)
    years=pd.to_numeric(frame.calendar_year,errors='coerce')
    if not (np.isfinite(years)&years.between(1900,2100)&years.eq(np.floor(years))).all():
        raise ValueError('Invalid calendar year')
    if frame.duplicated(GRAIN,keep=False).any(): raise DuplicateGrainError(frame)


def export_input(batch_id=None, directory=None, query_fn=None):
    execute=query_fn or query
    before=execute(POINTER_SQL)
    if len(before)!=1: raise RuntimeError('Expected one published Gold pointer')
    batch=before[0]['active_gold_batch_id']
    if not re.fullmatch(r'gold-[a-z0-9_-]+',batch): raise ValueError('Unsafe batch ID')
    if batch_id and batch_id!=batch: raise RuntimeError('Requested batch is not published')
    registry=execute("SELECT source_namespace,status,output_snapshots_json FROM iceberg.gold_meta.release_registry WHERE gold_batch_id='"+batch+"'")
    if len(registry)!=1 or registry[0]['status']!='PUBLISHED': raise RuntimeError('Release not PUBLISHED')
    snapshots=json.loads(registry[0]['output_snapshots_json'] or '{}')
    if not snapshots: raise RuntimeError('Missing snapshot lineage')
    sql=(HERE/'export_input.sql').read_text()
    frame=pd.DataFrame(execute(sql),columns=FIELDS)
    validate_contract(frame)
    if before!=execute(POINTER_SQL): raise RuntimeError('Gold pointer moved during export')
    after_registry=execute("SELECT source_namespace,status,output_snapshots_json FROM iceberg.gold_meta.release_registry WHERE gold_batch_id='"+batch+"'")
    if after_registry!=registry: raise RuntimeError('Gold snapshots changed during export')
    if before!=execute(POINTER_SQL): raise RuntimeError('Gold pointer moved during snapshot verification')
    content=frame.to_csv(index=False,lineterminator='\n').encode()
    manifest=dict(gold_batch_id=batch,gold_pointer_generation=before[0]['generation'],
                  gold_candidate_namespace=registry[0]['source_namespace'],gold_output_snapshots=snapshots,
                  input_sha256=sha(content),sql_sha256=sha(sql.encode()),row_count=len(frame))
    root=Path(directory) if directory else ROOT/'ml/data/global_supply_archetypes'
    target=root/batch
    if target.exists():
        old_frame,old=load_input(target)
        if old!=manifest: raise RuntimeError('Published batch changed; refuse overwrite')
        return target/'production.csv'
    root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root,prefix='.export-') as temp:
        stage=Path(temp)/batch; stage.mkdir()
        (stage/'production.csv').write_bytes(content)
        (stage/'manifest.json').write_bytes(json_bytes(manifest))
        stage.rename(target)
    return target/'production.csv'


def load_input(directory):
    root=Path(directory)
    manifest=json.loads((root/'manifest.json').read_text())
    content=(root/'production.csv').read_bytes()
    if sha(content)!=manifest['input_sha256']: raise ValueError('Input digest mismatch')
    if manifest['sql_sha256']!=sha((HERE/'export_input.sql').read_bytes()): raise ValueError('SQL contract mismatch')
    if not manifest.get('gold_output_snapshots') or 'gold_pointer_generation' not in manifest:
        raise ValueError('Missing published lineage')
    frame=pd.read_csv(io.BytesIO(content),dtype={'country_m49_code':str})
    validate_contract(frame)
    return frame,manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--batch-id'); parser.add_argument('--directory')
    args=parser.parse_args(); print(export_input(args.batch_id,args.directory))
