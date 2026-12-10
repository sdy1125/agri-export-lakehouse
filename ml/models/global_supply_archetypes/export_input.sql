-- Keep excluded entities and invalid measures for the row audit. No aggregation.
SELECT n.m49_code AS country_m49_code, n.country_name, n.country_type,
       c.commodity_code, c.commodity_name, p.calendar_year,
       CAST(f.production_tonnes AS DOUBLE) AS production_tonnes,
       CAST(f.area_harvested_ha AS DOUBLE) AS area_harvested_ha,
       CAST(f.yield_kg_ha AS DOUBLE) AS yield_kg_ha,
       f.record_source_code, f.observation_set_id
FROM iceberg.gold_semantic.fact_production_national f
JOIN iceberg.gold_semantic.dim_period p ON f.period_key=p.period_key
JOIN iceberg.gold_semantic.dim_country n ON f.country_key=n.country_key
JOIN iceberg.gold_semantic.dim_commodity c ON f.commodity_key=c.commodity_key
WHERE f.is_canonical=true AND p.period_type='YEAR'
  AND f.record_source_code IN ('faostat_production_coffee',
      'faostat_production_pepper','faostat_production_rubber')
ORDER BY c.commodity_code,n.m49_code,p.calendar_year,f.observation_set_id
