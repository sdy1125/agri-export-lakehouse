"""Validate, register and activate a private Gold release."""

import argparse
import json

from lakehouse_runtime import spark_session
from gold.publication import publish_candidate, rollback


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--manifest-id")
    group.add_argument("--rollback-to")
    args = parser.parse_args()
    with spark_session("gold-publish-candidate") as spark:
        result = (publish_candidate(spark, args.manifest_id)
                  if args.manifest_id else rollback(spark, args.rollback_to))
        print(json.dumps(result, default=str, sort_keys=True), flush=True)
        return 1 if result["status"] == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
