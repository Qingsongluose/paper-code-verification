import unittest
from runtime_tests.analyzer.response_contract import parse_object, check_shape, validate_response


class ResponseContractTests(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(parse_object('{"a":1}')[1]['mode'], 'plain_json')

    def test_single_fence(self):
        self.assertEqual(parse_object('```json\n{"a":1}\n```')[0], {'a': 1})

    def test_reject_ambiguous(self):
        for text in ['Here is JSON:\n```json\n{}\n```', '{} {}', '```json\n{}\n```\n```json\n{}\n```', '[]', '{"a":1,"a":2}', '{"a":NaN}', '```json\n{\n```']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_object(text)

    def test_missing_fields(self):
        self.assertTrue(check_shape({'claims': []}))

    def test_no_approval(self):
        raw = '{"claims":[],"observed_install_or_build_commands":[],"candidate_bounded_smoke_test":null,"unresolved_items":[]}'
        checked = validate_response({'files': {}}, raw)
        self.assertTrue(checked['validation']['passed'])
        self.assertFalse(checked['approved_for_execution'])


if __name__ == '__main__':
    unittest.main()
