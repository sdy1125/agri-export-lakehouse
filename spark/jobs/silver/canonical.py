"""Audit deterministic source-local canonical decisions across eight domains."""

import json
import argparse
from lakehouse_runtime import spark_session
from silver.domains import DOMAIN
from silver.canonical import decide_domain


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", action="append")
    parser.add_argument("--policy-version")
    args = parser.parse_args()
    with spark_session("silver-canonical") as spark:
        for domain in (args.domain or DOMAIN):
            print(json.dumps(decide_domain(spark, domain, args.policy_version)), flush=True)


if __name__ == "__main__":
    main()
