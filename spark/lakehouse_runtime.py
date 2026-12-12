"""Shared Spark job lifecycle; business logic stays in each entrypoint."""
from contextlib import contextmanager


@contextmanager
def spark_session(app_name, *, log_level="ERROR", utc=True):
    from pyspark.sql import SparkSession

    builder = SparkSession.builder.appName(app_name)
    if utc:
        builder = builder.config("spark.sql.session.timeZone", "UTC")
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel(log_level)
    try:
        yield spark
    finally:
        spark.stop()
