"""本地模拟 BBC 的长度前缀回复，覆盖脚本绑定诊断。"""
import json
import unittest
from unittest.mock import patch

import bridge


class ScriptBindErrors(unittest.TestCase):
    def exchange(self, reply):
        body = json.dumps(reply).encode('utf-8')
        with patch.object(bridge.socket, 'create_connection') as connect:
            sock = connect.return_value.__enter__.return_value
            sock.recv.side_effect = (len(body).to_bytes(4, 'big'), body)
            return bridge._exchange('bond_script_bind', {})

    def test_known_errors_have_distinct_hints(self):
        for error, hint in {
            'stale or busy': '第一标签页仍在运行或设置已变化',
            'editing': '结束 BBC 的脚本编辑',
            'invalid strategy': '助战位和脚本的特殊按键',
            'unknown servant': '从者名称与 BBC 国服资料',
            'readback': '配置回读不一致',
        }.items():
            with self.subTest(error=error), self.assertRaisesRegex(RuntimeError, hint):
                self.exchange({'success': False, 'error': error})

    def test_unrecognized_replies_never_echo_private_text(self):
        private = 'editing\nsecret-token / private/script.json'
        for reply in ({'error': private}, {'error': [private]}, {'error': {'message': private}},
                      {'reason': private}, [private], None):
            with self.subTest(reply=reply):
                with self.assertRaises(RuntimeError) as raised:
                    self.exchange(reply)
                self.assertEqual(str(raised.exception),
                                 'BBC 未接受本段脚本。请检查脚本版本、从者名称，并确认 BBC 第一标签页没有正在编辑或运行的任务。')

    def test_accepted_script(self):
        self.assertEqual(self.exchange({'success': True}), {'success': True})
