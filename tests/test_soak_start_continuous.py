#!/usr/bin/env python3
import copy
import inspect
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/soak'))
import prepare_continuous as prep
import start_continuous as launch


class StartupTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.m=prep.manifest(dict(source='a'*40,hashes={n:'b'*64 for n in ('efsd','efs-fuse','efs-mgmt')},
                                 fault_scope='none; normal binaries'),'mac-continuous-test','/data1/efs/evidence/build')
        (self.root/'prepared.json').write_text(json.dumps(self.m))
        self.events=[];self.fail=None;self.admit=True;self.ready=True
        owner=self
        class Fake:
            def __init__(self,p,m):self.m=m
            def event(self,x):
                owner.events.append(x)
                if x==owner.fail:raise RuntimeError('injected')
            def preflight(self):self.event('preflight')
            def publish(self):self.event('publish')
            def start(self,h,n):
                receipt=json.loads((owner.root/'startup.json').read_text())
                assert [h,n] in receipt['attempted']
                self.event((h,n))
            def ready(self,phase):self.event(phase);return owner.ready
            def start_monitor(self):self.event('monitor')
            def admitted(self):self.event('admitted');return owner.admit
            def healthy(self):self.event('healthy');return True
            def deny(self):self.event('deny');return {'leases_revoked':True}
        self.backend=Fake

    def run_start(self):return launch.start(self.root,self.backend,clock=lambda:1000,sleep=lambda _:None)

    def diagnostic_manifest(self):
        return prep.manifest(dict(source=self.m['source'], hashes=self.m['binaries'],
                                 fault_scope='none; normal binaries'),
                             'mac-continuous-diagnostic-test', '/data1/efs/evidence/build', 'many-close')

    def test_diagnostic_environment_scoped_to_one_client_only(self):
        diagnostic = self.diagnostic_manifest()
        diagnostic['start'] = self.m['start'] = 1120
        profiled = []
        for host, names in launch.NAMES.items():
            for name in names:
                normal = launch.command(self.m, host, name)
                cmd = launch.command(diagnostic, host, name)
                flag = '--setenv=EFS_RPC_PROF=1'
                if flag in cmd: profiled.append((host, name))
                normalized = [part.replace('mac-continuous-diagnostic-test', 'mac-continuous-test')
                              .replace('efs-continuous-diagnostic-test', 'efs-continuous-test')
                              for part in cmd if part != flag]
                self.assertEqual(normalized, normal)
                self.assertNotIn(flag, normal)
        self.assertEqual(profiled, [('efs1', 'client-b')])

    def test_invalid_diagnostic_manifest_refused_before_backend(self):
        valid = self.diagnostic_manifest()
        variants = [None, {}, dict(valid['diagnostic'], host='efs2'),
                    dict(valid['diagnostic'], service='client-a'),
                    dict(valid['diagnostic'], enabled=1),
                    dict(valid['diagnostic'], environment={'EFS_RPC_PROF':'1','EFS_WRITE_PROF':'1'}),
                    dict(valid['diagnostic'], acceptance='normal')]
        for value in variants:
            m = dict(valid, diagnostic=value)
            (self.root/'prepared.json').write_text(json.dumps(m))
            with self.subTest(value=value), self.assertRaises(ValueError): self.run_start()
        del valid['diagnostic']
        (self.root/'prepared.json').write_text(json.dumps(valid))
        with self.assertRaises(ValueError): self.run_start()
        self.assertEqual(self.events, [])
        self.assertFalse((self.root/'run.json').exists())

    def test_remote_preparation_cannot_change_scope_hashes_or_guards(self):
        m = self.diagnostic_manifest()
        remote = copy.deepcopy(m)
        m['prepared_at'] = 1234
        # Execute the same standalone helper embedded in remote preflight.
        scope = {}
        exec(inspect.getsource(launch.check_preparation), scope)
        check = scope['check_preparation']
        check(remote, m)
        for key, value in [('diagnostic', None), ('source', 'b'*40), ('harness_source','c'*40),
                           ('binaries', {}), ('guards', {}), ('memory_max', {}),
                           ('harness_hashes', {'wrong':'0'*64})]:
            changed = dict(remote, **{key:value})
            with self.subTest(key=key), self.assertRaises(ValueError): check(changed, m)
        self.assertIn('check_preparation(json.loads', inspect.getsource(launch.Backend.preflight))

    def test_separate_harness_identity_survives_start_without_product_relabel(self):
        m=self.diagnostic_manifest();m['harness_source']='c'*40
        m['harness_hashes']={'deep_phase_only.py':'d'*64}
        (self.root/'prepared.json').write_text(json.dumps(m))
        receipt=self.run_start()
        run=json.loads((self.root/'run.json').read_text())
        for obj in (receipt,run,json.loads((self.root/'startup.json').read_text())):
            self.assertEqual(obj['source'],m['source'])
            self.assertEqual(obj['harness_source'],m['harness_source'])
            self.assertEqual(obj['harness_hashes'],m['harness_hashes'])
        self.assertEqual(run['binaries'],m['binaries'])
        self.assertEqual(json.loads((self.root/'prepared.json').read_text()),m)

    def test_harness_source_validation_before_backend(self):
        for value in (None,'HEAD','b'*40):
            m=dict(self.m,harness_source=value)
            (self.root/'prepared.json').write_text(json.dumps(m))
            with self.subTest(value=value),self.assertRaises(ValueError):self.run_start()
        self.assertEqual(self.events,[])
        self.assertFalse((self.root/'run.json').exists())

    def test_diagnostic_start_preserves_label_and_fresh_only_lifecycle(self):
        m = self.diagnostic_manifest()
        (self.root/'prepared.json').write_text(json.dumps(m))
        result = self.run_start()
        self.assertEqual(result['diagnostic'], m['diagnostic'])
        run = json.loads((self.root/'run.json').read_text())
        self.assertEqual(run['diagnostic'], m['diagnostic'])
        self.assertEqual(run['binaries'], m['binaries'])
        before = len(self.events)
        with self.assertRaises(ValueError): self.run_start()
        self.assertEqual(len(self.events), before)

    def test_readiness_precedes_admission_and_work(self):
        result=self.run_start();self.assertEqual(result['state'],'RUNNING')
        self.assertLess(self.events.index('cluster'),self.events.index(('efs1','client-a')))
        self.assertLess(self.events.index('mounts'),self.events.index('monitor'))
        self.assertLess(self.events.index('admitted'),self.events.index(('efs1','workload')))
        m=json.loads((self.root/'run.json').read_text());self.assertEqual(m['start'],1120)
        self.assertIsNone(m['end']);self.assertNotIn('deny',self.events)
        count=len(self.events)
        with self.assertRaises(ValueError):self.run_start()
        self.assertEqual(len(self.events),count)

    def test_ambiguous_launch_is_recorded_and_revoked(self):
        self.fail=('efs2','client-a')
        with self.assertRaises(RuntimeError):self.run_start()
        result=json.loads((self.root/'startup.json').read_text())
        self.assertEqual(result['state'],'FAILED_DRAIN_REQUIRED')
        self.assertIn(['efs2','client-a'],result['attempted'])
        self.assertEqual(self.events[-1],'deny')
        self.assertNotIn('monitor',self.events)
        self.assertNotIn(('efs1','workload'),self.events)

    def test_preflight_failure_does_not_claim_launch(self):
        self.fail='preflight'
        with self.assertRaises(RuntimeError):self.run_start()
        self.assertFalse((self.root/'run.json').exists())
        self.assertEqual(self.events,['preflight'])

    def test_guard_denied_no_workloads_and_stop_latch(self):
        self.admit=False
        with self.assertRaises(RuntimeError):self.run_start()
        self.assertNotIn(('efs1','workload'),self.events)
        self.assertEqual(self.events[-1],'deny')
        with self.assertRaises(ValueError):self.run_start()

    def test_readiness_timeout_does_not_start_monitor(self):
        self.ready=False
        with self.assertRaises(RuntimeError):self.run_start()
        self.assertNotIn('monitor',self.events)
        self.assertEqual(self.events[-1],'deny')

    def test_dead_service_after_launch_revokes_admission(self):
        self.fail='healthy'
        with self.assertRaises(RuntimeError):self.run_start()
        self.assertIn(('efs1','coverage'),self.events)
        self.assertEqual(self.events[-1],'deny')
        self.assertEqual(json.loads((self.root/'startup.json').read_text())['state'],'FAILED_DRAIN_REQUIRED')

    def test_commands_keep_caps_and_owned_continuous_wrapper(self):
        self.m['start']=1120
        for h,names in launch.NAMES.items():
            for n in names:
                cmd=launch.command(self.m,h,n)
                self.assertIn('MemoryMax='+('512M' if n=='node' else '250M'),cmd)
                self.assertIn('Restart=no',cmd)
                self.assertFalse(any('RuntimeMax' in x or 'FAULT' in x for x in cmd))
                i=cmd.index(self.m['remote_root']+'/service.py')
                self.assertEqual(cmd[i+1:i+4],[self.m['remote_root'],n,'--continuous'])
                if n=='workload':self.assertEqual(cmd[-1],'continuous')


if __name__=='__main__':unittest.main()
