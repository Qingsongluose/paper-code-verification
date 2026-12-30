import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runtime_tests.workflow import catalog_web as web


class ReviewLoopTests(unittest.TestCase):
    def setUp(self):
        self.item = web.catalog.profile(3)
        self.original = web.read(web.source_directory(3) / 'pi-proposal.json')['draft']
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def run_trial(self, verdicts):
        calls = []
        def reply(command, **kwargs):
            prompt_file = Path(command[-2][1:])
            calls.append(prompt_file.read_text(encoding='utf-8'))
            if prompt_file.name.startswith('pi-check-'):
                decisions = [{'step': n, 'source': f'demo.sh:L{39+2*n}',
                              'verdict': 'pass', 'reason': 'Documented operation'}
                             for n in range(1, 5)]
                decisions[2].update(verdict=next(verdicts), reason='Check shuffle input at line 45')
                response = {'steps': decisions}
            else:
                response = copy.deepcopy(self.original)
                response['evidence'] = [{'evidence_id': r['evidence_id']} for r in response['evidence']]
            return subprocess.CompletedProcess(command,0,json.dumps(response),'')
        with patch('subprocess.run',side_effect=reply):
            record = web.catalog.generate(self.item,self.directory)
        return record,calls

    def test_revision_feedback_then_pass(self):
        record,calls=self.run_trial(iter(['revise','pass']))
        self.assertTrue(record['agent_review']['passed'])
        self.assertEqual(record['attempt_count'],2)
        self.assertIn('Check shuffle input at line 45',calls[2])
        self.assertEqual(len(calls),4)

    def test_three_rejections_stop(self):
        record,calls=self.run_trial(iter(['revise']*3))
        self.assertEqual(record['stop_reason'],'attempt_limit')
        self.assertFalse(record['validation']['passed'])
        self.assertEqual(len(calls),6)

    def test_invalid_reviewer_answer_blocks(self):
        record,_=self.run_trial(iter(['unknown']))
        self.assertEqual(record['stop_reason'],'review_error')
        self.assertFalse(record['validation']['passed'])
