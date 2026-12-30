import json
import tempfile
import unittest
import subprocess
from pathlib import Path
from unittest.mock import patch
from runtime_tests.workflow import interactive as m
from runtime_tests.workflow.proposal import collect, check, normalize_output_names, generate


class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.repo=Path(self.tmp.name)
        (self.repo/'README').write_text('Run: train heart_scale\nOutput heart_scale.model\n')
        (self.repo/'Makefile').write_text('CC = gcc\n')
        (self.repo/'heart_scale').write_text('1 1:1\n')
        self.pack,_,_=collect(self.repo)
        self.plan={'suggested_argv':['train','heart_scale']}
        self.draft=dict(runtime_argv=['./train','heart_scale','/evidence/heart_scale.model'],expected_outputs=['heart_scale.model'],fixture='none',adaptation_reason='Explicit output mount',evidence=[dict(evidence_id='Makefile:L1',evidence_quote='CC = gcc')],unresolved_items=[])

    def tearDown(self): self.tmp.cleanup()
    def errors(self): return check(self.pack,self.repo,self.plan,self.draft,m.validate_runtime)
    def test_valid_train_proposal(self): self.assertEqual(self.errors(),[])
    def test_missing_input(self):
        self.draft['runtime_argv'][1]='missing'; self.assertTrue(self.errors())
    def test_wrong_output(self):
        self.draft['expected_outputs']=['other.model']; self.assertTrue(self.errors())
    def test_fake_reference(self):
        self.draft['evidence'][0]['evidence_quote']='not source'; self.assertTrue(self.errors())
    def test_fasttext_fixture(self):
        self.plan={'suggested_argv':['./fasttext']}
        self.draft.update(runtime_argv=['./fasttext','supervised','-input','train.txt','-output','/evidence/model','-dim','20','-thread','1'],expected_outputs=['model.bin','model.vec'],fixture='tiny-text-classification')
        self.assertEqual(self.errors(),[])
        self.draft['runtime_argv'][-1]='12'; self.assertTrue(self.errors())
    def test_shell_token(self):
        self.draft['runtime_argv'].append('&&'); self.assertTrue(self.errors())
    def test_evidence_includes_makefile(self):
        self.assertIn('Makefile',self.pack['files'])
    def test_output_normalization_preserves_original(self):
        self.draft['expected_outputs']=['/evidence/heart_scale.model']
        normalized,changes=normalize_output_names(self.draft)
        self.assertEqual(normalized['expected_outputs'],['heart_scale.model'])
        self.assertEqual(self.draft['expected_outputs'],['/evidence/heart_scale.model'])
        self.assertEqual(len(changes),1)
    def test_normalization_does_not_accept_arbitrary_paths(self):
        self.draft['expected_outputs']=['/tmp/output.model']
        normalized,changes=normalize_output_names(self.draft)
        self.assertEqual(changes,[])
        self.assertTrue(check(self.pack,self.repo,self.plan,normalized,m.validate_runtime))
    def test_reuse_preserves_old_task_and_drops_approval(self):
        original=dict(task_id='PCV-UI-12345678',candidate='liblinear',repository=str(self.repo),state='completed',analysis={'validation':{'passed':True}},source_snapshot={'revision':'old'},approval={'reviewer':'old'})
        with patch.object(m,'load',return_value=original),patch.object(m,'fingerprint',return_value={'revision':'old'}),patch.object(m,'make_plan',return_value={}),patch.object(m,'write') as writer,patch.object(m.threading,'Thread'):
            created=m.propose_again(original['task_id'])
            m.WORKER.release()
        self.assertIsNone(created['approval']); self.assertEqual(created['analysis_reused_from'],original['task_id'])
        self.assertEqual(original['approval']['reviewer'],'old'); self.assertEqual(writer.call_count,1)


class RetryTests(unittest.TestCase):
    setUp = ProposalTests.setUp
    tearDown = ProposalTests.tearDown
    def generate_with(self, responses):
        self.output=self.repo/'attempts'; self.output.mkdir(exist_ok=True)
        plan=dict(self.plan,source_command={'source_command':'train heart_scale'},base_image='debian:bookworm-slim',
                  packages=['build-essential'],build_argv=['make','-j2'],resource_limits={})
        def write(path,value): path.write_text(json.dumps(value),encoding='utf-8')
        with patch('runtime_tests.workflow.proposal.subprocess.run',side_effect=responses) as runner:
            result=generate(self.repo,self.output,plan,m.validate_runtime,write)
        return result,runner

    def response(self, value, code=0):
        return subprocess.CompletedProcess([],code,value if isinstance(value,str) else json.dumps(value),'')

    def test_first_success_stops(self):
        result,runner=self.generate_with([self.response(self.draft)])
        self.assertEqual(runner.call_count,1); self.assertEqual(result['stop_reason'],'passed')

    def test_specific_error_and_evidence_sent_to_repair(self):
        bad=dict(self.draft,expected_outputs=['wrong.model'])
        result,runner=self.generate_with([self.response(bad),self.response(self.draft)])
        self.assertEqual(runner.call_count,2); self.assertTrue(result['validation']['passed'])
        prompt=(self.output/'proposal-attempt-2-prompt.md').read_text(encoding='utf-8')
        for text in ('Training output and expected filename must agree','wrong.model','Makefile:L1'):
            self.assertIn(text,prompt)
        self.assertFalse(result['attempts'][0]['validation']['passed'])
        self.assertTrue((self.output/'pi-proposal-attempt-1.json').exists())

    def test_three_failures_stop_and_same_task_does_not_reset(self):
        result,runner=self.generate_with([self.response('{}')]*3)
        self.assertEqual(runner.call_count,3); self.assertEqual(result['stop_reason'],'attempt_limit')
        self.assertFalse(result['validation']['passed'])
        repeated,runner=self.generate_with([])
        self.assertEqual(runner.call_count,0); self.assertEqual(repeated,result)

    def test_third_attempt_can_succeed(self):
        result,runner=self.generate_with([self.response('{}'),self.response('not JSON'),self.response(self.draft)])
        self.assertEqual(runner.call_count,3); self.assertTrue(result['validation']['passed'])

    def test_timeout_stops_without_content_retry(self):
        result,runner=self.generate_with([subprocess.TimeoutExpired('pi',600,output=b'partial')])
        self.assertEqual(runner.call_count,1); self.assertEqual(result['stop_reason'],'timeout')
        self.assertEqual(result['raw_response'],'partial')

    def test_nonzero_exit_never_accepts_valid_json(self):
        result,runner=self.generate_with([self.response(self.draft,1)])
        self.assertEqual(runner.call_count,1); self.assertEqual(result['stop_reason'],'process_error')
        self.assertFalse(result['validation']['passed'])

    def test_launch_error_stops(self):
        result,runner=self.generate_with([FileNotFoundError('node missing')])
        self.assertEqual(result['stop_reason'],'process_error'); self.assertEqual(runner.call_count,1)

    def test_interrupted_attempt_cannot_reset_budget(self):
        with self.assertRaises(KeyboardInterrupt): self.generate_with([KeyboardInterrupt()])
        saved=json.loads((self.output/'pi-proposal.json').read_text())
        self.assertEqual(saved['attempt_count'],1); self.assertEqual(saved['stop_reason'],'in_progress')
        with self.assertRaisesRegex(ValueError,'already started'): self.generate_with([])

    def test_failure_returns_to_review_without_execution(self):
        task=dict(repository=str(self.repo),plan={},source_snapshot={})
        failure=dict(draft=None,validation=dict(passed=False,errors=['bad proposal']))
        with patch.object(m,'load',return_value=task),patch.object(m,'generate_proposal',return_value=failure),patch.object(m,'fingerprint',return_value={}),patch.object(m,'update') as update,patch.object(m,'execute_worker') as execute:
            m.finish_proposal('PCV-UI-12345678')
        self.assertEqual(update.call_args.kwargs['state'],'awaiting_review')
        self.assertEqual(update.call_args.kwargs['plan']['proposal_errors'],['bad proposal'])
        execute.assert_not_called()


if __name__=='__main__': unittest.main()
