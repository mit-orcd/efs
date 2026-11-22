"""Manifest and lease refusal controls; no EFS fixture or service changes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/soak'))
from diagnostic_lease import DiagnosticLease
from continuous_coverage import CoverageStop, run_suite


class LeaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.manifest = dict(remote_root=str(self.root), identity='mac-continuous-diagnostic-test',
                             source='a'*40, harness_source='b'*40, guards={'lease_seconds':90})
        self.write('run.json', self.manifest)
        self.write('lease.json', dict(allow_write=True, valid_until=190))
        self.check = DiagnosticLease(self.root, self.manifest, clock=lambda:100)

    def write(self, name, value):
        (self.root/name).write_text(json.dumps(value))

    def test_expiry_and_strict_types(self):
        self.assertTrue(self.check())
        for until in (100, 99, 191, True, '150', float('nan'), float('inf')):
            self.write('lease.json', dict(allow_write=True, valid_until=until))
            self.assertFalse(self.check(), repr(until))
        for allowed in (1, 'true', False, None):
            self.write('lease.json', dict(allow_write=allowed, valid_until=150))
            self.assertFalse(self.check())

    def test_manifest_pinning_and_drain(self):
        for field, value in [('source','c'*40), ('harness_source','d'*40),
                             ('guards',{'lease_seconds':90.0}), ('identity','another')]:
            self.write('run.json', dict(self.manifest, **{field:value}))
            self.assertFalse(self.check())
        self.write('run.json', self.manifest)
        (self.root/'drain.request').touch(); self.assertFalse(self.check())
        (self.root/'drain.request').unlink(); self.assertTrue(self.check())
        self.manifest['source']='e'*40  # caller mutation cannot change pinned identity
        self.assertTrue(self.check())

    def test_bounded_and_malformed_inputs(self):
        for filename, bodies in [('lease.json', ['{}','[1]', '{', 'x'*1025,
                  '{"allow_write":true,"allow_write":false,"valid_until":150}']),
                ('run.json', ['x'*65537, '{"source":NaN}', '[]'])]:
            for body in bodies:
                (self.root/filename).write_text(body)
                self.assertFalse(self.check())
            self.write('lease.json', dict(allow_write=True, valid_until=150))
        (self.root/'run.json').unlink(); self.assertFalse(self.check())

    def test_fifo_and_symlink_refused(self):
        lease=self.root/'lease.json'; lease.unlink(); os.mkfifo(lease)
        self.assertFalse(self.check())  # must not block opening a FIFO
        lease.unlink(); lease.symlink_to(self.root/'run.json')
        self.assertFalse(self.check())

    def test_invalid_fixture_identity(self):
        for changes in ({'identity':'mac-continuous-normal'}, {'remote_root':'/other'},
                        {'source':'short'}, {'guards':{'lease_seconds':91}}):
            with self.assertRaises(ValueError):
                DiagnosticLease(self.root, dict(self.manifest, **changes))

    def test_real_child_lease_revocation(self):
        marker=self.root/'pid'; lease=self.root/'lease.json'
        code=('import os,time; from pathlib import Path; '
              'Path(%r).write_text(str(os.getpid())); '
              'Path(%r).write_text(\'{"allow_write":false,"valid_until":150}\'); '
              'time.sleep(30)' % (str(marker),str(lease)))
        with self.assertRaises(CoverageStop):
            run_suite([sys.executable,'-c',code], timeout=3, allow_continue=self.check)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(marker.read_text()),0)


if __name__ == '__main__': unittest.main()
