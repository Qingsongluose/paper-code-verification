"""Contract/step-compiler tests; model performance is measured separately."""
import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from runtime_tests.workflow import catalog_proposal as m


def example(index):
    item=m.profile(index); pack,public=m.collect(item)
    line=next(line for line in public['files'][0]['lines'] if line['text'].strip())
    if index in (2,5):
        pattern='python bhtsne.py' if index==2 else 'deepwalk --input'
        line=next(line for line in public['files'][0]['lines'] if pattern in line['text'])
    steps=[]; intermediates=[]; outputs=[]
    for i,spec in enumerate(item['specs']):
        argv=list(spec['prefix'])
        if spec['positionals']:
            argv += ['/evidence/result.model' if p=='OUTPUT' else p for p in spec['positionals']]
            if 'OUTPUT' in spec['positionals']: outputs.append('result.model')
        else:
            for flag,value in spec['inputs'].items():
                if value=='GENERATED': value=intermediates[0] if flag=='-vocab-file' else intermediates[2]
                argv += [flag,value]
            for flag,suffixes in spec['outputs'].items():
                value='/evidence/result' if suffixes!=[''] else '/evidence/result.emb'
                argv += [flag,value]; outputs += [value.split('/')[-1]+suffix for suffix in suffixes]
            for flag,(low,_) in spec['bounds'].items(): argv += [flag,str(low)]
            for flag,value in spec['fixed'].items(): argv += [flag,value]
            argv += spec['switches']
        step=dict(argv=argv,env={},stdin=None,stdout=None)
        if index==3 and i<3:
            step['stdin']='smoke_corpus.txt' if i<2 else intermediates[1]
            step['stdout']=f'/evidence/intermediate{i}.bin'; intermediates.append(step['stdout'])
        if index==7 and i==2:
            step['env']={'THEANO_FLAGS':m.cnn_environment.FLAGS}
            outputs=['mr.p']
        steps.append(step)
    draft=dict(steps=steps,expected_outputs=outputs,adaptation_reason='Bounded fixture test',
               evidence=[dict(evidence_id=line['id'],evidence_quote=line['text'])],unresolved_items=[])
    return item,pack,draft


class CatalogTests(unittest.TestCase):
    def test_contract_for_all_seven(self):
        for index in range(1,8):
            with self.subTest(index=index):
                item,pack,draft=example(index)
                self.assertEqual(m.validate(item,pack,draft),[])
                self.assertIn(f'PCV_STEP_{len(draft["steps"])}_COMPLETE',m.compile_steps(draft))

    def test_cnn_cannot_drop_environment(self):
        item,pack,draft=example(7); draft['steps'][-1]['env']={}
        self.assertTrue(m.validate(item,pack,draft))

    def test_glove_checks_dependency_order(self):
        item,pack,draft=example(3); draft['steps'][2]['stdin']=draft['steps'][0]['stdout']
        self.assertTrue(m.validate(item,pack,draft))

    def test_unknown_or_shell_program_blocked(self):
        for value in ['sh','python -c','./train;curl','../train']:
            item,pack,draft=example(1); draft['steps'][0]['argv'][0]=value
            self.assertTrue(m.validate(item,pack,draft))

    def test_fake_output_blocked(self):
        item,pack,draft=example(5); draft['expected_outputs']=['fake.txt']
        errors=m.validate(item,pack,draft)
        self.assertTrue(errors)
        self.assertFalse(any('fastText' in error for error in errors))
        self.assertTrue(any('deepwalk' in error for error in errors))

    def test_python_expression_blocked(self):
        item,pack,draft=example(6); draft['steps'][0]['argv'][1]='-c'
        self.assertTrue(m.validate(item,pack,draft))

    def test_resource_range_enforced(self):
        item,pack,draft=example(4); argv=draft['steps'][0]['argv']; argv[argv.index('-thread')+1]='8'
        self.assertTrue(m.validate(item,pack,draft))

    def test_missing_step_or_reference_blocked(self):
        item,pack,draft=example(3); draft['steps'].pop()
        self.assertTrue(m.validate(item,pack,draft))
        item,pack,draft=example(3); draft['evidence'][0]['evidence_quote']='fabricated citation'
        self.assertTrue(m.validate(item,pack,draft))

    def test_bad_structure_returns_errors(self):
        item,pack,draft=example(3)
        for bad in [None,{},[],{'argv':[]}]:
            changed=copy.deepcopy(draft); changed['steps'][-1]=bad
            self.assertTrue(m.validate(item,pack,changed))

    def test_no_change_to_environment_templates(self):
        for index in range(1,8):
            item=m.profile(index)
            self.assertEqual(item['config']['resource_limits']['network'],'none')
            self.assertEqual(item['config']['resource_limits']['timeout_seconds'],180)

    def test_all_reference_errors_are_reported_together(self):
        item,pack,draft=example(2)
        draft['evidence']=[dict(draft['evidence'][0]) for _ in range(9)]
        draft['evidence'][0]['evidence_quote']='not in source'
        errors=m.validate(item,pack,draft)
        self.assertTrue(any('1 to 8' in error for error in errors))
        self.assertTrue(any('does not match' in error for error in errors))

    def test_both_fasttext_outputs_required(self):
        item,pack,draft=example(4); draft['expected_outputs']=draft['expected_outputs'][:1]
        self.assertTrue(m.validate(item,pack,draft))

    def test_reference_selection_copies_source_without_editing_raw(self):
        item,pack,draft=example(2)
        draft['evidence']=[{'evidence_id':draft['evidence'][0]['evidence_id']}]
        resolved=m.resolve_evidence_ids(pack,draft)
        self.assertNotIn('evidence_quote',draft['evidence'][0])
        self.assertIn('python bhtsne.py',resolved['evidence'][0]['evidence_quote'])
        self.assertEqual(m.validate(item,pack,resolved),[])

    def test_reference_selection_rejects_unknown_id(self):
        item,pack,draft=example(5); draft['evidence']=[{'evidence_id':'setup.py:L42'}]
        with self.assertRaisesRegex(ValueError,'supplied source'):
            m.resolve_evidence_ids(pack,draft)

    def test_reference_selection_rejects_model_written_quote(self):
        item,pack,draft=example(5)
        with self.assertRaisesRegex(ValueError,'only evidence_id'):
            m.resolve_evidence_ids(pack,draft)

    def test_valid_but_unrelated_source_does_not_support_entry(self):
        item,pack,draft=example(5)
        readme=next(file for name,file in pack['files'].items() if name.lower().startswith('readme'))
        line=next(line for line in readme['lines'] if line['text'].strip() and 'deepwalk --' not in line['text'])
        pack['allowed_evidence_ids'].add(line['id'])
        draft['evidence']=[dict(evidence_id=line['id'],evidence_quote=line['text'])]
        self.assertTrue(any('usage line' in error for error in m.validate(item,pack,draft)))

    def test_generation_preserves_raw_ids_and_saves_resolved_quotes(self):
        item,pack,draft=example(2)
        draft['evidence']=[{'evidence_id':draft['evidence'][0]['evidence_id']}]
        with tempfile.TemporaryDirectory() as temp:
            reviews = [{'step': i, 'verdict': 'pass', 'source': draft['evidence'][0]['evidence_id'],
                        'reason': 'Documented usage'} for i in range(1, len(draft['steps']) + 1)]
            with patch('runtime_tests.workflow.proposal.subprocess.run', side_effect=[
                subprocess.CompletedProcess([], 0, json.dumps(draft), ''),
                subprocess.CompletedProcess([], 0, json.dumps({'steps': reviews}), '')]):
                result=m.generate(item,Path(temp))
        self.assertTrue(result['validation']['passed'])
        self.assertNotIn('evidence_quote',result['raw_draft']['evidence'][0])
        self.assertIn('evidence_quote',result['draft']['evidence'][0])


if __name__=='__main__': unittest.main()
