"""验证查 Codex 额度的本地连接只发额度请求，不开对话、不替你批准任何东西。"""

import json
import unittest
from unittest.mock import Mock

from petapp.codex_rpc import CodexTransport


class QuotaClientTests(unittest.TestCase):
    def test_quota_read_only_sends_account_request_without_starting_turn(self):
        transport = CodexTransport(lambda *_: None)
        transport._connect = Mock()
        transport.rpc = Mock(return_value={'rateLimits': {}})
        self.assertEqual(transport.read_rate_limits('.'), {'rateLimits': {}})
        transport._connect.assert_called_once_with('.', quota_only=True)
        transport.rpc.assert_called_once_with('account/rateLimits/read', {}, timeout=20)

    def test_server_requests_are_refused_not_approved(self):
        transport = CodexTransport(lambda *_: None)
        sent = []
        transport._write = sent.append
        transport.handle({'id': 7, 'method': 'item/commandExecution/requestApproval', 'params': {}})
        self.assertEqual(sent[0]['id'], 7)
        self.assertIn('error', sent[0])
        self.assertNotIn('result', json.dumps(sent[0]))


if __name__ == '__main__':
    unittest.main()
