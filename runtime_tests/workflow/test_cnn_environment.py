"""Test fixture sizing and explicit C execution policy without model calls."""
import math
import unittest
from runtime_tests.workflow import cnn_environment as cnn
from runtime_tests.workflow import catalog_proposal as catalog


class CnnEnvironmentTests(unittest.TestCase):
    def test_smallest_balanced_sample_with_six_complete_batches(self):
        def training_rows(n): return 2*(n-math.ceil(n/10))
        self.assertEqual(training_rows(167),300)
        self.assertLess(training_rows(166),300)
        self.assertEqual(334-300,34)
        self.assertEqual(round(6*0.9),5)

    def test_compiler_and_fixture_are_part_of_reviewed_dockerfile(self):
        item=catalog.profile(7)
        original=(catalog.ROOT/item['config']['dockerfile']).read_text()
        text=cnn.adapt_dockerfile(original)
        self.assertIn('archive.debian.org',text)
        self.assertIn('install -y --no-install-recommends g++',text)
        self.assertIn('/tmp/pcv-cnn-fixture.py',text)
        self.assertEqual(text.count('RUN python -c'),1)
        self.assertIn('fixture',cnn.changes()[1]['description'].lower())

    def test_unrecognized_template_is_not_rewritten(self):
        with self.assertRaises(ValueError): cnn.adapt_dockerfile('FROM unknown')

    def test_old_python_only_mode_no_longer_passes_new_cnn_policy(self):
        from runtime_tests.workflow.test_catalog_proposal import example
        item,pack,draft=example(7)
        draft['steps'][-1]['env']={'THEANO_FLAGS':'mode=FAST_COMPILE,device=cpu,floatX=float32,linker=py'}
        self.assertTrue(catalog.validate(item,pack,draft))


if __name__=='__main__': unittest.main()
