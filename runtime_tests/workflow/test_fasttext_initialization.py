"""Test diagnostic command changes and saved-artifact checks without Docker."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

from runtime_tests.workflow.investigate_fasttext_initialization import changed_option, check_outputs


class FastTextDiagnosticTests(unittest.TestCase):
    def test_replace_one_option(self):
        self.assertEqual(changed_option('./fasttext supervised -dim 2 -epoch 1', '-dim', 20),
                         './fasttext supervised -dim 20 -epoch 1')

    def test_append_one_option(self):
        self.assertEqual(changed_option('./fasttext supervised -dim 2', '-lr', 0.5),
                         './fasttext supervised -dim 2 -lr 0.5')

    def test_remove_bucket_only(self):
        self.assertEqual(changed_option('./fasttext supervised -bucket 100 -thread 1', '-bucket', None),
                         './fasttext supervised -thread 1')

    def artifacts(self, binary, vectors):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / 'artifacts').mkdir()
        (root / 'artifacts/model.bin').write_bytes(binary)
        (root / 'artifacts/model.vec').write_text(vectors)
        return check_outputs(root / 'result.json', 2)

    def test_empty_files_are_failed_checks_not_exceptions(self):
        checks = self.artifacts(b'', '')
        self.assertEqual(len(checks), 2)
        self.assertTrue(all(not check['passed'] for check in checks))

    def test_valid_header_and_vectors(self):
        checks = self.artifacts(struct.pack('<ii', 793712314, 12), '1 2\nword 0.1 -0.2\n')
        self.assertTrue(all(check['passed'] for check in checks))

    def test_nan_vector_is_rejected(self):
        checks = self.artifacts(struct.pack('<ii', 793712314, 12), '1 2\nword nan 0.2\n')
        self.assertFalse(next(c for c in checks if c['file'] == 'model.vec')['passed'])

    def test_wrong_dimension_is_rejected(self):
        checks = self.artifacts(struct.pack('<ii', 793712314, 12), '1 3\nword 0.1 0.2 0.3\n')
        self.assertFalse(next(c for c in checks if c['file'] == 'model.vec')['passed'])

    def test_wrong_binary_magic_is_rejected(self):
        checks = self.artifacts(struct.pack('<ii', 0, 12), '1 2\nword 0.1 -0.2\n')
        self.assertFalse(next(c for c in checks if c['file'] == 'model.bin')['passed'])


if __name__ == '__main__':
    unittest.main()
