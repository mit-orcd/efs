"""Bounded opt-in phase collection preserves full-suite execution and ownership."""
import ast
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/soak'))
from continuous_coverage import CoverageStop, INTERVAL, run_suite, save, step
from deep_phase_only import Collector, Summary, metadata, PHASES
from prepare_continuous import manifest, validate_diagnostic, HARNESSES
from start_continuous import command


def event(phase, stamp=10, pid=42, worker=42):
    return ('test=dir_deep_nesting event=%s pid=%d worker=%d mono_ns=%d client=test\n'
            % (phase, pid, worker, stamp)).encode()


class PhaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.build = dict(source='a'*40, hashes={n:'b'*64 for n in ('efsd','efs-fuse','efs-mgmt')},
                          fault_scope='none; normal binaries')
        self.m = manifest(self.build, 'mac-continuous-diagnostic-phase',
                          '/data1/efs/evidence/build', diagnostic='deep-phase-only')
        self.m['start'] = 100
        save(self.root/'lease.json', dict(allow_write=True, valid_until=10**12))
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start(); self.addCleanup(self.env.stop)

    def test_manifest_and_normal_services_no_profile(self):
        validate_diagnostic(self.m)
        self.assertIn('deep_phase_only.py', HARNESSES)
        for host, units in self.m['units'].items():
            for name in units:
                argv = command(self.m, host, name)
                self.assertFalse(any('_PROF=' in x or 'PYTHONPATH' in x or 'PHASE_SOCKET' in x for x in argv))
        for identity, mode in [('mac-continuous-normal','deep-phase-only'),
                               ('mac-continuous-diagnostic-phase',None)]:
            with self.assertRaises(ValueError):
                manifest(self.build, identity, '/data1/efs/evidence/build', diagnostic=mode)
        self.m['diagnostic']['rounds'] = 2
        with self.assertRaises(ValueError): step(self.root, self.m, 100)

    def test_parser_bounds_join_and_order(self):
        s = Summary(); s.add(event('spawned', pid=9))
        # Arrival order is not execution order.
        s.add(event('create', 50));s.add(event('setup-complete', 40))
        r = s.result();self.assertEqual(r['worker'],42)
        self.assertEqual(r['intervals'],[dict(start='setup-complete',end='create',duration_ns=10)])
        s.add(event('setup', 60));self.assertFalse(s.result()['phase_order_valid'])
        self.assertEqual(s.result()['intervals'],[])
        s.add(event('create', 70));self.assertEqual(s.result()['intervals'],[])
        for data in [b'x'*513, event('bad'), event('create',pid=3), b'bad',
                     event('create',-1),event('spawned')+b'pid=1']:
            s.add(data)
        self.assertEqual(s.invalid,6)
        for _ in range(100):s.add(event('create'))
        self.assertEqual(len(s.records),32);self.assertGreater(s.overflow,0)
        s=Summary();s.add(event('create'));s.add(event('leaf-write',20))
        self.assertIsNone(s.result()['worker']);self.assertEqual(s.result()['intervals'],[])
        s.add(event('spawned',pid=9,worker=99));self.assertIsNone(s.result()['worker'])

    def test_full_suite_other_case_phases_are_ignored_not_malformed(self):
        s=Summary()
        for case,phase in [('dir_many_files','create-write-close'),('dir_many_files','created-025'),
                           ('names_crazy_dirs','create-read-list')]:
            s.add(event(phase).replace(b'test=dir_deep_nesting',('test='+case).encode()))
        self.assertEqual(s.result()['invalid_datagrams'],0)
        self.assertEqual(s.result()['ignored_other_case_datagrams'],3)
        self.assertEqual(s.result()['records'],[])
        # Foreign identities do not excuse bad framing or take record slots.
        s.add(b'test=dir_many_files event=create pid=no worker=42 mono_ns=1')
        s.add(event('unknown-deep-phase'))
        self.assertEqual(s.result()['invalid_datagrams'],2)
        s.add(event('spawned',pid=9));s.add(event('worker-entry',20))
        self.assertEqual(s.result()['startup']['duration_ns'],10)

    def test_startup_marker_gap_uses_timestamps_not_arrival_order(self):
        for sequence in ([event('spawned',10,pid=9),event('worker-entry',30)],
                         [event('worker-entry',30),event('spawned',10,pid=9)]):
            s=Summary()
            for row in sequence:s.add(row)
            r=s.result()
            self.assertEqual(r['startup']['status'],'measured')
            self.assertEqual(r['startup']['duration_ns'],20)
            self.assertIsNone(r['startup']['reason'])
            self.assertIn('not total process startup',r['startup']['scope'])
        s=Summary();s.add(event('spawned',30,pid=9));s.add(event('worker-entry',30))
        self.assertEqual(s.result()['startup']['duration_ns'],0)

    def test_startup_unknown_does_not_invent_negative_delay(self):
        cases=[([event('worker-entry',20)],'missing_spawn'),
               ([event('spawned',10,pid=9)],'missing_worker_entry'),
               ([event('spawned',10,pid=9)]*2+[event('worker-entry',20)],'ambiguous_spawn'),
               ([event('spawned',10,pid=9)]+[event('worker-entry',20)]*2,'duplicate_worker_entry'),
               ([event('spawned',10,pid=9,worker=99),event('worker-entry',20)],'worker_identity_mismatch'),
               ([event('worker-entry',20),event('spawned',30,pid=9)],'spawn_marker_after_worker_entry'),
               ([event('spawned',30,pid=9),event('worker-entry',20)],'spawn_marker_after_worker_entry')]
        for sequence,reason in cases:
            with self.subTest(reason=reason):
                s=Summary()
                for row in sequence:s.add(row)
                r=s.result();self.assertEqual(r['startup']['status'],'unknown')
                self.assertIsNone(r['startup']['duration_ns'])
                self.assertEqual(r['startup']['reason'],reason)
        # Late parent marker is permitted sender scheduling, not a corrupt
        # ordering of the child's own phases or evidence of a stuck syscall.
        s=Summary();s.add(event('worker-entry',20));s.add(event('setup',25));s.add(event('spawned',30,pid=9))
        r=s.result();self.assertTrue(r['phase_order_valid'])
        self.assertEqual(r['phase_order_scope'],'worker-events-only')
        self.assertEqual(r['intervals'],[dict(start='worker-entry',end='setup',duration_ns=5)])
        self.assertEqual(r['startup']['reason'],'spawn_marker_after_worker_entry')
        s=Summary();s.add(event('spawned',10,pid=9));s.add(event('worker-entry',30));s.add(event('setup',20))
        self.assertEqual(s.result()['startup']['reason'],'invalid_worker_phase_order')

    def test_full_suite_exact_verdicts_one_round_and_cleanup(self):
        addresses=[]
        def runner(cmd,timeout,env):
            self.assertEqual(timeout,1200)
            self.assertEqual(cmd[-6:-2],['--suite','all','--jobs','1'])
            self.assertNotIn('--filter',cmd)
            self.assertEqual(set(env),{'EFS_POSIX_PHASE_SOCKET','EFS_POSIX_PHASE_CLIENT'})
            addresses.append(env['EFS_POSIX_PHASE_SOCKET'])
            with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sender:
                sender.sendto(event('spawned',pid=9),addresses[-1])
                for i,p in enumerate(PHASES):sender.sendto(event(p,20+i),addresses[-1])
            Path(cmd[-1]).write_text('# select\tdir_deep_nesting\n# select\tdir_deep_nesting_beyond_64\n'
                'dir_deep_nesting\tFAIL\ttimeout after 15s\ndir_deep_nesting_beyond_64\tPASS\t\n# complete\n')
            return 1
        state=step(self.root,self.m,100,runner)
        self.assertEqual(state['state'],'COMPLETE_WITH_ISSUES')
        d=state['last_receipt']['deep_phase']
        self.assertEqual(d['suite_exit'],1);self.assertEqual(d['worker'],42)
        self.assertEqual(d['case_verdicts']['dir_deep_nesting'],('FAIL','timeout after 15s'))
        self.assertEqual(len(d['intervals']),8)
        self.assertFalse(Path(addresses[0]).parent.exists())
        self.assertFalse(list(self.root.glob('*.tsv*')))
        state=step(self.root,self.m,100+INTERVAL,lambda *a,**kw:self.fail('second suite'))
        self.assertEqual(state['state'],'DRAINED')

    def test_phase_sender_missing_full_socket_and_disabled(self):
        suite = Path(__file__).resolve().parents[1]/'tests/posix/posix_suite.py'
        tree = ast.parse(suite.read_text())
        node = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_deep_phase')
        ns = dict(os=os,socket=socket,time=time)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(suite),'exec'),ns)
        sender = ns['_deep_phase']
        with patch('socket.socket') as factory:
            sender('create');factory.assert_not_called()
        with patch.dict(os.environ,{'EFS_POSIX_PHASE_SOCKET':str(self.root/'missing.sock')}):
            sender('create')  # real missing endpoint is harmless
            for error in (BlockingIOError(), OSError('full')):
                with patch('socket.socket') as factory:
                    sock=factory.return_value.__enter__.return_value
                    sock.sendto.side_effect=error
                    sender('create')
                    sock.setblocking.assert_called_once_with(False)

    def test_normal_runner_environment_unchanged(self):
        self.m.pop('diagnostic')
        self.m['identity']='mac-continuous-normal'
        def runner(cmd):
            self.assertNotIn('EFS_POSIX_PHASE_SOCKET',os.environ)
            Path(cmd[-1]).write_text('# select\tok\nok\tPASS\t\n# complete\n');return 0
        state=step(self.root,self.m,100,runner)
        self.assertNotIn('deep_phase',state['last_receipt'])

    def test_timeout_partial_and_failure_cleanup(self):
        for kind in ('timeout','partial','exception'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as directory:
                r=Path(directory);save(r/'lease.json',dict(allow_write=True,valid_until=10**12))
                addresses=[]
                def runner(cmd,timeout,env):
                    addresses.append(env['EFS_POSIX_PHASE_SOCKET'])
                    if kind=='exception':raise RuntimeError('cancel')
                    if kind=='partial':Path(cmd[-1]).write_text('# select\tok\nok\tPASS\t\n');return 0
                    return None
                state=step(r,self.m,100,runner)
                self.assertTrue(state['state'].startswith('HALTED'))
                self.assertNotIn('case_verdicts',state['last_receipt']['deep_phase'])
                self.assertFalse(Path(addresses[0]).parent.exists())

    def test_real_timeout_and_receive_cap(self):
        with Collector() as c:
            self.assertIsNone(run_suite([sys.executable,'-c','import time; time.sleep(30)'],.05,env=c.env))
        self.assertFalse(Path(c.address).exists())
        with Collector() as c:
            # All receives remain bounded even if the local socket is flooded.
            c.received=4095
            with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sender:
                sender.sendto(event('create'),c.address)
            c.thread.join(timeout=1)
            self.assertFalse(c.thread.is_alive())
        self.assertTrue(c.result()['receive_limit_reached'])
        for key in ('PYTHONPATH','EFS_READ_PROF','EFS_POSIX_PHASE_SOCKET'):
            with patch.dict(os.environ,{key:'1'}),self.assertRaises(ValueError):
                with Collector():pass

    def test_cancellation_during_spawn_retains_child_ownership(self):
        original=subprocess.Popen
        children=[]
        def spawn(*args,**kwargs):
            p=original(*args,**kwargs);children.append(p)
            # Deterministic signal between Popen creating the child and returning it.
            os.kill(os.getpid(),signal.SIGTERM)
            return p
        with patch('continuous_coverage.subprocess.Popen',spawn),self.assertRaises(CoverageStop):
            run_suite([sys.executable,'-c','import time;time.sleep(30)'])
        self.assertIsNotNone(children[0].poll())

    def test_service_cancel_reaps_owned_suite_and_socket(self):
        marker=self.root/'owned.json'
        child='import time;time.sleep(30)'
        code=('import sys,json,subprocess;from pathlib import Path;sys.path.insert(0,%r);'
              'from deep_phase_only import Collector;from continuous_coverage import run_suite\n'
              'with Collector() as c:\n'
              ' import continuous_coverage as cc\n'
              ' original=cc.subprocess.Popen\n'
              ' def spawn(*a,**kw):\n'
              '  p=original(*a,**kw);marker=Path(%r);tmp=marker.with_suffix(".tmp");tmp.write_text(json.dumps(dict(pid=p.pid,address=c.address)));tmp.replace(marker);return p\n'
              ' cc.subprocess.Popen=spawn\n'
              ' run_suite(%r,env=c.env)\n')%(sys.path[0],str(marker),[sys.executable,'-c',child])
        parent=subprocess.Popen([sys.executable,'-c',code],stderr=subprocess.DEVNULL)
        unrelated=subprocess.Popen([sys.executable,'-c',child])
        try:
            end=time.monotonic()+3
            while not marker.exists() and time.monotonic()<end:time.sleep(.01)
            self.assertTrue(marker.exists())
            owned=json.loads(marker.read_text());parent.send_signal(signal.SIGTERM);parent.wait(timeout=5)
            with self.assertRaises(ProcessLookupError):os.kill(owned['pid'],0)
            self.assertFalse(Path(owned['address']).parent.exists())
            self.assertIsNone(unrelated.poll())
        finally:
            for p in (parent,unrelated):
                if p.poll() is None:p.terminate();p.wait(timeout=5)


if __name__=='__main__':unittest.main()
