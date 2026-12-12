"""Seed reviewed source-local policy rows for all observed dataset/metric grains."""

import json
from lakehouse_runtime import spark_session
from silver.policy import seed


if __name__ == "__main__":
    with spark_session("silver-policy") as spark:
        print(json.dumps(seed(spark)), flush=True)
