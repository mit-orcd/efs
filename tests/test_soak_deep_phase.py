import sys
from pathlib import Path
import tempfile
import json
import unittest
import runpy
import io
from unittest.mock import patch, Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/soak'))
from deep_phase_probe import Summary,run
from many_phase_probe import Summary as ManySummary, run as run_many, cleanup_process_group
from mkdir_profile import summarize
from many_close_profile import summarize as summarize_closes


class PhaseTest(unittest.TestCase):
    def test_close_window_aggregates_only_complete_bounded_samples(self):
        rows = [
            'CLOSE-PROF ino=42 mono_ms=1200 total_ms=150 wb_ms=10 append_lock_ms=20 put_ms=50 report_ms=70 rc=0',
            'CLOSE-PROF ino=99 mono_ms=1500 total_ms=200 wb_ms=0 append_lock_ms=0 put_ms=100 report_ms=100 rc=-13',
            'CLOSE-PROF ino=42 mono_ms=1100 total_ms=200 wb_ms=0 append_lock_ms=0 put_ms=100 report_ms=100 rc=0',
            'CLOSE-PROF mono_ms=3000',
            'CLOSE-PROF mono_ms=1400 total_ms=200 wb_ms=0 append_lock_ms=0 put_ms=1 report_ms=2 rc=0',
            'x'*5000,
            'CLOSE-PROF mono_ms=1400',
        ]
        result = summarize_closes([io.StringIO('\n'.join(rows)+'\n')], 1000, 2000)
        self.assertEqual((result['samples'], result['errors'], result['invalid'], result['outside_window'], result['oversized_lines']), (2, 1, 2, 2, 1))
        self.assertEqual(result['sums']['total_ms'], 350)
        self.assertEqual(result['sums']['put_ms'], 150)
        self.assertEqual(result['sums']['report_ms'], 170)
        self.assertEqual(result['maxima']['total_ms'], 200)
        self.assertNotIn('ino', json.dumps(result))
        with self.assertRaises(ValueError): summarize_closes([], 2, 1)

    def test_many_native_profiler_preserves_actual_case(self):
        import importlib.util, os
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location('native_many_suite', root/'tests/posix/posix_suite.py')
        suite = importlib.util.module_from_spec(spec); spec.loader.exec_module(suite)
        with patch.dict(os.environ, {}, clear=True):
            observer = runpy.run_path(str(root/'scripts/soak/many_steps_sitecustomize.py'))
        profile = observer['_profile']
        emitted = []
        profile.__globals__['_emit'] = lambda op, row: emitted.append((op, dict(row)))
        previous = sys.getprofile()
        original_open, original_write = open, suite.wr
        try:
            with tempfile.TemporaryDirectory() as tmp:
                sys.setprofile(profile)
                suite.dir_many_files(tmp)
                sys.setprofile(previous)
                self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertIs(open, original_open)
            self.assertIs(suite.wr, original_write)
            self.assertEqual(len(emitted), 36)
            for op in ('open', 'write', '__exit__'):
                rows = [row for key, row in emitted if key == op]
                self.assertEqual([row['count'] for row in rows], list(range(25, 301, 25)))
                self.assertEqual(rows[-1]['errors'], 0)
                self.assertGreater(rows[-1]['total_ns'], 0)
            with tempfile.TemporaryDirectory() as tmp:
                sys.setprofile(profile)
                with self.assertRaises(FileNotFoundError):
                    suite.dir_many_files(str(Path(tmp)/'missing'))
                sys.setprofile(previous)
            self.assertEqual(observer['_stats']['open']['errors'], 1)
        finally:
            sys.setprofile(previous)

    def test_many_cumulative_native_summary_rejects_unbounded_input(self):
        summary = ManySummary()
        for count in (25, 50, 75):
            summary.add(('manyop op=open count=%d errors=0 total_ns=%d max_ns=10' % (count, count)).encode())
        self.assertEqual(summary.operations['open']['count'], 75)
        for data in (b'manyop op=other count=1 errors=0 total_ns=1 max_ns=1',
                     b'manyop op=open count=301 errors=0 total_ns=301 max_ns=10',
                     b'manyop op=open count=25 errors=0 total_ns=25 max_ns=10'):
            summary.add(data)
        self.assertEqual(summary.invalid, 3)
        self.assertEqual(len(summary.operations), 1)

    def test_many_cleanup_signals_exited_leader_group(self):
        proc = Mock(pid=123)
        proc.poll.return_value = 0
        with patch('many_phase_probe.os.killpg') as kill:
            cleanup_process_group(proc)
            kill.assert_called_once_with(123, __import__('signal').SIGKILL)
        proc.wait.assert_not_called()

    def test_many_cleanup_escalates_only_owned_group(self):
        import subprocess, signal
        proc = Mock(pid=456)
        proc.poll.return_value = None
        proc.wait.side_effect = [subprocess.TimeoutExpired('owned', 3), 0]
        with patch('many_phase_probe.os.killpg') as kill:
            cleanup_process_group(proc)
            self.assertEqual([c.args for c in kill.call_args_list],
                             [(456, signal.SIGTERM), (456, signal.SIGKILL), (456, signal.SIGKILL)])
        self.assertEqual(proc.wait.call_count, 2)

    def test_many_progress_is_bounded_and_lease_required(self):
        summary = ManySummary()
        for i in range(40):
            summary.add(b'test=dir_many_files event=created-025 pid=123 mono_ns=10')
        self.assertEqual(len(summary.phases), 29)
        self.assertEqual(summary.dropped, 11)
        for data in (b'broken', b'x'*513, b'test=other event=created-025 mono_ns=10',
                     b'test=dir_many_files event=created-301 mono_ns=10'):
            summary.add(data)
        self.assertEqual(summary.invalid, 4)
        self.assertEqual(set(summary.phases[0]), {'event', 'mono_ns'})
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r/'lease.json').write_text(json.dumps(dict(allow_write=False, valid_until=0)))
            with self.assertRaises(ValueError): run_many(r)
            self.assertFalse((r/'diag-many-attempt.json').exists())

    def test_aggregate_cases_depth_and_errors(self):
        s=Summary()
        for case in ('dir_deep_nesting','dir_deep_nesting_beyond_64'):
            for event,duration in [('enter',0),('exit',100),('error',50)]:
                s.add(f'deepstep test={case} op=mkdir event={event} depth=65 pid=123 mono_ns=10 elapsed_ns={duration}'.encode())
        self.assertEqual(len(s.groups),2)
        for g in s.groups.values():self.assertEqual(g,dict(enter=1,exit=1,error=1,total_ns=150,max_ns=100))

    def test_fixed_cardinality_and_no_payload_retention(self):
        s=Summary()
        for i in range(1000):
            s.add(f'deepstep test=dir_deep_nesting op=stat event=exit depth=60 pid={i} mono_ns=10 elapsed_ns=3'.encode())
        self.assertEqual(len(s.groups),1);self.assertEqual(next(iter(s.groups.values()))['exit'],1000)
        for i in range(100):s.add(b'test=dir_deep_nesting event=create pid=1 mono_ns=2')
        self.assertEqual(len(s.phases),32);self.assertEqual(s.dropped,68)

    def test_invalid_input_is_counted_not_stored(self):
        s=Summary()
        for data in [b'x'*513,b'\xff',b'broken',b'test=other event=create pid=1 mono_ns=2',
                     b'deepstep test=dir_deep_nesting op=stat event=exit depth=999 elapsed_ns=1']:
            s.add(data)
        self.assertEqual(s.invalid,5);self.assertEqual(s.groups,{})

    def test_denied_lease_starts_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp);(r/'lease.json').write_text(json.dumps(dict(allow_write=False,valid_until=0)))
            with self.assertRaises(ValueError):run(r)
            self.assertFalse((r/'diag-deep-attempt.json').exists())

    def test_sampled_namespace_and_selected_callback(self):
        lines=['namespace-prof: mkdir rc=0 psh=1 csh=2 dsh=1 total_us=100 session_us=10 prep_us=20 wait_us=30 commit_us=5',
               'PATH-PROF op=MKDIR pid=12 elapsed_ns=500 reply_ns=20 rc=0',
               'PATH-PROF op=MKDIR pid=99 elapsed_ns=900 reply_ns=40 rc=0',
               'namespace-prof: mkdir broken']
        result=summarize(lines,{12})
        self.assertEqual(result['invalid'],1)
        self.assertEqual(result['groups']['callback/mkdir']['totals']['elapsed_ns'],500)
        self.assertEqual(result['groups']['namespace/shards=1,2,1']['totals']['total_us'],100)

    def test_namespace_cardinality_is_bounded(self):
        result=summarize([f'namespace-prof: mkdir rc=0 psh={i} csh=1 dsh=1 total_us=1 session_us=0 prep_us=0 wait_us=0 commit_us=0' for i in range(100)])
        self.assertEqual(len(result['groups']),64);self.assertEqual(result['overflow'],36)

    def test_remote_profile_collector_includes_mkdir_summary(self):
        script=Path(__file__).resolve().parents[1]/'scripts/soak/collect_profile.py'
        with patch.object(sys,'argv',[str(script),'/data1/efs/evidence/test']),patch('sys.stdout',io.StringIO()):
            ns=runpy.run_path(str(script),run_name='test_collector')
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp);(r/'node.log').write_text('namespace-prof: mkdir rc=0 psh=1 csh=1 dsh=1 total_us=100 session_us=10 prep_us=20 wait_us=30 commit_us=5\n')
            output=io.StringIO()
            with patch('sys.stdout',output):exec(ns['script'],dict(ROOT=str(r),summarize=summarize))
            data=json.loads(output.getvalue())
            self.assertEqual(data['logs']['node']['mkdir_profile']['groups']['namespace/shards=1,1,1']['samples'],1)

    def test_deep_controller_diagnostic_flags_and_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp);m=dict(identity='mac-validation-deep-test',remote_root='/data1/efs/evidence/mac-validation-deep-test',hosts=['efs1','efs2','efs3'],probe='deep-phase',port=19434)
            (r/'prepared.json').write_text(json.dumps(m))
            script=Path(__file__).resolve().parents[1]/'scripts/soak/distributed_profile.py'
            with patch.object(sys,'argv',[str(script),str(r)]):ns=runpy.run_path(str(script),run_name='test_controller')
            self.assertEqual(ns['PORT'],19434)
            commands=[];ns['unit'].__globals__['ssh']=lambda h,c:commands.append(c)
            ns['unit']('efs1','node',['efsd'],'512M')
            ns['unit']('efs1','client-a',['efs-fuse'],'250M')
            self.assertIn('EFS_READ_PROF=1',commands[0]);self.assertNotIn('EFS_DEEP_PATH_PROF',commands[0])
            self.assertIn('EFS_DEEP_PATH_PROF=1',commands[1]);self.assertIn('MemoryMax=250M',commands[1])
            ns['unit'].__globals__['M']['diagnostic']=False
            commands.clear()
            ns['unit']('efs1','node',['efsd'],'512M')
            ns['unit']('efs1','client-a',['efs-fuse'],'250M')
            self.assertTrue(all('_PROF=' not in c and '_OBS=' not in c for c in commands))
            m['port']=19435;(r/'prepared.json').write_text(json.dumps(m))
            with patch.object(sys,'argv',[str(script),str(r)]),self.assertRaises(AssertionError):runpy.run_path(str(script),run_name='test_controller')

    def test_acceptance_keeps_original_cases_and_verdicts_without_observer(self):
        import os,time
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp).resolve()
            (r/'lease.json').write_text(json.dumps(dict(allow_write=True,valid_until=time.time()+90)))
            (r/'run.json').write_text(json.dumps(dict(remote_root=str(r),source='a'*40,diagnostic=False)))
            def runner(cmd,timeout):
                self.assertEqual(timeout,75)
                self.assertEqual(cmd[cmd.index('--filter')+1],'dir_deep_nesting')
                self.assertEqual(cmd[cmd.index('--jobs')+1],'1')
                (r/'diag-deep.tsv').write_text('# select\tdir_deep_nesting\n# select\tdir_deep_nesting_beyond_64\ndir_deep_nesting\tPASS\tok\ndir_deep_nesting_beyond_64\tFAIL\ttimeout after 15s\n# complete\n')
                return 1
            with patch.dict(os.environ,{},clear=True),patch('deep_phase_probe.run_suite',runner):result=run(r)
            self.assertFalse(result['diagnostic']);self.assertEqual(result['exit'],1)
            self.assertEqual(result['cases']['dir_deep_nesting_beyond_64'][0],'FAIL')
            self.assertFalse((r/'diag-deep.tsv').exists())
            self.assertNotIn('observer_sha256',result)

if __name__=='__main__':unittest.main()
