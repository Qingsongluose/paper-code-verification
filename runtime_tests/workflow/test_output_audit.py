"""Exercise graph-output and elapsed-time checks using synthetic saved files."""
import json
from pathlib import Path
import tempfile
import unittest

from runtime_tests.workflow.audit_catalog_outputs import audit


class OutputAuditTests(unittest.TestCase):
    def check(self,ids=None,value='0.1',dimension=2,seconds=1):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            run=root/'runs/PCV-05-test'
            (run/'artifacts').mkdir(parents=True)
            (root/'pi-proposal.json').write_text(json.dumps(dict(draft=dict(
                steps=[dict(argv=['deepwalk','--representation-size','2'])],expected_outputs=['graph.emb']))))
            (run/'result.json').write_text(json.dumps(dict(outcome='success',resource_limits=dict(timeout_seconds=180),
                execution=dict(run_seconds=seconds,timed_out=False))))
            if ids is None: ids=list(range(1,35))
            lines=[f'34 {dimension}']+[f'{node} {value} 0.2' for node in ids]
            (run/'artifacts/graph.emb').write_text('\n'.join(lines)+'\n')
            return audit(root,5)

    def test_expected_nodes_and_finite_vectors_pass(self):
        self.assertTrue(self.check()['artifact_checks_passed'])

    def test_duplicate_node_does_not_replace_missing_node(self):
        result=self.check(ids=list(range(1,34))+[33])
        self.assertFalse(result['artifact_checks_passed'])
        check=next(c for c in result['checks'] if c['check']=='Each karate node has one vector')
        self.assertEqual(check['detail']['missing'],['34'])

    def test_nan_is_rejected(self):
        self.assertFalse(self.check(value='nan')['artifact_checks_passed'])

    def test_wrong_dimension_is_rejected(self):
        self.assertFalse(self.check(dimension=3)['artifact_checks_passed'])

    def test_long_pause_is_not_accepted_as_within_budget(self):
        self.assertFalse(self.check(seconds=181)['artifact_checks_passed'])


if __name__=='__main__': unittest.main()
