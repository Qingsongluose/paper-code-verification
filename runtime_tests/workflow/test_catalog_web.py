"""Web-controller gates with real saved plans; no model calls or Docker runs."""
import copy
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from runtime_tests.workflow import catalog_web as web


class CatalogWebTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store_patch=patch.object(web,'STORE',Path(self.temp.name))
        self.store_patch.start(); self.addCleanup(self.store_patch.stop)
        self.worker_patch=patch.object(web.core,'WORKER',threading.Lock())
        self.worker_patch.start(); self.addCleanup(self.worker_patch.stop)
        self.health_patch=patch.object(web,'health',return_value=dict(docker=dict(ready=True),model=dict(ready=True),busy=False))
        self.health_patch.start(); self.addCleanup(self.health_patch.stop)

    def saved(self,index=1):
        task_id=f'PCV-WEB-{index:08X}'
        task=dict(task_id=task_id,index=index,candidate=web.catalog.NAMES[index-1],label=web.LABELS[index-1],
                  mode='saved',state='proposing',created_at=web.core.now(),updated_at=web.core.now(),history=[],approval=None,error=None)
        web.save(task)
        web.core.WORKER.acquire()
        with patch.object(web.catalog,'generate') as model:
            web.generate_worker(task_id)
        model.assert_not_called()
        return web.view(task_id)

    def test_all_seven_saved_plans_reach_review(self):
        for index in range(1,8):
            with self.subTest(index=index):
                task=self.saved(index)
                self.assertEqual(task['state'],'awaiting_review',task.get('error'))
                self.assertIsNone(task['approval'])
                self.assertIn('PCV_STEP_',task['command'])
                self.assertEqual(task['proposal']['new_model_calls'],0)

    def test_old_baseline_parameters_are_not_current_plan_notes(self):
        for index in (3,4):
            task=self.saved(index)
            self.assertFalse(any(entry['kind']=='test_scope' for entry in task['modifications']))

    def test_stale_hash_cannot_start_runner(self):
        task=self.saved()
        with patch.object(web,'execute_worker') as execute:
            with self.assertRaises(ValueError): web.decide(task['task_id'],'stale','Reviewer','Checked',True)
        execute.assert_not_called()

    def test_empty_reviewer_is_rejected(self):
        task=self.saved()
        with self.assertRaises(ValueError): web.decide(task['task_id'],task['plan_hash'],'','Checked',True)

    def test_return_does_not_execute(self):
        task=self.saved()
        with patch.object(web,'execute_worker') as execute:
            result=web.decide(task['task_id'],task['plan_hash'],'Reviewer','Change the output',False)
        execute.assert_not_called()
        self.assertEqual(result['state'],'needs_revision')
        self.assertIsNone(result['approval'])

    def test_returned_plan_can_be_edited_and_reviewed_again(self):
        task=self.saved()
        web.decide(task['task_id'],task['plan_hash'],'Reviewer','Clarify the input',False)
        draft=copy.deepcopy(task['draft'])
        draft['adaptation_reason']='Use the existing heart_scale sample.'
        changed=web.edit(task['task_id'],draft,'Clarified the requested input')
        self.assertEqual(changed['state'],'awaiting_review')
        self.assertIsNone(changed['approval'])

    def test_retry_reuses_exact_checked_plan_with_new_review(self):
        original=self.saved()
        task=web.load(original['task_id'])
        task.update(task_id='PCV-WEB-AAAAAAAA',state='proposing',source_task_id=original['task_id'],approval=None)
        web.save(task)
        web.core.WORKER.acquire()
        with patch.object(web.catalog,'generate') as model:
            web.generate_worker(task['task_id'])
        model.assert_not_called()
        retried=web.view(task['task_id'])
        self.assertEqual(retried['state'],'awaiting_review')
        self.assertIsNone(retried['approval'])
        self.assertEqual(retried['draft'],original['draft'])
        self.assertIn(original['task_id'],retried['proposal']['saved_plan_source'])

    def test_retry_cannot_select_a_different_repository(self):
        source=self.saved()
        with self.assertRaisesRegex(ValueError,'same repository'):
            web.start('GloVe','saved',source['task_id'])

    def test_changed_dockerfile_blocks_approval(self):
        task=self.saved()
        (web.folder(task['task_id'])/'trial/Dockerfile').write_text('changed')
        with self.assertRaisesRegex(ValueError,'files changed'):
            web.decide(task['task_id'],task['plan_hash'],'Reviewer','Checked',True)

    def test_edit_rechecks_and_changes_hash(self):
        task=self.saved()
        draft=copy.deepcopy(task['draft'])
        draft['adaptation_reason']='Reviewed the supplied small classification input.'
        result=web.edit(task['task_id'],draft,'Clarify the input')
        self.assertNotEqual(task['plan_hash'],result['plan_hash'])
        self.assertIsNone(result['approval'])
        self.assertTrue((web.folder(task['task_id'])/'trial/pi-proposal.generated.json').exists())

    def test_fake_output_edit_is_rejected(self):
        task=self.saved()
        draft=copy.deepcopy(task['draft']); draft['expected_outputs']=['fake.txt']
        with self.assertRaises(ValueError): web.edit(task['task_id'],draft,'Try incorrect file')

    def test_invalid_candidate_is_rejected(self):
        with self.assertRaises(ValueError): web.start('https://example.com/repo')

    def test_offline_model_does_not_start_fresh_call(self):
        with patch.object(web,'health',return_value=dict(model=dict(ready=False))):
            with self.assertRaisesRegex(ValueError,'not connected'): web.start('liblinear','fresh')

    def test_task_path_traversal_is_rejected(self):
        with self.assertRaises(ValueError): web.folder('../../something')

    def test_unfinished_outputs_cannot_be_downloaded(self):
        task=self.saved()
        with self.assertRaises(ValueError): web.artifact(task['task_id'],'model.bin')

    def test_busy_worker_blocks_second_task(self):
        web.core.WORKER.acquire()
        try:
            with self.assertRaisesRegex(ValueError,'active'): web.start('liblinear','saved')
        finally: web.core.WORKER.release()


if __name__=='__main__': unittest.main()
