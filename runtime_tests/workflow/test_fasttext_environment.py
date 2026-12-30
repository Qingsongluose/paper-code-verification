"""Check that the tested source fix is visible and bound to reviewed plans."""
import base64
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from runtime_tests.workflow import fasttext_environment as env


class FastTextEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo=Path(self.temp.name)
        (self.repo/'src').mkdir()
        original=env.ROOT.parent/'runtime_tests/repos/fastText/src/densematrix.cc'
        (self.repo/'src/densematrix.cc').write_bytes(original.read_bytes())
        self.template='FROM debian:bookworm-slim\nCOPY . .\nRUN make -j2\n'

    def test_embedded_patch_matches_tested_bytes_and_is_applied_before_make(self):
        text,changes=env.add_initialization_fix(self.template,self.repo)
        encoded=re.search(r"&& printf '%s' '([^']+)'",text).group(1)
        self.assertEqual(base64.b64decode(encoded),env.PATCH_PATH.read_bytes())
        self.assertLess(text.index('patch --binary'),text.index('RUN make -j2'))
        self.assertEqual(changes[0]['kind'],'compatibility')
        self.assertIn(env.PATCH_SHA256,changes[0]['description'])

    def test_unknown_source_is_not_patched(self):
        (self.repo/'src/densematrix.cc').write_text('different source')
        with self.assertRaisesRegex(ValueError,'recorded'):
            env.add_initialization_fix(self.template,self.repo)

    def test_changed_patch_is_not_accepted(self):
        with patch.object(Path,'read_bytes',side_effect=[(self.repo/'src/densematrix.cc').read_bytes(),b'changed patch']):
            with self.assertRaisesRegex(ValueError,'patch changed'):
                env.add_initialization_fix(self.template,self.repo)

    def test_missing_build_step_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'one Make'):
            env.add_initialization_fix('FROM example\n',self.repo)


if __name__=='__main__': unittest.main()
