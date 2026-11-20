"""No lease renewal after stop, including a stop during an in-flight grant."""
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/soak'))
from monitor import Monitor, HOSTS, REMOTE


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.manifest = dict(mode='continuous', end=None, start=0, source='a'*40,
                             remote_root='/data1/efs/evidence/test-monitor')
        self.save_manifest()
        (self.root / 'store_usage.py').write_text('')
        self.calls = []
        self.hosts = {h: dict(free=6*1024**3, os_free=2*1024**3,
                            mem_available_kib=300*1024, store_bytes=1024**3) for h in HOSTS}

    def save_manifest(self):
        (self.root / 'run.json').write_text(json.dumps(self.manifest))

    def remote(self, host, command, data):
        self.calls.append((host, json.loads(data)))
        return b''

    def make(self, remote=None, now=100):
        return Monitor(self.root, remote=remote or self.remote, clock=lambda: now)

    def tick(self, monitor, hosts=None, free=101*1024**3):
        return monitor.tick(hosts=self.hosts if hosts is None else hosts, free=free)

    def test_fixed_guards_and_lease_expiry(self):
        self.assertTrue(self.tick(self.make()))
        self.assertTrue(all(v == dict(allow_write=True, valid_until=190) for _, v in self.calls))
        for key, boundary in [('free', 5*1024**3), ('os_free', 1024**3),
                              ('mem_available_kib', 200*1024), ('store_bytes', 6*1024**3)]:
            hosts = copy.deepcopy(self.hosts)
            hosts['efs3'][key] = boundary
            self.calls.clear()
            self.tick(self.make(), hosts=hosts)
            self.assertTrue(all(not v['allow_write'] for _, v in self.calls), key)
        self.calls.clear()
        self.tick(self.make(), free=100*1024**3)
        self.assertTrue(all(not v['allow_write'] for _, v in self.calls))

    def test_inspection_error_denies_all(self):
        self.hosts['efs2'] = {'inspection_error': 'injected'}
        self.tick(self.make())
        self.assertTrue(all(not v['allow_write'] for _, v in self.calls))

    def test_remote_snapshot_preserves_coverage_denominators_and_failures(self):
        coverage=dict(state='COMPLETE_WITH_ISSUES',rounds=2,totals={'PASS':420,'FAIL':6},
                      failures={'mtime':{'count':2,'first_round':0,'last_round':1}})
        (self.root/'coverage-state.json').write_text(json.dumps(coverage))
        original=Path.read_text
        def read(path,*a,**kw):
            if str(path)=='/proc/meminfo':return 'MemAvailable: 500000 kB\n'
            return original(path,*a,**kw)
        output=io.StringIO()
        with patch.object(Path,'read_text',read),patch('sys.stdout',output):
            exec(REMOTE.replace('REMOTE_ROOT',repr(str(self.root))),{'store_bytes':lambda p:0})
        self.assertEqual(json.loads(output.getvalue())['coverage-state.json'],coverage)

    def test_stop_before_tick_never_grants(self):
        (self.root / 'monitor.stop').touch()
        m = self.make()
        self.assertFalse(self.tick(m))
        self.assertFalse(self.calls)
        receipt = m.shutdown('test')
        self.assertEqual(receipt['safe_after'], 100)
        self.assertTrue(all(receipt['leases_revoked'].values()))
        self.assertFalse(receipt['fixture_closed'])
        self.assertTrue(all(v == dict(allow_write=False, valid_until=0) for _, v in self.calls))
        self.calls.clear()
        self.assertFalse(self.tick(self.make()))
        self.assertFalse(self.calls)

    def test_stop_during_first_grant_revokes_it_and_denies_next(self):
        def remote(host, command, data):
            self.remote(host, command, data)
            if len(self.calls) == 1:
                (self.root / 'monitor.stop').touch()
        m = self.make(remote)
        self.assertFalse(self.tick(m))
        self.assertTrue(self.calls[0][1]['allow_write'])
        self.assertFalse(self.calls[1][1]['allow_write'])
        m.shutdown('stop raced with first grant')
        self.assertEqual([h for h, _ in self.calls[2:]], ['efs1', 'efs2'])
        self.assertTrue(all(not v['allow_write'] for _, v in self.calls[2:]))

    def test_failed_revocation_preserves_expiry_wait(self):
        def remote(host, command, data):
            if host == 'efs1':
                raise OSError('network unavailable')
            return self.remote(host, command, data)
        receipt = self.make(remote).shutdown('test')
        self.assertEqual(receipt['leases_revoked'], {'efs1': False, 'efs2': True})
        self.assertEqual(receipt['safe_after'], 190)
        self.assertFalse(receipt['fixture_closed'])

    def test_finite_end_denies_then_exits(self):
        self.manifest.update(mode='finite', end=100)
        self.save_manifest()
        self.assertTrue(self.tick(self.make(now=100)))
        self.assertTrue(all(not v['allow_write'] for _, v in self.calls))
        self.calls.clear()
        self.assertFalse(self.tick(self.make(now=190)))
        self.assertFalse(self.calls)

    def test_restart_and_clock_rollback_keep_unknown_grant_expiry(self):
        def unavailable(host, command, data):
            raise OSError('reply lost; lease may have been installed')
        self.tick(self.make(remote=unavailable, now=500))
        deadline = json.loads((self.root / 'lease-deadline.json').read_text())
        self.assertEqual(deadline['valid_until'], 590)
        receipt = self.make(remote=unavailable, now=100).shutdown('clock moved back')
        self.assertEqual(receipt['safe_after'], 590)
        self.assertFalse(any(receipt['leases_revoked'].values()))

    def test_main_lock_and_sigterm_with_fake_remote(self):
        calls = self.root / 'calls.jsonl'
        fake = self.root / 'ssh'
        fake.write_text('#!' + sys.executable + '\nimport sys,json\n'
            'from pathlib import Path\ns=sys.stdin.read()\n'
            'if s.startswith("{"):\n'
            ' with Path(%r).open("a") as f:f.write(s+"\\n")\n'
            'else:print(%r)\n' % (str(calls), json.dumps(self.hosts['efs1'])))
        fake.chmod(0o755)
        code = ('import sys;sys.path.insert(0,%r);import monitor;'
                'from types import SimpleNamespace;'
                'monitor.shutil.disk_usage=lambda p:SimpleNamespace(free=200*1024**3);'
                'monitor.main(%r)' % (sys.path[0], str(self.root)))
        env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ['PATH'])
        p = subprocess.Popen([sys.executable, '-c', code], env=env, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 5
            while not calls.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(calls.exists())
            duplicate = subprocess.run([sys.executable, '-c', code], env=env,
                                       stderr=subprocess.DEVNULL, timeout=3)
            self.assertNotEqual(duplicate.returncode, 0)
            p.terminate()
            self.assertEqual(p.wait(timeout=5), 0)
            receipt = json.loads((self.root / 'monitor-complete.json').read_text())
            self.assertTrue(all(receipt['leases_revoked'].values()))
            self.assertFalse(receipt['fixture_closed'])
            rows = [json.loads(line) for line in calls.read_text().splitlines()]
            self.assertTrue(all(not r['allow_write'] for r in rows[-2:]))
        finally:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
