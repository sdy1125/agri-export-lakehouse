"""Keep every Silver Iceberg namespace under the Silver warehouse prefix."""

WAREHOUSE_SILVER = "s3://warehouse/silver"


def ensure_namespace(spark, namespace):
    if namespace not in {"silver_core", "silver_stage", "silver_meta", "silver_ref"}:
        raise ValueError(f"Unknown Silver namespace: {namespace}")
    expected = f"{WAREHOUSE_SILVER}/{namespace}"
    spark.sql(
        f"CREATE NAMESPACE IF NOT EXISTS lakehouse.{namespace} "
        f"LOCATION '{expected}'"
    )
    details = spark.sql(
        f"DESCRIBE NAMESPACE EXTENDED lakehouse.{namespace}"
    ).collect()
    locations = [
        str(row[1]).rstrip("/") for row in details
        if str(row[0]).strip().lower() == "location"
    ]
    if locations != [expected]:
        raise RuntimeError(
            f"lakehouse.{namespace} location is {locations or 'unknown'}, "
            f"expected {expected}. Migrate the existing catalog before writing Silver."
        )


def ensure_table_location(spark, namespace, table):
    expected = f"{WAREHOUSE_SILVER}/{namespace}/{table}"
    details = spark.sql(
        f"DESCRIBE TABLE EXTENDED lakehouse.{namespace}.{table}"
    ).collect()
    locations = [
        str(row[1]).rstrip("/") for row in details
        if str(row[0]).strip().lower() == "location"
    ]
    if locations != [expected]:
        raise RuntimeError(
            f"lakehouse.{namespace}.{table} location is {locations or 'unknown'}, "
            f"expected {expected}. Migrate the existing table before writing Silver."
        )


def merge_rows(spark, table, rows, keys, *, view, update="changed"):
    """Merge control rows with explicit update policy and null-safe keys."""
    if not rows:
        return
    table_schema = spark.table(table).schema
    columns = [field.name for field in table_schema]
    spark.createDataFrame(
        [tuple(row.get(name) for name in columns) for row in rows], table_schema
    ).createOrReplaceTempView(view)
    condition = " AND ".join(f"t.{key} <=> s.{key}" for key in keys)
    matched = ""
    if update == "always":
        matched = "WHEN MATCHED THEN UPDATE SET * "
    elif update == "changed":
        changed = " OR ".join(f"NOT (t.{name} <=> s.{name})"
                              for name in columns if name not in keys)
        if changed:
            matched = f"WHEN MATCHED AND ({changed}) THEN UPDATE SET * "
    elif update is not None:
        raise ValueError(f"Unknown merge update policy: {update}")
    spark.sql(f"MERGE INTO {table} t USING {view} s ON {condition} "
              f"{matched}WHEN NOT MATCHED THEN INSERT *")
