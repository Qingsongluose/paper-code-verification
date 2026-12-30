"""Synthetic gate tests; these do not count as real model/Docker trials."""
import json
import re
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from runtime_tests.workflow import interactive as m
from runtime_tests.runner.run_verification import run_logged,run_container


class InteractiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        (self.repo / 'heart_scale').write_text('1 1:1\n')
        self.store_patch = patch.object(m, 'STORE', self.root / 'tasks')
        self.store_patch.start()
        self.fp = patch.object(m, 'fingerprint', return_value={'revision':'123','files_sha256':{}})
        self.fp.start()
        self.id='PCV-UI-12345678'
        record={'agent_output':{'observed_install_or_build_commands':[{'command':'make'}],
          'candidate_bounded_smoke_test':{'source_command':'train heart_scale'},'unresolved_items':[]}}
        self.task=dict(task_id=self.id, candidate='repo', repository=str(self.repo), state='awaiting_review',
          history=[], approval=None, plan=m.make_plan(self.repo,record), source_snapshot=m.fingerprint(self.repo))
        m.write(m.folder(self.id)/'task.json',self.task)

    def tearDown(self):
        self.fp.stop()
        self.store_patch.stop()
        self.temp.cleanup()

    def prepare(self):
        return m.prepare(self.id,['./train','heart_scale','/evidence/test.model'],['test.model'],'none','Redirect output only; smoke test')

    def test_generate_reviewable_dockerfile(self):
        task=self.prepare()
        self.assertEqual(task['state'],'plan_ready')
        self.assertIsNone(task['approval'])
        self.assertIn('RUN make -j2',task['plan']['dockerfile_text'])

    def test_fasttext_uses_original_source(self):
        from runtime_tests.workflow.fasttext_environment import ROOT
        (self.repo/'src').mkdir()
        (self.repo/'src/densematrix.cc').write_bytes((ROOT.parent/'runtime_tests/repos/fastText/src/densematrix.cc').read_bytes())
        self.task['candidate']='fastText'
        self.task['plan']['suggested_argv']=['./fasttext','supervised']
        m.write(m.folder(self.id)/'task.json',self.task)
        task=m.prepare(self.id,['./fasttext','supervised','-input','train.txt','-output','/evidence/model'],
                       ['model.bin','model.vec'],'tiny-text-classification','Synthetic smoke input')
        self.assertIsNone(task['approval'])
        self.assertEqual([],task['plan']['source_modifications'])
        self.assertNotIn('patch --binary',task['plan']['dockerfile_text'])

    def test_unapproved_execution_blocked(self):
        with self.assertRaises(ValueError): m.decide(self.id,'bad','user','note',True)

    def test_stale_plan_blocked(self):
        self.prepare()
        with self.assertRaises(ValueError): m.decide(self.id,'old','user','note',True)

    def test_changed_source_blocked(self):
        self.prepare()
        with patch.object(m,'fingerprint',return_value={'revision':'different'}):
            with self.assertRaises(ValueError): m.prepare(self.id,['./train','heart_scale'],['test.model'],'none','note')

    def test_return_invalidates_approval(self):
        task=self.prepare()
        returned=m.decide(self.id,task['plan_hash'],'tester','change output',False)
        self.assertEqual(returned['state'],'awaiting_review')
        self.assertIsNone(returned['approval'])

    def test_reject_shell_operator(self):
        with self.assertRaises(ValueError): m.validate_runtime(self.repo,['./train','heart_scale','&&','rm'],['test.model'],'none')

    def test_reject_host_paths(self):
        with self.assertRaises(ValueError): m.validate_runtime(self.repo,['./train','/etc/passwd'],['test.model'],'none')

    def test_missing_input_blocked(self):
        with self.assertRaises(ValueError): m.validate_runtime(self.repo,['./train','missing.txt'],['test.model'],'none')

    def test_fixture_is_explicit_and_single_line(self):
        self.task['plan']['suggested_argv']=['./fasttext','supervised']
        m.write(m.folder(self.id)/'task.json',self.task)
        task=m.prepare(self.id,['./fasttext','supervised','-input','train.txt','-output','/evidence/model'],['model.bin'],'tiny-text-classification','Synthetic smoke input')
        self.assertIn('\\n',task['plan']['dockerfile_text'])
        self.assertEqual(len(task['plan']['dockerfile_text'].splitlines()),6)

    def test_path_traversal_blocked(self):
        with self.assertRaises(ValueError): m.folder('../123')

    def test_null_candidate_blocked(self):
        with self.assertRaises(ValueError): m.make_plan(self.repo,{'agent_output':{'observed_install_or_build_commands':[{'command':'make'}],'candidate_bounded_smoke_test':None}})

    def test_substituted_program_blocked(self):
        with self.assertRaises(ValueError): m.prepare(self.id,['./other','heart_scale','/evidence/test.model'],['test.model'],'none','change')

    def test_output_not_preserved_blocked(self):
        with self.assertRaises(ValueError): m.prepare(self.id,['./train','heart_scale','test.model'],['test.model'],'none','change')

    def test_catalog_ids_match_result_schema(self):
        self.assertTrue(all(re.fullmatch(r'PCV-[0-9]{2}', value) for value in m.CATALOG_IDS.values()))

    def test_build_timeout_is_passed_and_logged(self):
        path=self.root/'build.log'
        with patch('runtime_tests.runner.run_verification.subprocess.run',side_effect=subprocess.TimeoutExpired(['fake-build'],600)) as command:
            code, _=run_logged(['fake-build'],path,os.environ.copy(),600)
        self.assertEqual(code,124)
        self.assertEqual(command.call_args.kwargs['timeout'],600)
        self.assertIn('BUILD TIMEOUT: 600',path.read_text())

    def test_completed_child_after_long_pause_is_not_in_budget_success(self):
        with patch('runtime_tests.runner.run_verification.subprocess.Popen') as start, \
             patch('runtime_tests.runner.run_verification.time.monotonic',side_effect=[0,181]):
            start.return_value.wait.return_value=0
            code,seconds,expired=run_container(['fake-run'],self.root/'out.log',self.root/'err.log',180,{},Path('docker'),'fake-container')
        self.assertEqual(code,0)
        self.assertEqual(seconds,181)
        self.assertTrue(expired)
        self.assertIn('WALL_CLOCK_LIMIT_EXCEEDED',(self.root/'err.log').read_text())

    def test_completed_child_within_budget_remains_success(self):
        with patch('runtime_tests.runner.run_verification.subprocess.Popen') as start, \
             patch('runtime_tests.runner.run_verification.time.monotonic',side_effect=[0,10]):
            start.return_value.wait.return_value=0
            code,seconds,expired=run_container(['fake-run'],self.root/'out.log',self.root/'err.log',180,{},Path('docker'),'fake-container')
        self.assertEqual((code,seconds,expired),(0,10,False))

    def test_changed_artifact_not_downloadable(self):
        root=m.folder(self.id)/'runs'/'PCV-01-2026-10-09T000000Z'
        (root/'artifacts').mkdir(parents=True)
        file=root/'artifacts'/'test.model'
        file.write_bytes(b'original')
        m.update(self.id,state='completed',result_path=str(root/'result.json'),result={'outputs':[{'name':'test.model','sha256':m.digest(b'original')}]})
        self.assertEqual(m.artifact(self.id,'test.model'),file.resolve())
        file.write_bytes(b'changed')
        with self.assertRaises(ValueError): m.artifact(self.id,'test.model')

    def test_edited_dockerfile_blocks_worker(self):
        task=self.prepare()
        m.update(self.id, approval={'plan_hash':task['plan_hash']})
        (m.folder(self.id)/'Dockerfile').write_text('changed')
        m.WORKER.acquire()
        m.execute_worker(self.id)
        self.assertEqual(m.load(self.id)['state'],'blocked')
        self.assertIn('Dockerfile changed',m.load(self.id)['error'])


if __name__=='__main__': unittest.main()
