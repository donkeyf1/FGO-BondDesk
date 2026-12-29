"""离线调试入口只运行白名单分组，并与实际用户目录隔离。"""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tools import module_panel as panel


class ModulePanel(unittest.TestCase):
    def test_curated_paths_are_unique_and_local(self):
        paths = [p for key in panel.GROUPS for p in panel.files(key)]
        self.assertEqual(len(paths), len(set(paths)))
        for path in paths:
            self.assertEqual(path.parent, panel.ROOT / 'tests')
            self.assertRegex(path.name, r'^test_\w+\.(py|js)$')

    def test_group_does_not_share_profile_or_keep_api_key(self):
        with patch.dict(panel.os.environ, LOCALAPPDATA='original', DEEPSEEK_API_KEY='fake'), \
                patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'OK')) as call:
            self.assertTrue(panel.run_group('gear')[0])
            env = call.call_args.kwargs['env']
            self.assertNotEqual(env['LOCALAPPDATA'], 'original')
            self.assertNotIn('DEEPSEEK_API_KEY', env)
            self.assertFalse(Path(env['LOCALAPPDATA']).exists())
            self.assertEqual(panel.os.environ['LOCALAPPDATA'], 'original')
            self.assertIn('-B', call.call_args.args[0])

    def test_worker_blocks_device_access(self):
        with patch.object(panel.sys, 'addaudithook') as install:
            panel.offline_guard('gear')
        guard = install.call_args.args[0]
        with self.assertRaises(PermissionError):
            guard('socket.connect', (None, ('127.0.0.1', 16384)))
        with self.assertRaises(PermissionError):
            guard('subprocess.Popen', ('adb',))

    def test_failure_does_not_hide_next_group_and_sets_exit_code(self):
        events = []
        with patch.object(panel, 'run_group', side_effect=[(False, '具体错误'), (True, 'OK')]):
            result = panel.run(['ce', 'gear'], lambda *e: events.append(e))
        self.assertNotEqual(result, 0)
        self.assertIn('具体错误', events[1][2])
        self.assertIn('通过 1 组，失败 1 组', events[-1][1])

    def test_missing_node_reports_failure(self):
        with patch.object(panel.shutil, 'which', return_value=None):
            ok, detail = panel.run_group('web')
        self.assertFalse(ok)
        self.assertIn('Node.js', detail)
