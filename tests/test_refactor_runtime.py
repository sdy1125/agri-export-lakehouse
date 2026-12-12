"""Behavior contracts for shared runtime code; no live service writes."""
import io
import unittest
from unittest.mock import Mock, patch


class RuntimeTests(unittest.TestCase):
    def test_spark_session_preserves_config_and_stops_on_error(self):
        from lakehouse_runtime import spark_session
        builder = Mock()
        builder.appName.return_value = builder
        builder.config.return_value = builder
        spark = builder.getOrCreate.return_value
        with patch.dict('sys.modules', {'pyspark': Mock(),
                                        'pyspark.sql': Mock(SparkSession=Mock(builder=builder))}):
            with self.assertRaisesRegex(ValueError, 'business failure'):
                with spark_session('silver-test', log_level='WARN') as actual:
                    self.assertIs(actual, spark)
                    raise ValueError('business failure')
        builder.appName.assert_called_once_with('silver-test')
        builder.config.assert_called_once_with('spark.sql.session.timeZone', 'UTC')
        spark.sparkContext.setLogLevel.assert_called_once_with('WARN')
        spark.stop.assert_called_once_with()

    def test_bronze_stream_checksum_always_releases_connection(self):
        from bronze_ingestion.objects import object_checksum
        import hashlib
        response = Mock(wraps=io.BytesIO(b'original bytes'))
        response.release_conn = Mock()
        client = Mock()
        client.get_object.return_value = response
        self.assertEqual(object_checksum(client, 'bronze', 'key'),
                         (14, hashlib.sha256(b'original bytes').hexdigest()))
        response.close.assert_called_once()
        response.release_conn.assert_called_once()
        response = Mock()
        response.read.side_effect = OSError('broken stream')
        client.get_object.return_value = response
        with self.assertRaises(OSError):
            object_checksum(client, 'bronze', 'key')
        response.close.assert_called_once()
        response.release_conn.assert_called_once()

    def test_runner_monitor_success_failure_timeout(self):
        from lakehouse_runner import monitor_job
        request = Mock(side_effect=[{'job_id': 'job-1'}, {'status': 'RUNNING'},
                                    {'status': 'SUCCESS', 'log_path': '/tmp/job.log'}])
        with patch('lakehouse_runner.time.sleep') as sleep:
            result = monitor_job(request, {'stage': 'facts'}, 'Gold', RuntimeError)
        self.assertEqual(result['status'], 'SUCCESS')
        sleep.assert_called_once_with(15)
        self.assertEqual(request.call_args_list[1].args, ('/jobs/job-1',))
        request = Mock(side_effect=[{'job_id': 'j'}, {'status': 'FAILED', 'log_path': 'x'}])
        with self.assertRaisesRegex(RuntimeError, 'Gold facts failed; inspect x'):
            monitor_job(request, {'stage': 'facts'}, 'Gold', RuntimeError)
        with patch('lakehouse_runner.time.monotonic', side_effect=[0, 7501]):
            with self.assertRaisesRegex(RuntimeError, 'exceeded monitor deadline'):
                monitor_job(Mock(return_value={'job_id': 'j'}), {'stage': 'facts'}, 'Gold', RuntimeError)


class MergeContractTests(unittest.TestCase):
    def test_merge_modes_preserve_null_safe_keys_and_write_semantics(self):
        from silver.storage import merge_rows
        spark = Mock()
        field = lambda name: Mock(name=name)
        schema = [field('key'), field('value')]
        schema[0].name, schema[1].name = 'key', 'value'
        spark.table.return_value.schema = schema
        for update, matched in [
            ('changed', 'WHEN MATCHED AND (NOT (t.value <=> s.value)) THEN UPDATE SET * '),
            ('always', 'WHEN MATCHED THEN UPDATE SET * '),
            (None, ''),
        ]:
            merge_rows(spark, 'lakehouse.test.rows', [{'key': 'id'}], ['key'],
                       view='_test', update=update)
            spark.sql.assert_called_with(
                'MERGE INTO lakehouse.test.rows t USING _test s ON t.key <=> s.key '
                + matched + 'WHEN NOT MATCHED THEN INSERT *')
            self.assertEqual(spark.createDataFrame.call_args.args[0], [('id', None)])
        spark.reset_mock()
        merge_rows(spark, 'unused', [], ['key'], view='_test')
        spark.table.assert_not_called()
        spark.sql.assert_not_called()


class RunnerTransportTests(unittest.TestCase):
    def test_http_transport_retains_token_payload_and_timeout(self):
        import json
        from lakehouse_runner import runner_request
        response = Mock()
        response.read.return_value = b'{"job_id":"j"}'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch.dict('os.environ', {'SILVER_RUNNER_TOKEN': 'a' * 32,
                                      'SILVER_RUNNER_URL': 'http://runner:8090'}):
            with patch('lakehouse_runner.urllib.request.urlopen', return_value=response) as send:
                self.assertEqual(runner_request('/jobs', {'stage': 'facts'}, label='Gold',
                                               error_type=RuntimeError, token_error='missing'),
                                 {'job_id': 'j'})
                request = send.call_args.args[0]
                self.assertEqual(request.full_url, 'http://runner:8090/jobs')
                self.assertEqual(request.get_header('Authorization'), 'Bearer ' + 'a' * 32)
                self.assertEqual(json.loads(request.data), {'stage': 'facts'})
                self.assertEqual(send.call_args.kwargs['timeout'], 30)

    def test_short_token_fails_without_network(self):
        from lakehouse_runner import runner_request
        with patch.dict('os.environ', {'SILVER_RUNNER_TOKEN': 'short'}):
            with patch('lakehouse_runner.urllib.request.urlopen') as send:
                with self.assertRaisesRegex(RuntimeError, 'original token message'):
                    runner_request('/jobs', label='Silver', error_type=RuntimeError,
                                   token_error='original token message')
                send.assert_not_called()
