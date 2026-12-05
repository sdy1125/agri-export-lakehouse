-- Read only Gold semantic views, which pin each table to the active release.
-- No SQL aggregation: a duplicate model grain must fail validation.
SELECT c.commodity_code, n.m49_code AS partner_m49_code,
       n.country_name AS partner_name, p.calendar_year,
       CAST(f.trade_value_usd AS DOUBLE) AS trade_value_usd,
       CAST(f.trade_quantity_tonnes AS DOUBLE) AS trade_quantity_tonnes,
       f.record_source_code, f.observation_set_id,
       f.trade_partner_key, f.trade_flow_code, f.statistical_scope_code,
       r.m49_code AS reporter_m49_code, n.country_type AS partner_country_type,
       f.valuation_basis_code
FROM iceberg.gold_semantic.fact_trade_partner f
JOIN iceberg.gold_semantic.dim_period p ON f.period_key=p.period_key
JOIN iceberg.gold_semantic.dim_commodity c ON f.commodity_key=c.commodity_key
JOIN iceberg.gold_semantic.dim_country r ON f.reporter_country_key=r.country_key
JOIN iceberg.gold_semantic.dim_country n ON f.partner_country_key=n.country_key
JOIN iceberg.gold_semantic.dim_trade_product tp ON f.trade_product_key=tp.trade_product_key
WHERE r.m49_code='704' AND f.trade_flow_code='EXPORT'
  AND f.statistical_scope_code='PARTNER_MATRIX'
  AND f.valuation_basis_code='AS_PUBLISHED'
  AND f.partner2_code IS NULL AND f.customs_code IS NULL
  AND f.mode_of_transport_code IS NULL AND f.is_canonical=true
  AND p.period_type='YEAR' AND n.country_type='COUNTRY'
  AND tp.classification_system='FAOSTAT'
  -- Zero-valued/zero-quantity observations cannot form the contracted panel.
  AND f.trade_value_usd > 0 AND f.trade_quantity_tonnes > 0
  AND ((c.commodity_code='COFFEE' AND f.record_source_code='faostat_detailed_trade_matrix_coffee')
    OR (c.commodity_code='PEPPER' AND f.record_source_code='faostat_detailed_trade_matrix_pepper')
    OR (c.commodity_code='RUBBER' AND f.record_source_code='faostat_detailed_trade_matrix_rubber'))
ORDER BY c.commodity_code, p.calendar_year, n.m49_code
