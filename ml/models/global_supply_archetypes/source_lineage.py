"""Read-only, snapshot-pinned Gold row lineage sidecar; never alters model input."""
import json
import re
from pathlib import Path
from .input import query, POINTER_SQL, json_bytes, sha


def capture(lineage, destination):
    ns=lineage['gold_candidate_namespace'];batch=lineage['gold_batch_id']
    if not re.fullmatch(r'gold_candidate_[a-z0-9]+',ns):raise ValueError('Unsafe namespace')
    before=query(POINTER_SQL)
    expected=[{'active_gold_batch_id':batch,'generation':lineage['gold_pointer_generation']}]
    if before!=expected:raise RuntimeError('Published pointer changed before source audit')
    snapshot=query(f'SELECT snapshot_id FROM iceberg.{ns}."fact_lineage$snapshots" ORDER BY committed_at DESC LIMIT 1')[0]['snapshot_id']
    snapshots=lineage['gold_output_snapshots']
    def table(name):
        version=snapshots['lakehouse.'+ns+'.'+name]
        return f'iceberg.{ns}.{name} FOR VERSION AS OF {int(version)}'
    sql=f'''SELECT n.m49_code AS country_m49_code,c.commodity_code,p.calendar_year,
        f.observation_set_id,f.record_source_code,f.production_national_key,
        f.yield_calculation_method,f.area_flag_code,f.production_flag_code,f.yield_flag_code,
        l.metric_code,l.observation_id,l.silver_snapshot_id,l.contribution_status
        FROM {table('fact_production_national')} f
        JOIN {table('dim_period')} p ON f.period_key=p.period_key
        JOIN {table('dim_country')} n ON f.country_key=n.country_key
        JOIN {table('dim_commodity')} c ON f.commodity_key=c.commodity_key
        LEFT JOIN iceberg.{ns}.fact_lineage FOR VERSION AS OF {int(snapshot)} l
        ON l.fact_key=f.production_national_key AND l.fact_table='fact_production_national' AND l.gold_batch_id='{batch}'
        WHERE f.is_canonical=true AND p.period_type='YEAR'
        AND f.record_source_code IN ('faostat_production_coffee','faostat_production_pepper','faostat_production_rubber')
        ORDER BY c.commodity_code,n.m49_code,p.calendar_year,l.metric_code,l.observation_id'''
    rows=query(sql)
    if before!=query(POINTER_SQL):raise RuntimeError('Pointer moved during source audit')
    data=dict(gold_batch_id=batch,gold_pointer_generation=lineage['gold_pointer_generation'],
              gold_output_snapshots=snapshots,fact_lineage_snapshot_id=snapshot,sql_sha256=sha(sql.encode()),
              rounding_evidence_available=False,rounding_note='Gold flags and DECIMAL storage are not explicit source rounding evidence.',rows=rows)
    content=json_bytes(data);root=Path(destination)/batch;root.mkdir(parents=True,exist_ok=True)
    target=root/(sha(content)+'.json')
    if target.exists() and target.read_bytes()!=content:raise RuntimeError('Immutable sidecar mismatch')
    if not target.exists():target.write_bytes(content)
    return target
