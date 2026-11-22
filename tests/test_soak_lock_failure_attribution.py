#!/usr/bin/env python3
"""Real invalid-fd lock failures identify acquire/unlock without a live cluster."""
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'scripts/soak/workload.py'
sys.path.insert(0, str(SOURCE.parent))


class LockAttribution(unittest.TestCase):
    def test_each_lock_phase(self):
        source = SOURCE.read_text()
        calls = (
            'fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)',
            'fcntl.flock(f,fcntl.LOCK_UN)',
            'fcntl.lockf(f,fcntl.LOCK_EX|fcntl.LOCK_NB,32)',
            'fcntl.lockf(f,fcntl.LOCK_UN,32)',
        )
        for call in calls:
            with self.subTest(call=call), tempfile.TemporaryDirectory() as tmp:
                # Keep the production filename/line table; only this call receives
                # an invalid fd. The real C syscall raises in operation's frame.
                module = types.ModuleType('lock_attribution_fixture')
                module.__file__ = str(Path(tmp) / 'workload.py')
                injected = source.replace(call, call.replace('(f,', '(999999,'))
                self.assertNotEqual(injected, source)
                exec(compile(injected, str(SOURCE), 'exec'), module.__dict__)
                with patch.object(module.os, 'setxattr', create=True), \
                     patch.object(module.os, 'getxattr', return_value=b'bounded', create=True), \
                     patch.object(module.os, 'removexattr', create=True):
                    result = module.operation(tmp, tmp, 'fixture', 0, 6973, 'attributes')
                self.assertFalse(result['ok'])
                self.assertEqual(result['errno'], 9)
                self.assertNotIn('cleanup_error', result)
                detail = json.loads((Path(tmp) / 'failure-detail.json').read_text())
                self.assertEqual(detail['total'], 1)
                self.assertEqual(detail['events'][0]['statement'], call)
                self.assertFalse((Path(tmp) / 'fixture/0').exists())


if __name__ == '__main__':
    unittest.main()
