import unittest
from runtime_tests.analyzer.repair_saved_trial import apply_corrections


class TargetedRepairTests(unittest.TestCase):
    def setUp(self):
        self.draft = {'claims': [{'type': 'output', 'value': 'x'}], 'unresolved_items': [],
                      'observed_install_or_build_commands': [], 'candidate_bounded_smoke_test': None}

    def test_removal_preserves_original(self):
        fixed = apply_corrections(self.draft, {'corrections': [{'index': 0, 'replacement': None, 'reason': 'No evidence'}]}, {0})
        self.assertEqual(fixed['claims'], [])
        self.assertEqual(len(self.draft['claims']), 1)
        self.assertEqual(len(fixed['unresolved_items']), 1)

    def test_unflagged_change_blocked(self):
        with self.assertRaises(ValueError):
            apply_corrections(self.draft, {'corrections': [{'index': 0, 'replacement': None, 'reason': 'x'}]}, {1})

    def test_duplicate_change_blocked(self):
        item = {'index': 0, 'replacement': None, 'reason': 'x'}
        with self.assertRaises(ValueError):
            apply_corrections(self.draft, {'corrections': [item, item]}, {0})

    def test_extra_field_blocked(self):
        with self.assertRaises(ValueError):
            apply_corrections(self.draft, {'corrections': [], 'command': 'run'}, {0})


if __name__ == '__main__':
    unittest.main()
