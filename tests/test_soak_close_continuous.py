#!/usr/bin/env python3
import copy
import io
from types import SimpleNamespace
from unittest.mock import patch
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts/soak'))
import close_continuous as close


class ShutdownTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name).resolve()
        self.m = dict(identity='mac-continuous-test',source='a'*40,
                      remote_root='/data1/efs/evidence/mac-continuous-test',mode='continuous',end=None)
        self.m['units'] = {h: {n:'efs-continuous-test-'+n+'.service' for n in close.NAMES[h]} for h in close.HOSTS}
        (self.path/'run.json').write_text(json.dumps(self.m))
        self.calls = []
        self.snap = {h:dict(units={n:('active' if n=='node' else 'inactive') for n in close.NAMES[h]},
                            workload={'status':'STOPPED_WITH_ISSUES'},coverage={'state':'HALTED_TIMEOUT'}) for h in close.HOSTS}
        self.fail = None

    def backend(self,h,action,name=None):
        self.calls.append((h,action,name))
        if (h,action,name)==self.fail:raise RuntimeError('injected refusal')
        if action=='inspect':return copy.deepcopy(self.snap[h])
        if action=='final':return dict(closed=True,source=self.m['source'],remote_root=self.m['remote_root'],coverage=self.snap[h]['coverage'])
        return {}

    def run_step(self):
        return close.step(self.path,self.backend,lambda p:{'state':'READY'})

    def test_order_and_repeat(self):
        for _ in range(2):
            self.calls=[]
            result=self.run_step()
            self.assertEqual(result['state'],'CLOSED')
            self.assertTrue(result['fixture_closed'])
            self.assertEqual(result['hosts']['efs1']['coverage']['state'],'HALTED_TIMEOUT')
            actions=[x[1] for x in self.calls]
            self.assertLess(max(i for i,a in enumerate(actions) if a=='unmount'),actions.index('stop'))
            self.assertLess(max(i for i,a in enumerate(actions) if a=='stop'),actions.index('final'))
            self.assertNotIn('prune',actions)

    def test_gate_blocks_all_remote(self):
        result=close.step(self.path,self.backend,lambda p:{'state':'WAIT_EXPIRY'})
        self.assertEqual(result['state'],'WAIT_ADMISSION');self.assertEqual(self.calls,[])

    def failed_start(self,attempted):
        (self.path/'startup.json').write_text(json.dumps(dict(source=self.m['source'],
            remote_root=self.m['remote_root'],state='FAILED_DRAIN_REQUIRED',attempted=attempted)))
        for h in close.HOSTS[:2]:
            self.snap[h]['workload']=None;self.snap[h]['units']['workload']='absent'
        self.snap['efs1']['coverage']=None;self.snap['efs1']['units']['coverage']='absent'

    def test_failed_before_services_reconciles_and_preserves_notrun(self):
        self.failed_start([])
        for h in close.HOSTS:
            self.snap[h]['units']={n:'absent' for n in close.NAMES[h]}
        result=self.run_step()
        self.assertEqual(result['state'],'CLOSED')
        self.assertEqual(len(result['not_started']),3)
        self.assertEqual([a for h,a,n in self.calls][:3],['recover-unstarted-manifest']*3)
        self.assertIsNone(result['hosts']['efs1']['coverage'])

    def test_failed_after_clients_allows_only_never_attempted_workers(self):
        self.failed_start([['efs1','node'],['efs2','node'],['efs3','node'],['efs1','client-a']])
        self.assertEqual(self.run_step()['state'],'CLOSED')
        self.assertNotIn('recover-unstarted-manifest',[a for h,a,n in self.calls])

    def test_ambiguous_worker_launch_is_not_assumed_absent(self):
        self.failed_start([['efs1','workload']])
        self.assertEqual(self.run_step()['state'],'WAIT_WORKLOAD_DRAIN')
        self.assertNotIn('stop',[a for h,a,n in self.calls])

    def test_foreign_failed_start_receipt_refused(self):
        self.failed_start([])
        p=self.path/'startup.json';d=json.loads(p.read_text());d['source']='b'*40;p.write_text(json.dumps(d))
        with self.assertRaises(ValueError):self.run_step()
        self.assertEqual(self.calls,[])

    def test_drain_and_exit_separate(self):
        self.snap['efs2']['workload']['status']='DRAINING'
        self.assertEqual(self.run_step()['state'],'WAIT_WORKLOAD_DRAIN')
        self.snap['efs2']['workload']['status']='STOPPED'
        self.snap['efs2']['units']['workload']='active'
        self.assertEqual(self.run_step()['state'],'WAIT_WORKLOAD_EXIT')
        self.assertTrue(all(a=='inspect' for h,a,n in self.calls))

    def test_coverage_exit_and_receipt(self):
        self.snap['efs1']['units']['coverage']='active'
        self.assertEqual(self.run_step()['state'],'WAIT_COVERAGE_EXIT')
        self.snap['efs1']['units']['coverage']='inactive'
        self.snap['efs1']['coverage']=None
        self.assertEqual(self.run_step()['state'],'WAIT_COVERAGE_RECEIPT')
        self.assertTrue(all(a=='inspect' for h,a,n in self.calls))

    def test_busy_unmount_preserves_nodes(self):
        self.fail=('efs1','unmount','a')
        with self.assertRaises(RuntimeError):self.run_step()
        self.assertNotIn('stop',[a for h,a,n in self.calls])
        receipt=json.loads((self.path/'shutdown.json').read_text())
        self.assertEqual(receipt['state'],'ERROR');self.assertFalse(receipt['fixture_closed'])

    def test_client_exit_before_node_stop(self):
        self.snap['efs1']['units']['client-a']='active'
        self.assertEqual(self.run_step()['state'],'WAIT_CLIENT_EXIT')
        self.assertNotIn('stop',[a for h,a,n in self.calls])

    def test_foreign_units_rejected(self):
        self.m['units']['efs1']['node']='unrelated.service'
        (self.path/'run.json').write_text(json.dumps(self.m))
        with self.assertRaises(ValueError):self.run_step()
        self.assertEqual(self.calls,[])

    def test_final_failure_not_closed(self):
        self.fail=('efs3','final',None)
        with self.assertRaises(RuntimeError):self.run_step()
        self.assertFalse(json.loads((self.path/'shutdown.json').read_text())['fixture_closed'])

    def test_remote_unit_identity_and_normal_unmount(self):
        remote_manifest = dict(self.m, remote_root=str(self.path))
        (self.path/'run.json').write_text(json.dumps(remote_manifest))
        command = str(self.path)+'/service.py '+str(self.path)+' node --continuous /bin/true'
        good = 'LoadState=loaded\nActiveState=active\nUser=efs\nGroup=efs\nExecStart='+command+'\nControlGroup=/system.slice/efs-continuous-test-node.service\n'
        for text in (good, good.replace('User=efs','User=root'), good.replace(command,'/bin/unrelated'), good.replace('/system.slice/','/foreign/')):
            payload=json.dumps([remote_manifest,'efs1','stop','node'])+'\n'
            with patch('sys.stdin',io.StringIO(payload)), patch('subprocess.run',return_value=SimpleNamespace(stdout=text,returncode=0)) as run:
                if text==good:
                    with patch('sys.stdout',io.StringIO()):exec(close.REMOTE,{})
                    self.assertEqual(run.call_args_list[-1].args[0],['systemctl','stop','efs-continuous-test-node.service'])
                else:
                    with self.assertRaises(AssertionError):exec(close.REMOTE,{})
                    self.assertEqual(run.call_count,1)
        payload=json.dumps([remote_manifest,'efs1','unmount','a'])+'\n'
        with patch('sys.stdin',io.StringIO(payload)), patch('subprocess.run',return_value=SimpleNamespace(returncode=0)) as run, patch('sys.stdout',io.StringIO()):
            exec(close.REMOTE,{})
        self.assertEqual(run.call_args_list[-1].args[0],['sudo','-n','-u','efs','fusermount3','-u',str(self.path/'mount-a')])

    def test_prune_requires_all_host_saved_closure(self):
        (self.path/'shutdown.json').write_text(json.dumps(dict(state='ERROR',fixture_closed=False)))
        with self.assertRaises(ValueError):close.prune_closed(self.path,self.backend)
        self.assertEqual(self.calls,[])

    def test_prune_partial_failure_and_retry(self):
        self.run_step()
        def backend(host,action,receipt):
            self.assertEqual(action,'prune')
            self.assertTrue(receipt['closed'])
            if host==self.fail:raise RuntimeError('unreachable')
            return dict(pruned=True,source=self.m['source'],remote_root=self.m['remote_root'])
        self.fail='efs2'
        with self.assertRaises(RuntimeError):close.prune_closed(self.path,backend)
        progress=json.loads((self.path/'prune.json').read_text())
        self.assertEqual(progress['state'],'ERROR')
        self.assertEqual(set(progress['hosts']),{'efs1'})
        self.fail=None
        self.assertEqual(close.prune_closed(self.path,backend)['state'],'PRUNED')

    def test_remote_script_compiles(self):
        compile(close.REMOTE,'remote','exec')

    def test_remote_recovery_requires_absent_units_and_matching_preparation(self):
        m=dict(self.m,remote_root=str(self.path),binaries={})
        (self.path/'run.json').unlink()
        (self.path/'prepared.json').write_text(json.dumps(m))
        payload=json.dumps([m,'efs1','recover-unstarted-manifest',None])+'\n'
        original_read=Path.read_text;original_glob=Path.glob
        def read(path,*args,**kwargs):
            return '' if str(path)=='/proc/mounts' else original_read(path,*args,**kwargs)
        def glob(path,*args,**kwargs):
            return [] if str(path)=='/proc' else original_glob(path,*args,**kwargs)
        def execute(state):
            with patch.object(Path,'read_text',read),patch.object(Path,'glob',glob),\
                 patch('sys.stdin',io.StringIO(payload)),patch('sys.stdout',io.StringIO()),\
                 patch('subprocess.run',return_value=SimpleNamespace(stdout=state)):
                exec(close.REMOTE,{})
        with self.assertRaises(AssertionError):execute('loaded')
        self.assertFalse((self.path/'run.json').exists())
        execute('not-found')
        self.assertEqual(json.loads((self.path/'run.json').read_text()),m)
        execute('not-found')
        wrong=dict(m,source='b'*40);(self.path/'run.json').write_text(json.dumps(wrong))
        with self.assertRaises(AssertionError):execute('not-found')
        self.assertEqual(json.loads((self.path/'run.json').read_text()),wrong)


if __name__=='__main__':unittest.main()
