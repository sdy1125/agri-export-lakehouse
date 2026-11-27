-- Shared input for all three notebooks. Gold semantic views follow the
-- published pointer and pin their Iceberg snapshots by release.
SELECT
    p.period_code,
    CAST(f.price_amount_native AS DOUBLE) AS y_usd_per_kg,
    f.price_key,
    f.observation_set_id,
    f.record_source_code,
    s.series_code,
    s.market_scope,
    s.price_type,
    s.native_currency_code,
    s.native_unit_code,
    s.frequency_code
FROM iceberg.gold_semantic.fact_price f
JOIN iceberg.gold_semantic.dim_price_series s
  ON f.price_series_key = s.price_series_key
JOIN iceberg.gold_semantic.dim_period p
  ON f.period_key = p.period_key
WHERE s.series_code = 'PINK:coffee_robusta_price:MONTH:USD/KG'
  AND s.source_dataset_code = 'world_bank_pink_sheet'
  AND s.market_scope = 'GLOBAL'
  AND s.price_type = 'WORLD'
  AND s.native_currency_code = 'USD'
  AND lower(s.native_unit_code) = 'usd/kg'
  AND s.frequency_code = 'MONTH'
  AND p.period_type = 'MONTH'
  AND f.is_canonical = true
  AND f.price_index_value IS NULL
ORDER BY p.period_code
