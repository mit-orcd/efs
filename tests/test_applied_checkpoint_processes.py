#!/usr/bin/env python3
"""Applied-marker identity evidence uses live fixture children, never pgrep."""
import ast
import importlib.util
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).parent / 'live/applied_checkpoint_replay.py'
spec = importlib.util.spec_from_file_location('checkpoint_replay', SOURCE)
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


class ProcessIdentity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.processes = []
        for i in (0, 1, 3, 2):  # actual follower-fault launch order
            args = ['/fixture/efsd']
            if i:
                args += ['--join', '127.0.0.1:22500', '--listen', '127.0.0.1:'+str(22500+i)]
            else:
                args += ['127.0.0.1:22500']
            args += ['/fixture/n'+str(i+1), '--discovery-port', '0']
            proc = SimpleNamespace(pid=100+i, args=args, poll=Mock(return_value=None))
            self.processes.append(proc)
            directory = self.root / 'proc' / str(proc.pid)
            directory.mkdir(parents=True)
            (directory/'cmdline').write_bytes(b'\0'.join(os.fsencode(arg) for arg in args)+b'\0')
            (directory/'environ').write_text('EFS_RAFT_APPLIED_INTERVAL_MS=10\0'
                'EFS_TEST_APPLIED_FAULT=/fixture/fault\0LD_PRELOAD=/fixture/preload.so\0')
        self.paths = patch.object(replay, 'Path', side_effect=lambda path: self.root / str(path).lstrip('/'))
        self.paths.start()
        self.addCleanup(self.paths.stop)

    def test_current_cli_children_have_complete_identity_evidence(self):
        with patch.object(replay.subprocess, 'check_output', side_effect=AssertionError('must not discover processes')):
            identities = replay.daemon_identities(self.processes)
        self.assertEqual([row['pid'] for row in identities], [100, 101, 103, 102])
        self.assertTrue(all(row['applied_interval_ms']=='10' and
                            row['fault_scope']=='/fixture/fault' and
                            row['preload']=='/fixture/preload.so' for row in identities))
        self.assertTrue(all('--port ' not in row['command'] for row in identities))

    def test_exercise_collects_current_cli_without_process_search(self):
        # Execute the actual identity preamble, stopping before the live workload.
        tree = ast.parse(SOURCE.read_text())
        exercise = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                        and node.name=='exercise')
        end = next(i for i, node in enumerate(exercise.body) if isinstance(node, ast.FunctionDef))
        exercise.body = exercise.body[:end]+[ast.Return(value=ast.Name(id='identities', ctx=ast.Load()))]
        tree = ast.fix_missing_locations(ast.Module(body=[exercise], type_ignores=[]))
        namespace = dict(vars(replay))
        namespace['fault_identity'] = Mock(return_value={})
        exec(compile(tree, str(SOURCE), 'exec'), namespace)
        args = SimpleNamespace(server_binary=None, port=22500)
        call_args = [args,self.root,[self.root]*4,self.root,None,None,None,None,None,None,None]
        if any(arg.arg=='servers' for arg in exercise.args.args):
            call_args.append(self.processes)
        if any(arg.arg=='env' for arg in exercise.args.args):
            call_args.append({'fixture_environment':'explicit'})
        with patch.object(replay.subprocess, 'check_output', side_effect=AssertionError('must not discover processes')):
            identities = namespace['exercise'](*call_args)
        self.assertEqual(len(identities), 4)
        self.assertTrue((self.root/'applied-checkpoint-processes.json').is_file())

    def test_exactly_four_distinct_owned_processes(self):
        for processes in (self.processes[:3], self.processes+[self.processes[0]],
                          self.processes[:3]+[self.processes[0]]):
            with self.subTest(count=len(processes)), self.assertRaises(AssertionError):
                replay.daemon_identities(processes)

    def test_dead_child_refused(self):
        self.processes[2].poll.return_value = 1
        with self.assertRaisesRegex(AssertionError, 'owned daemon exited'):
            replay.daemon_identities(self.processes)

    def test_exit_during_read_refused(self):
        self.processes[0].poll.side_effect = [None, 1]
        with self.assertRaisesRegex(AssertionError, 'during identity read'):
            replay.daemon_identities(self.processes)

    def test_replaced_command_refused(self):
        (self.root/'proc/100/cmdline').write_bytes(b'/other/efsd\0')
        with self.assertRaisesRegex(AssertionError, 'command changed'):
            replay.daemon_identities(self.processes)

    def test_missing_process_refused(self):
        (self.root/'proc/100/environ').unlink()
        with self.assertRaises(FileNotFoundError):
            replay.daemon_identities(self.processes)

    def test_live_harness_passes_its_process_handles(self):
        tree = ast.parse((Path(__file__).parent/'live/gc_reclamation.py').read_text())
        branch = next(node for node in ast.walk(tree) if isinstance(node, ast.If)
                      and ast.unparse(node.test)=='a.applied_checkpoint_replay_only'
                      and any(isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id=='exercise'
                              for x in ast.walk(node)))
        calls = [node for node in ast.walk(branch) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name) and node.func.id=='exercise']
        self.assertEqual([ast.unparse(arg) for arg in calls[0].args[-2:]], ['servers','env'])


if __name__=='__main__':
    unittest.main()
