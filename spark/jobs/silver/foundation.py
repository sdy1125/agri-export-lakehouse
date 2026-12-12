"""Create and seed metadata/reference namespaces from immutable Bronze metadata."""

import json
from lakehouse_runtime import spark_session
from silver.foundation import create_tables, seed_foundation


def main():
    with spark_session("silver-foundation", log_level="WARN") as spark:
        create_tables(spark)
        print(json.dumps(seed_foundation(spark)), flush=True)


if __name__ == "__main__":
    main()
