"""Exercise pre-approval gating and evidence routing without Docker or a model."""
import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from runtime_tests.workflow import catalog_web as web
from runtime_tests.workflow.executor_checks import diagnose
from runtime_tests.workflow import test_catalog_web


class CapabilityWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_catalog_web.CatalogWebTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_supported_to_unsupported_and_back(self):
        task = self.fixture.saved()
        self.assertTrue(task['capability_check']['passed'])
        item = copy.deepcopy(web.catalog.profile(1))
        item['config']['required_capabilities'] = ['cpu', 'concurrent_services']
        with patch.object(web.catalog, 'profile', return_value=item), patch.object(web, 'execute_worker') as run:
            rejected = web.decide(task['task_id'], task['plan_hash'], 'Reviewer', 'Run', True)
            self.assertIsNone(rejected['approval'])
            self.assertIsNone(rejected['plan_hash'])
            self.assertIn('concurrent_services', rejected['error'])
            self.assertEqual(web.prepare_review(task['task_id'])['state'], 'needs_revision')
            run.assert_not_called()
        restored = web.prepare_review(task['task_id'])
        self.assertEqual(restored['state'], 'awaiting_review')
        self.assertIsNone(restored['approval'])

    def test_runner_path_violation_routes_to_runner(self):
        task = self.fixture.saved()
        web.core.WORKER.acquire()
        with patch.object(web.trial, 'execute', return_value={'result':'foreign/result.json'}):
            web.execute_worker(task['task_id'])
        self.assertEqual(web.load(task['task_id'])['diagnosis']['route'], 'runner')

    def test_failure_routes(self):
        with TemporaryDirectory() as name:
            directory = Path(name)
            (directory / 'stderr.log').write_text('cannot open corpus: No such file or directory')
            for build, run, timeout, valid, route in [
                (1,None,False,False,'environment'), (0,1,False,False,'missing_path'),
                (0,None,True,False,'timeout'), (0,0,False,False,'output'),
                (0,0,False,True,None)]:
                with self.subTest(route=route):
                    result = dict(execution=dict(build_exit_code=build,run_exit_code=run,timed_out=timeout),
                                  outcome='success' if valid else 'failed')
                    decision = diagnose(result,dict(artifact_checks_passed=valid),directory)
                    self.assertEqual(decision and decision['route'], route)
