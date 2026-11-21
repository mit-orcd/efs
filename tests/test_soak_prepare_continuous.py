#!/usr/bin/env python3
"""No live hosts: verify staging refusal and denied admission boundaries."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts/soak'))
import prepare_continuous as prep


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.build = dict(source='a'*40, probe=None, fault_scope='none; normal binaries',
                          hashes={n:hashlib.sha256(n.encode()).hexdigest() for n in ('efsd','efs-fuse','efs-mgmt')})
        self.save(); self.calls=[]; self.remote_files={}; self.bad=None

    def save(self):
        (self.root/'build.json').write_text(json.dumps(self.build))

    def remote(self, host, cmd, data=None):
        self.calls.append((host,cmd,data))
        if self.bad and self.bad in cmd: raise RuntimeError('injected transport failure')
        if ' cat ' in cmd: return cmd.rsplit('/',1)[1].encode()
        if ' tee ' in cmd:
            path=cmd.split(' tee ')[1].split()[0]; self.remote_files[host,path]=data
        if cmd.startswith('sha256sum '):
            return hashlib.sha256(self.remote_files[host,cmd.split()[1]]).hexdigest().encode()
        return b''

    def run_prepare(self):
        return prep.prepare(self.root,'mac-continuous-qualification-test','/data1/efs/evidence/build/src',
                            self.remote, lambda source,name:(source+name).encode())

    def test_explicit_diagnostic_staging_keeps_product_hashes_and_guards(self):
        normal = prep.manifest(self.build, 'mac-continuous-normal', '/data1/efs/evidence/build/src')
        m = prep.prepare(self.root, 'mac-continuous-diagnostic-close-test', '/data1/efs/evidence/build/src',
                         self.remote, lambda source,name:(source+name).encode(), diagnostic='many-close')
        self.assertEqual(m['diagnostic'], prep.diagnostic_metadata())
        for key in ('source', 'binaries', 'guards', 'quota', 'memory_max', 'mode', 'end'):
            self.assertEqual(m[key], normal[key])
        for host in prep.HOSTS:
            remote = json.loads(self.remote_files[host, m['remote_root']+'/prepared.json'])
            self.assertEqual(remote['diagnostic'], m['diagnostic'])
        receipt = json.loads((self.root/'prepare-attempt.json').read_text())
        self.assertEqual(receipt['diagnostic'], m['diagnostic'])
        self.assertFalse(any('systemd-run' in cmd or 'systemctl' in cmd for _,cmd,_ in self.calls))
        before = len(self.calls)
        with self.assertRaises(ValueError):
            prep.prepare(self.root, m['identity'], '/data1/efs/evidence/build/src',
                         self.remote, lambda *args: b'', diagnostic='many-close')
        self.assertEqual(len(self.calls), before)

    def test_phase_only_stages_hashed_collector_without_profile_environment(self):
        m = prep.prepare(self.root, 'mac-continuous-diagnostic-phase-test', '/data1/efs/evidence/build/src',
                         self.remote, lambda source,name:(source+name).encode(), diagnostic='deep-phase-only')
        self.assertEqual(m['diagnostic'], prep.diagnostic_metadata('deep-phase-only'))
        self.assertEqual(m['diagnostic']['environment'], {})
        self.assertEqual(m['diagnostic']['rounds'], 1)
        for host in prep.HOSTS:
            payload = self.remote_files[host, m['remote_root']+'/deep_phase_only.py']
            self.assertEqual(hashlib.sha256(payload).hexdigest(),m['harness_hashes']['deep_phase_only.py'])
            remote = json.loads(self.remote_files[host,m['remote_root']+'/prepared.json'])
            self.assertEqual(remote['diagnostic'],m['diagnostic'])
        self.assertFalse(any('systemd-run' in cmd for _,cmd,_ in self.calls))

    def test_diagnostic_mode_rejection_precedes_remote_access(self):
        for identity, mode in [('mac-continuous-normal', 'many-close'),
                               ('mac-continuous-diagnostic-close', None),
                               ('mac-continuous-diagnostic-close', 'unknown')]:
            with self.subTest(identity=identity, mode=mode), self.assertRaises(ValueError):
                prep.prepare(self.root, identity, '/data1/efs/evidence/build/src',
                             self.remote, lambda *args: b'', diagnostic=mode)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root/'prepare-attempt.json').exists())

    def test_staged_bytes_denied_leases_and_no_services(self):
        m=self.run_prepare(); prep.validate(m)
        self.assertFalse(m['services_started']); self.assertIsNone(m['end'])
        self.assertEqual(m['guards']['lease_seconds'],90)
        for host in prep.HOSTS:
            lease=json.loads(self.remote_files[host,m['remote_root']+'/lease.json'])
            self.assertEqual(lease,dict(valid_until=0,allow_write=False))
        self.assertFalse(any('systemd-run' in cmd or 'systemctl' in cmd for _,cmd,_ in self.calls))
        self.assertEqual(json.loads((self.root/'prepare-attempt.json').read_text())['state'],'PREPARED_NO_SERVICES')
        before=len(self.calls)
        with self.assertRaises(ValueError):self.run_prepare()
        self.assertEqual(len(self.calls),before)

    def test_hash_mismatch_before_remote_mutation(self):
        self.build['hashes']['efsd']='0'*64;self.save()
        with self.assertRaises(ValueError):self.run_prepare()
        self.assertFalse(any('mkdir' in cmd or 'tee' in cmd for _,cmd,_ in self.calls))
        self.assertFalse((self.root/'prepare-attempt.json').exists())

    def test_foreign_root_before_mutation(self):
        self.bad='test ! -e'
        with self.assertRaises(RuntimeError):self.run_prepare()
        self.assertFalse(any('mkdir' in cmd for _,cmd,_ in self.calls))

    def test_partial_staging_latches_and_does_not_delete(self):
        self.bad='tee'
        with self.assertRaises(RuntimeError):self.run_prepare()
        self.assertEqual(json.loads((self.root/'prepare-attempt.json').read_text())['state'],'PARTIAL_INSPECT_REQUIRED')
        self.assertFalse((self.root/'prepared.json').exists())
        with self.assertRaises(ValueError):self.run_prepare()
        self.assertFalse(any('rm ' in cmd for _,cmd,_ in self.calls))

    def test_fault_build_and_path_rejected(self):
        self.build['probe']='symlink-atomic';self.save()
        with self.assertRaises(ValueError):self.run_prepare()
        self.assertEqual(self.calls,[])
        self.build['probe']=None
        for identity in ('mac-validation-old','mac-continuous-a/other','mac-continuous-$(id)'):
            with self.assertRaises(ValueError):prep.manifest(self.build,identity,'/data1/efs/evidence/build')
        with self.assertRaises(ValueError):prep.manifest(self.build,'mac-continuous-ok','/data1/efs/evidence/../other')


if __name__=='__main__':unittest.main()
