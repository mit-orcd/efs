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

    def test_separate_diagnostic_harness_source_is_explicit_and_complete(self):
        reads=[]; harness='c'*40
        def read(source,name):
            reads.append((source,name));return (source+name).encode()
        m=prep.prepare(self.root,'mac-continuous-diagnostic-phase-source','/data1/efs/evidence/build/src',
                       self.remote,read,diagnostic='deep-phase-only',harness_source=harness)
        self.assertEqual({source for source,name in reads},{harness})
        self.assertIn((harness,'tests/posix/posix_suite.py'),reads)
        self.assertEqual({name for source,name in reads},
            {'scripts/soak/'+n for n in set(prep.HARNESSES+prep.LOCAL_FILES)}|{'tests/posix/posix_suite.py'})
        self.assertEqual(m['source'],self.build['source'])
        self.assertEqual(m['binaries'],self.build['hashes'])
        for host in prep.HOSTS:
            remote=json.loads(self.remote_files[host,m['remote_root']+'/prepared.json'])
            self.assertEqual(remote['harness_source'],harness)
            self.assertEqual(remote['harness_hashes'],m['harness_hashes'])
        for filename in ('prepared.json','prepare-attempt.json'):
            receipt=json.loads((self.root/filename).read_text())
            self.assertEqual(receipt['source'],self.build['source'])
            self.assertEqual(receipt['harness_source'],harness)
            self.assertEqual(receipt['harness_hashes'],m['harness_hashes'])
        self.assertEqual(json.loads((self.root/'build.json').read_text()),self.build)
        before=len(self.calls)
        with self.assertRaises(ValueError):
            prep.prepare(self.root,m['identity'],'/data1/efs/evidence/build/src',self.remote,read,
                         diagnostic='deep-phase-only',harness_source='d'*40)
        self.assertEqual(len(self.calls),before)

    def test_default_normal_harness_is_product_source_and_override_refused(self):
        reads=[]
        def read(source,name):reads.append(source);return (source+name).encode()
        m=prep.prepare(self.root,'mac-continuous-normal-source','/data1/efs/evidence/build/src',self.remote,read)
        self.assertEqual(set(reads),{self.build['source']})
        self.assertEqual(m['harness_source'],m['source']);self.assertNotIn('diagnostic',m)
        for override in (self.build['source'],'c'*40):
            with self.assertRaises(ValueError):
                prep.manifest(self.build,'mac-continuous-normal','/data1/efs/evidence/build',harness_source=override)

    def test_bad_harness_revision_before_remote_and_staged_hash_refusal(self):
        for source in ('HEAD','a'*39,'A'*40,123,[]):
            with self.subTest(source=source),self.assertRaises(ValueError):
                prep.prepare(self.root,'mac-continuous-diagnostic-source','/data1/efs/evidence/build/src',
                             self.remote,lambda *args:b'',diagnostic='deep-phase-only',harness_source=source)
        self.assertEqual(self.calls,[])
        def wrong_hash(host,cmd,data=None):
            result=self.remote(host,cmd,data)
            return b'0'*64 if cmd.startswith('sha256sum ') and cmd.endswith('/deep_phase_only.py') else result
        with self.assertRaisesRegex(ValueError,'staged hash mismatch'):
            prep.prepare(self.root,'mac-continuous-diagnostic-source','/data1/efs/evidence/build/src',
                         wrong_hash,lambda source,name:(source+name).encode(),
                         diagnostic='deep-phase-only',harness_source='c'*40)
        self.assertFalse((self.root/'prepared.json').exists())
        self.assertEqual(json.loads((self.root/'prepare-attempt.json').read_text())['state'],'PARTIAL_INSPECT_REQUIRED')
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
