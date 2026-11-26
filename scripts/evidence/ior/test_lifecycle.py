#!/usr/bin/env python3
"""Offline lifecycle controls. No EFS, MPI, mounts or remote work."""
import argparse
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import ior_scaling as h


class Lifecycle(unittest.TestCase):
    def proc(self, pid=123, waits=(0,)):
        p=Mock(pid=pid,returncode=0)
        p.wait.side_effect=waits
        return p

    def test_term_escalates_and_kill_wait_is_bounded(self):
        p=self.proc(waits=(subprocess.TimeoutExpired('fixture', .01),0))
        gone=False
        def kill(pid,sig):
            nonlocal gone
            if gone: raise ProcessLookupError()
            if sig==signal.SIGKILL: gone=True
        with patch.object(h.os,'killpg',side_effect=kill) as calls:
            self.assertEqual(h.terminate_owned(p,.01,.02),[])
        signals=[c.args[1] for c in calls.call_args_list if c.args[1]]
        self.assertEqual(signals,[signal.SIGTERM,signal.SIGKILL])
        self.assertEqual(len(p.wait.call_args_list),2)
        for call, budget in zip(p.wait.call_args_list,(.01,.02)):
            self.assertLessEqual(call.kwargs['timeout'],budget)

    def test_unreaped_and_permission_errors_are_not_pass(self):
        p=self.proc(waits=[subprocess.TimeoutExpired('fixture',1)]*2)
        with patch.object(h.os,'killpg',side_effect=PermissionError('denied')):
            errors=h.terminate_owned(p,.01,.02)
        self.assertTrue(any('uncertain' in e for e in errors))

    def test_exited_leader_surviving_group_is_not_success(self):
        p=self.proc(waits=[0,0])
        with patch.object(h.os,'killpg',return_value=None):
            errors=h.terminate_owned(p,.01,.02)
        self.assertTrue(any('still present after KILL' in e for e in errors))
        self.assertIsNot(p.__dict__.get('_efs_group_absent'),True)

    def test_surviving_groups_keep_jobs_and_refuse_phase_success(self):
        with tempfile.TemporaryDirectory() as d:
            cell=self.cell(d);procs=[self.proc(),self.proc(124)]
            for p in procs: p.wait.side_effect=None;p.wait.return_value=0
            terminate=h.terminate_owned
            with patch.object(h.subprocess,'Popen',side_effect=procs), \
                 patch.object(h.os,'killpg',return_value=None), \
                 patch.object(h,'terminate_owned',side_effect=lambda p:terminate(p,.001,.002)):
                with self.assertRaisesRegex(RuntimeError,'still present after KILL'):
                    h.run_ior(cell,'easy_write','write',[],self.args())
            self.assertEqual(cell.jobs,procs)
            self.assertEqual(len(cell.cleanup_errors),2)

    def test_verified_absence_prevents_resignalling(self):
        p=self.proc(waits=[0,0])
        with patch.object(h.os,'killpg',side_effect=ProcessLookupError()) as calls:
            self.assertEqual(h.terminate_owned(p,.01,.02),[])
            self.assertEqual(h.terminate_owned(p,.01,.02),[])
        # The ID may be reused later: no further probe or signal after absence.
        calls.assert_called_once_with(p.pid,0)

    def test_group_disappears_after_term_without_kill(self):
        p=self.proc(waits=[0])
        with patch.object(h.os,'killpg',side_effect=[None,None,ProcessLookupError()]) as calls:
            self.assertEqual(h.terminate_owned(p,.01,.02),[])
        self.assertNotIn(unittest.mock.call(p.pid,signal.SIGKILL),calls.call_args_list)

    def test_command_timeout_reaps_group_and_closes_pipes(self):
        p=self.proc(waits=[0,0]);p.communicate.side_effect=subprocess.TimeoutExpired('fixture',.1)
        with patch.object(h.subprocess,'Popen',return_value=p) as launch, patch.object(h,'terminate_owned',return_value=[]) as cleanup:
            with self.assertRaises(subprocess.TimeoutExpired): h.sh(['fixture'],timeout=.1)
        cleanup.assert_called_once_with(p)
        self.assertTrue(launch.call_args.kwargs['start_new_session'])
        p.communicate.assert_called_once_with(timeout=.1)
        p.stdout.close.assert_called_once();p.stderr.close.assert_called_once()

    def cell(self,d):
        root=Path(d)
        return argparse.Namespace(mnts=[root/'m0',root/'m1'],env={},work=root,d=root,jobs=[],cleanup_errors=[])

    def args(self):
        return argparse.Namespace(np=4,mounts=2,phase_deadline=1,mpiexec='mock-mpi',ior='mock-ior',easy_b='1m',hard_s=1)

    def test_phase_timeout_cleans_all_jobs_and_retains_logs(self):
        with tempfile.TemporaryDirectory() as d:
            cell=self.cell(d);p1=self.proc();p2=self.proc(124)
            p1.wait.side_effect=subprocess.TimeoutExpired('fixture',1)
            with patch.object(h.subprocess,'Popen',side_effect=[p1,p2]) as launch, patch.object(h,'terminate_owned',return_value=[]) as stop:
                with self.assertRaises(subprocess.TimeoutExpired):h.run_ior(cell,'easy_write','write',[],self.args())
            self.assertEqual(launch.call_count,2);self.assertEqual(stop.call_count,2)
            self.assertTrue(all(c.kwargs['start_new_session'] for c in launch.call_args_list))
            self.assertLessEqual(p1.wait.call_args.kwargs['timeout'],1)
            self.assertEqual(cell.jobs,[])
            self.assertEqual(len(list(Path(d).glob('ior-*.log'))),2)

    def test_partial_launch_and_interrupt_cleanup(self):
        for error in (OSError('launch failed'),KeyboardInterrupt()):
            with self.subTest(error=type(error)), tempfile.TemporaryDirectory() as d:
                cell=self.cell(d);p=self.proc()
                with patch.object(h.subprocess,'Popen',side_effect=[p,error]),patch.object(h,'terminate_owned',return_value=[]) as stop:
                    with self.assertRaises(type(error)):h.run_ior(cell,'easy_write','write',[],self.args())
                stop.assert_called_once_with(p)

    def test_cleanup_failure_prevents_successful_phase(self):
        with tempfile.TemporaryDirectory() as d:
            cell=self.cell(d)
            with patch.object(h.subprocess,'Popen',side_effect=[self.proc(),self.proc(124)]),patch.object(h,'terminate_owned',return_value=['unreaped']):
                with self.assertRaisesRegex(RuntimeError,'cleanup failed'):h.run_ior(cell,'easy_write','write',[],self.args())
            self.assertEqual(cell.cleanup_errors,['unreaped','unreaped'])

    def test_successful_phase_keeps_aggregate_and_log(self):
        with tempfile.TemporaryDirectory() as d:
            cell=self.cell(d)
            def launch(*args,**kw):
                kw['stdout'].write('Summary of all tests:\nwrite 100 100 100\n');kw['stdout'].flush()
                return self.proc(waits=[0])
            with patch.object(h.subprocess,'Popen',side_effect=launch),patch.object(h,'terminate_owned',return_value=[]):
                rate,detail=h.run_ior(cell,'easy_write','write',[],self.args())
            self.assertGreater(rate,0);self.assertEqual(detail['jobs_own_sum_MiBs'],200)

    def test_finalization_continues_after_unmount_error_and_persists_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            cell=self.cell(d);cell.n=1;cell.procs=[self.proc()];cell.procs[0].poll.return_value=None
            cell.unmount=Mock(side_effect=RuntimeError('unmount timeout'));cell.stop=Mock(return_value=[0]);cell.remove_tree=Mock()
            mon=Mock(rows=[]);mon.is_alive.return_value=True
            res=dict(errors=[],MBs={k:1 for k in ('easy_write','easy_read','hard_write','hard_read')})
            with patch.object(h,'foreign_procs',return_value=set()):h.finish_run(cell,res,mon,set(),Path(d),False)
            cell.stop.assert_called_once();cell.remove_tree.assert_not_called()
            mon.join.assert_called_once_with(timeout=h.KILL_SECONDS)
            saved=json.loads((Path(d)/'result.json').read_text())
            self.assertFalse(saved['valid']);self.assertEqual(saved['unmount_rc'],124)
            self.assertTrue(any('unmount timeout' in e for e in saved['errors']))

    def test_nonzero_shutdown_retains_tree(self):
        with tempfile.TemporaryDirectory() as d:
            cell=self.cell(d);cell.n=1;cell.procs=[self.proc()];cell.procs[0].poll.return_value=None
            cell.unmount=Mock(return_value=0);cell.stop=Mock(return_value=[-9]);cell.remove_tree=Mock()
            res=dict(errors=[],MBs={k:1 for k in ('easy_write','easy_read','hard_write','hard_read')})
            with patch.object(h,'foreign_procs',return_value=set()),patch.object(h.Path,'read_text',return_value='0 0 0'):
                h.finish_run(cell,res,None,set(),Path(d),False)
            cell.remove_tree.assert_not_called();self.assertFalse(res['valid'])

    def test_pre_read_unmount_failure_stops_before_remount_or_read(self):
        with tempfile.TemporaryDirectory() as d:
            a=self.args();a.out=d;a.mounts=2;a.tag='test';a.easy_t='2m';a.quota='1G'
            a.rdma_dev=None;a.remount=True;a.keep=True
            cell=self.cell(d);cell.tree=Path(d);cell.env={};cell.argvs=[]
            cell.start=Mock();cell.mount=Mock();cell.unmount=Mock(return_value=124);cell.groups=Mock()
            monitor=Mock();monitor.window.return_value={}
            with patch.object(h,'measurement_config',return_value={}),patch.object(h,'Cell',return_value=cell), \
                 patch.object(h,'open',unittest.mock.mock_open(read_data='0 0 0'),create=True), \
                 patch.object(h,'sh',return_value=subprocess.CompletedProcess([],0,'','')), \
                 patch.object(h,'foreign_procs',return_value=set()),patch.object(h,'disk_dev',return_value='mock'), \
                 patch.object(h,'Monitor',return_value=monitor),patch.object(h,'finish_run'), \
                 patch.object(h,'run_ior',return_value=(1,{})) as run:
                result=h.one_run(a,3,1,'test')
            self.assertEqual(run.call_count,1)
            self.assertEqual(run.call_args.args[1],'easy_write')
            cell.mount.assert_called_once()
            self.assertIn('unmount before easy_read',result['errors'])

    def test_readback_uses_a_fresh_mount_only_after_ior_own_failure(self):
        for error, mount_error, reads in ((h.IorFailed('close'), None, True),
                                          (h.IorFailed('close'), RuntimeError('mount failed'), False),
                                          (subprocess.TimeoutExpired('ior', 1), None, False),
                                          (RuntimeError('IOR cleanup failed'), None, False)):
            with self.subTest(error=error, mount=mount_error), tempfile.TemporaryDirectory() as d:
                a=self.args();a.out=d;a.tag='test';a.easy_t='2m';a.quota='1G'
                a.rdma_dev=None;a.remount=True;a.keep=True;a.readback=True
                cell=self.cell(d);cell.tree=Path(d);cell.argvs=[];old=list(cell.mnts)
                cell.start=Mock();cell.mount=Mock(side_effect=[None,mount_error]);cell.unmount=Mock();cell.groups=Mock()
                with patch.object(h,'measurement_config',return_value={}),patch.object(h,'Cell',return_value=cell), \
                     patch.object(h,'open',unittest.mock.mock_open(read_data='0 0 0'),create=True), \
                     patch.object(h,'sh',return_value=subprocess.CompletedProcess([],0,'5 b\n7 a\n','')), \
                     patch.object(h,'foreign_procs',return_value=set()),patch.object(h,'disk_dev',return_value='mock'), \
                     patch.object(h,'Monitor'),patch.object(h,'finish_run'), \
                     patch.object(h,'run_ior',side_effect=[error,(1,{})]) as run:
                    result=h.one_run(a,3,1,'test')
                self.assertEqual([c.args[1] for c in run.call_args_list],['easy_write']+(['easy_readback'] if reads else []))
                self.assertEqual(result['MBs'],{});self.assertTrue(result['errors'])
                cell.unmount.assert_not_called()  # the failed clients are left alone
                if not isinstance(error,h.IorFailed):
                    self.assertNotIn('readback',result);self.assertEqual(cell.mnts,old)
                    continue
                fresh=cell.work/'mnt-readback';back=result['readback']
                self.assertEqual(cell.mnts,old+[fresh])  # so that finish_run unmounts it
                self.assertEqual(back['read']=='ok',reads);self.assertFalse(back['content_compared'])
                if reads:
                    self.assertEqual(run.call_args.args[0].mnts,[fresh]*2)
                    self.assertEqual(back['sizes']['files'],['7 a','5 b'])

    def test_native_ignored_term_requires_kill(self):
        p=subprocess.Popen([sys.executable,'-u','-c',
            'import signal; signal.signal(signal.SIGTERM,signal.SIG_IGN); print("ready"); signal.pause()'],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
        try:
            with self.assertRaises(subprocess.TimeoutExpired) as timed:
                p.communicate(timeout=1)
            self.assertIn(b'ready',timed.exception.output)
            self.assertEqual(h.terminate_owned(p,.1,1),[])
            self.assertEqual(p.returncode,-signal.SIGKILL)
        finally:
            h.terminate_owned(p,.1,1)
            p.stdout.close();p.stderr.close()

    def test_unmount_failure_does_not_skip_other_mounts(self):
        cell=object.__new__(h.Cell);cell.mnts=['m0','m1'];cell.tree=Path('.');cell.env={};cell.cleanup_errors=[]
        with patch.object(h.os.path,'ismount',return_value=True),patch.object(h,'sh',side_effect=subprocess.TimeoutExpired('unmount',700)) as command:
            self.assertEqual(cell.unmount(),124)
        self.assertEqual(command.call_count,2);self.assertEqual(len(cell.cleanup_errors),2)

if __name__=='__main__':unittest.main()
