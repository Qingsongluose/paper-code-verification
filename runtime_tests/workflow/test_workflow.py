"""Regression tests for the review gate around the Docker runner.

The tests create a small temporary repository and configuration at runtime.
They therefore do not depend on the third-party paper repositories, which are
deliberately excluded from this public source release. The tests never invoke
Docker or alter the shared tasks.json file.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runtime_tests.workflow.workflow import (
    WORKSPACE,
    analyze_task,
    approve_task,
    create_task,
    execute_task,
)


class WorkflowGateTests(unittest.TestCase):
    def setUp(self) -> None:
        # Keep the temporary configuration below WORKSPACE because the workflow
        # records configuration paths relative to the project root.
        self.tempdir = tempfile.TemporaryDirectory(dir=WORKSPACE / "runtime_tests" / "workflow")
        root = Path(self.tempdir.name)
        self.store = root / "tasks.json"

        # A minimal repository gives the static analyser realistic files to read.
        self.repo = root / "sample_repo"
        self.repo.mkdir()
        (self.repo / "README.md").write_text(
            "# Sample repository\n\nInstall with make, then run ./sample --smoke.\n",
            encoding="utf-8",
        )
        (self.repo / "Makefile").write_text("all:\n\t@echo sample build\n", encoding="utf-8")

        # checked_config deliberately accepts only files below CONFIG_ROOT. The
        # test replaces that root with this temporary directory, so it exercises
        # the same guard without publishing a third-party repository config.
        self.config_root = root / "configs"
        self.config_root.mkdir()
        self.matching_config = self.config_root / "PCV-TEST.json"
        self.matching_config.write_text(
            json.dumps(
                {
                    "paper_id": "PCV-TEST",
                    "project_name": "workflow-test",
                    "repository_path": str(self.repo),
                    "image": "pcv-workflow-test:latest",
                    "resource_limits": {
                        "timeout_seconds": 180,
                        "cpus": 1,
                        "memory": "512m",
                        "pids_limit": 128,
                        "network": "none",
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        self.mismatch_config = self.config_root / "PCV-MISMATCH.json"
        self.mismatch_config.write_text(
            json.dumps(
                {
                    "paper_id": "PCV-MISMATCH",
                    "project_name": "different-repository",
                    "repository_path": str(root / "other_repo"),
                    "image": "pcv-mismatch:latest",
                    "resource_limits": {"timeout_seconds": 180},
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def make_analyzed_task(self) -> dict:
        task = create_task(self.repo, project="workflow test", store_path=self.store)
        return analyze_task(task["task_id"], store_path=self.store)

    def test_execution_cannot_skip_human_approval(self) -> None:
        task = self.make_analyzed_task()
        self.assertEqual(task["state"], "awaiting_human_confirmation")
        with self.assertRaisesRegex(ValueError, "approved ready_to_execute"):
            with patch("runtime_tests.workflow.workflow.CONFIG_ROOT", self.config_root):
                execute_task(task["task_id"], self.matching_config, dry_run=True, store_path=self.store)

    def test_approved_task_produces_plan_without_running_docker(self) -> None:
        task = self.make_analyzed_task()
        approved = approve_task(task["task_id"], "Test Reviewer", "Configuration reviewed.", store_path=self.store)
        with patch("runtime_tests.workflow.workflow.CONFIG_ROOT", self.config_root):
            planned = execute_task(approved["task_id"], self.matching_config, dry_run=True, store_path=self.store)
        self.assertEqual(planned["state"], "ready_to_execute")
        self.assertEqual(planned["execution_plan"]["image"], "pcv-workflow-test:latest")
        self.assertEqual(planned["execution_plan"]["limits"]["timeout_seconds"], 180)

    def test_mismatched_project_config_is_rejected(self) -> None:
        task = self.make_analyzed_task()
        approved = approve_task(task["task_id"], "Test Reviewer", "Configuration reviewed.", store_path=self.store)
        with self.assertRaisesRegex(ValueError, "does not match the task repository"):
            with patch("runtime_tests.workflow.workflow.CONFIG_ROOT", self.config_root):
                execute_task(approved["task_id"], self.mismatch_config, dry_run=True, store_path=self.store)

    def test_failed_preflight_does_not_start_runner(self) -> None:
        task = self.make_analyzed_task()
        approved = approve_task(task['task_id'], 'Test Reviewer', 'Synthetic test only.', store_path=self.store)
        config = json.loads(self.matching_config.read_text(encoding='utf-8'))
        config.update(project='LIBLINEAR', dockerfile='synthetic/Dockerfile')
        self.matching_config.write_text(json.dumps(config), encoding='utf-8')
        with patch('runtime_tests.workflow.workflow.CONFIG_ROOT', self.config_root), \
             patch('runtime_tests.workflow.workflow.liblinear_preflight', return_value={'passed': False, 'checks': []}), \
             patch('runtime_tests.workflow.workflow.subprocess.run') as executor:
            with self.assertRaisesRegex(ValueError, 'prerequisites not met'):
                execute_task(approved['task_id'], self.matching_config, store_path=self.store)
            executor.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
