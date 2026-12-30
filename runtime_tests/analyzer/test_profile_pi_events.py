import unittest
from runtime_tests.analyzer.profile_pi_events import EventAudit


class EventAuditTests(unittest.TestCase):
    def test_distinguish_thinking_and_text(self):
        audit = EventAudit()
        for kind, elapsed in [('thinking_delta', 2), ('thinking_delta', 12), ('text_delta', 13), ('text_delta', 15)]:
            audit.consume({'type': 'message_update', 'assistantMessageEvent': {'type': kind, 'delta': 'x'}}, elapsed)
        self.assertEqual(audit.summary()['thinking_interval_seconds'], 10)
        self.assertEqual(audit.summary()['text_interval_seconds'], 2)

    def test_authoritative_message_only(self):
        audit = EventAudit()
        audit.consume({'type': 'message_end', 'message': {'role': 'user'}}, 1)
        audit.consume({'type': 'message_end', 'message': {'role': 'assistant', 'content': [{'type': 'thinking', 'thinking': 'abc'}, {'type': 'text', 'text': '{}'}], 'usage': {'output': 5}, 'stopReason': 'stop'}}, 4)
        audit.consume({'type': 'agent_settled'}, 5)
        self.assertEqual(audit.summary()['assistant_message_count'], 1)
        self.assertEqual(audit.summary()['messages'][0]['thinking_characters'], 3)
        self.assertEqual(audit.summary()['settled_seconds'], 5)

    def test_no_missing_time_fabricated(self):
        audit = EventAudit()
        self.assertIsNone(audit.summary()['first_text_seconds'])
        self.assertIsNone(audit.summary()['thinking_interval_seconds'])

    def test_tool_use_counted(self):
        audit = EventAudit()
        audit.consume({'type': 'tool_execution_start', 'toolName': 'bash'}, 1)
        self.assertEqual(audit.summary()['tool_execution_count'], 1)


if __name__ == '__main__':
    unittest.main()
