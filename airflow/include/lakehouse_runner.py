"""Authenticated runner transport and bounded polling shared by release DAGs."""
import json
import os
import time
import urllib.error
import urllib.request


def runner_request(path, payload=None, *, label, error_type, token_error):
    token = os.environ.get("SILVER_RUNNER_TOKEN")
    if not token or len(token) < 32:
        raise error_type(token_error)
    request = urllib.request.Request(
        os.environ.get("SILVER_RUNNER_URL", "http://spark-iceberg:8090") + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": "Bearer " + token,
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise error_type(f"{label} runner returned HTTP {exc.code}") from exc


def monitor_job(request, payload, label, error_type):
    job_id = request("/jobs", payload)["job_id"]
    deadline = time.monotonic() + 7500
    while time.monotonic() < deadline:
        result = request("/jobs/" + job_id)
        if result["status"] == "SUCCESS":
            return result
        if result["status"] == "FAILED":
            raise error_type(
                f"{label} {payload['stage']} failed; inspect {result.get('log_path')}")
        time.sleep(15)
    raise error_type(f"{label} {payload['stage']} exceeded monitor deadline")
