"""Publication-gated Gold build over the bounded internal Spark runner."""

import hashlib
from datetime import datetime, timedelta, timezone

from airflow.sdk import dag, task, get_current_context
from airflow.sdk.exceptions import AirflowFailException
from lakehouse_runner import monitor_job, runner_request


def _request(path, payload=None):
    return runner_request(path, payload, label="Gold",
                          error_type=AirflowFailException,
                          token_error="Runner token is not configured")

@dag(dag_id="gold_build", schedule=None,
     start_date=datetime(2026, 1, 1, tzinfo=timezone.utc), catchup=False,
     max_active_runs=1, default_args={"retries": 2,
                                      "retry_delay": timedelta(minutes=2)},
     tags=["gold", "spark", "iceberg"])
def gold_build():
    @task(execution_timeout=timedelta(hours=3), retries=2,
          retry_delay=timedelta(minutes=2))
    def run_stage(stage):
        context = get_current_context()
        run_id = f"{context['run_id']}:{stage}:{context['ti'].try_number}"
        manifest_id = "gold-" + hashlib.sha256(
            context["run_id"].encode()).hexdigest()[:24]
        expected = (context["dag_run"].conf or {}).get("expected_silver_batch_id")
        if context["run_id"].startswith("pipeline-gold-"):
            silver_run = "pipeline-silver-" + context["run_id"][len("pipeline-gold-"):]
            derived = "silver-" + hashlib.sha256(silver_run.encode()).hexdigest()[:24]
            if expected and expected != derived:
                raise AirflowFailException("Gold expected Silver batch ID mismatch")
            expected = derived
        request = {"pipeline": "gold", "stage": stage, "run_id": run_id,
                   "manifest_id": manifest_id}
        if expected:
            request["expected_silver_batch_id"] = expected
        return monitor_job(_request, request, "Gold", AirflowFailException)

    ready = run_stage.override(task_id="resolve_silver")("inspect_input")
    foundation = run_stage.override(task_id="create_gold_storage")("foundation")
    dimensions = run_stage.override(task_id="build_dimensions_bridge")("dimensions")
    facts = run_stage.override(task_id="build_facts_lineage")("facts")
    publication = run_stage.override(task_id="validate_publish")("publish")
    ready >> foundation >> dimensions >> facts >> publication


gold_build()
