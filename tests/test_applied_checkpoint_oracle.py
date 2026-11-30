#!/usr/bin/env python3
"""Current-format optional marker hints require complete cold cursor proof."""
import ast
import importlib.util
from pathlib import Path
import tempfile
import unittest

SOURCE = Path(__file__).parent/'live/applied_checkpoint_replay.py'
spec = importlib.util.spec_from_file_location('checkpoint_oracle', SOURCE)
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def record(index):
    return index.to_bytes(8, 'big') + (index ^ ((1 << 64)-1)).to_bytes(8, 'big')


class Oracle(unittest.TestCase):
    @staticmethod
    def status():
        return ('node 3 root=1 salt=7 groups=2\n'
                ' group 0 hosted=1 role=FOLLOWER leader=0 term=1 commit=12 applied=12 voters=0x7 joint=0 retired=0\n'
                ' group 2 hosted=1 role=FOLLOWER leader=1 term=1 commit=21 applied=21 voters=0xe joint=0 retired=0\n')

    def test_dual_group_follower_admission(self):
        status = self.status()
        proof = replay.follower_status(status)
        self.assertTrue(proof['ready'])
        self.assertEqual(proof['node_id'], 3)
        for changed in (status.replace('hosted=1', 'hosted=0', 1),
                        status.replace('FOLLOWER', 'LEADER', 1),
                        status.replace('joint=0', 'joint=1', 1),
                        status.replace('retired=0', 'retired=1', 1),
                        status.replace('commit=12 applied=12', 'commit=0 applied=0'),
                        status.replace('applied=12', 'applied=11')):
            with self.subTest(changed=changed):
                self.assertFalse(replay.follower_status(changed)['ready'])
        for changed in ('', status.splitlines()[0], status+status.splitlines()[1]+'\n',
                        status.replace('group 2', 'group 0')):
            with self.assertRaises(AssertionError):
                replay.follower_status(changed)

    def test_selected_fault_process_endpoint_root_and_environment(self):
        from types import SimpleNamespace
        root, work = Path('/fixture/n4'), Path('/fixture/work')
        endpoint = '127.0.0.1:22503'
        processes = [SimpleNamespace(args=['/fixture/efsd', endpoint, str(root)])]
        identities = [dict(pid=4, fault_scope=str(work/'applied-marker-fault'),
                           preload=str(work/'applied-checkpoint-fault.so'))]
        proof = replay.fault_identity(processes, identities, endpoint, root, work)
        self.assertEqual(replay.TARGET, 3)
        self.assertEqual((proof['endpoint'], proof['physical_root'], proof['fixture_index']),
                         (endpoint, str(root), 3))
        for field in ('fault_scope', 'preload'):
            bad = dict(identities[0]);bad[field] = '/wrong'
            with self.assertRaises(AssertionError):
                replay.fault_identity(processes, [bad], endpoint, root, work)
        with self.assertRaises(AssertionError):
            replay.fault_identity(processes, identities, '127.0.0.1:22502', root, work)
        with self.assertRaises(AssertionError):
            replay.fault_identity(processes, identities, endpoint, Path('/wrong'), work)
        with self.assertRaises(AssertionError):
            replay.fault_identity(processes*2, identities*2, endpoint, root, work)

    def test_harness_shares_applied_target_and_keeps_wal_target(self):
        tree = ast.parse((SOURCE.parent/'gc_reclamation.py').read_text())
        start = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name=='start')
        self.assertTrue(any(isinstance(n, ast.ImportFrom) and n.module=='applied_checkpoint_replay'
                            and any(x.name=='TARGET' and x.asname=='applied_target' for x in n.names)
                            for n in ast.walk(start)))
        branches = [ast.unparse(n.test) for n in ast.walk(start) if isinstance(n, ast.If)]
        self.assertIn('a.applied_checkpoint_replay_only and i == applied_target', branches)
        self.assertIn('a.kv_wal_persistence_only and i == 2', branches)

    @staticmethod
    def placement():
        def status(node, roles, hosted=(1,1)):
            lines=['node %d root=1 salt=7 groups=2' % node]
            for group,role,host in zip((0,2),roles,hosted):
                leader=node-1 if role=='LEADER' else (2 if group==0 else 1)
                lines.append(' group %d hosted=%d role=%s leader=%d term=1 commit=21 applied=21 voters=0x7 joint=0 retired=0' % (group,host,role,leader))
            return '\n'.join(lines)+'\n'
        return [status(1,('FOLLOWER','FOLLOWER'),(1,0)),
                status(3,('LEADER','FOLLOWER')),
                status(4,('FOLLOWER','FOLLOWER'),(0,1)),
                status(2,('FOLLOWER','LEADER'))]

    def test_checked_transfer_uses_actual_member_id(self):
        statuses=[replay.follower_status(text) for text in self.placement()]
        self.assertFalse(statuses[3]['ready'])
        self.assertEqual(replay.follower_transfers(statuses,3),[(2,3)])
        import copy
        for field,value in (('hosted',0),('joint',1),('retired',1),('applied',20),('role','LEADER')):
            changed=copy.deepcopy(statuses)
            changed[1]['groups'][2][field]=value
            self.assertEqual(replay.follower_transfers(changed,3),[])
        with self.assertRaises(AssertionError):
            replay.follower_transfers(statuses[:3],2)
        changed=copy.deepcopy(statuses);changed[3]['groups'][0]['hosted']=0
        with self.assertRaises(AssertionError):
            replay.follower_transfers(changed,3)

    def test_placement_checked_before_fault_arm_and_shared_budget(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        endpoints=['127.0.0.1:'+str(22500+i) for i in range(4)]
        now=[0.0];commands=[];reports=[];transferred=[False]
        def run(argv,**kwargs):
            commands.append((argv,kwargs['timeout']))
            self.assertAlmostEqual(kwargs['timeout'],60-now[0])
            now[0]+=.1
            if argv[1]=='raft-step-down':
                self.assertEqual(argv[2:],[endpoints[3],'2','3'])
                transferred[0]=True
                return SimpleNamespace(returncode=0,stdout='raft-step-down rc=0',stderr='')
            text=self.placement()[endpoints.index(argv[2])]
            if transferred[0] and argv[2]==endpoints[3]:
                text=text.replace('role=LEADER leader=1','role=FOLLOWER leader=2')
            return SimpleNamespace(returncode=0,stdout=text,stderr='')
        def sleep(seconds):now[0]+=seconds
        with patch.object(replay.time,'monotonic',side_effect=lambda:now[0]), \
                patch.object(replay.time,'sleep',side_effect=sleep), \
                patch.object(replay.subprocess,'run',side_effect=run):
            result=replay.place_follower('/fixture/efs-mgmt',endpoints,3,{},reports.append)
        self.assertTrue(result['ready'])
        self.assertTrue(reports[-1]['transfers'])
        self.assertTrue(all(command[1] in ('raft-status','raft-step-down') for command,_ in commands))
        # Gate arming stays after successful admission in the actual exercise.
        tree=ast.parse(SOURCE.read_text())
        exercise=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='exercise')
        calls=[n for n in ast.walk(exercise) if isinstance(n,ast.Call)]
        admission=next(n.lineno for n in calls if isinstance(n.func,ast.Name) and n.func.id=='place_follower')
        arm=next(n.lineno for n in calls if isinstance(n.func,ast.Attribute) and isinstance(n.func.value,ast.Name)
                 and n.func.value.id=='gate' and n.func.attr=='touch')
        self.assertLess(admission,arm)

    def test_actual_exercise_passes_explicit_environment_to_placement(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        tree=ast.parse(SOURCE.read_text())
        exercise=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='exercise')
        first=next(i for i,n in enumerate(exercise.body) if isinstance(n,ast.Assign)
                   and any(isinstance(t,ast.Name) and t.id=='endpoints' for t in n.targets))
        last=next(i for i,n in enumerate(exercise.body[first:],first) if isinstance(n,ast.Assert)
                  and isinstance(n.test,ast.Subscript))
        exercise.body=exercise.body[first:last+1]
        selected=ast.fix_missing_locations(ast.Module(body=[exercise],type_ignores=[]))
        with tempfile.TemporaryDirectory() as directory:
            work=Path(directory)
            environment={'EFS_TEST_FIXTURE_TOKEN':'inherited-by-owned-daemons'}
            placement=Mock(return_value={'ready':True})
            ns=dict(vars(replay),place_follower=placement,selected_identity={},
                    mgmt=Path('/fixture/efs-mgmt'),target=replay.TARGET)
            self.assertNotIn('env',ns)
            exec(compile(selected,str(SOURCE),'exec'),ns)
            args=SimpleNamespace(port=22500)
            processes=[SimpleNamespace(args=['/fixture/efsd','127.0.0.1:'+str(22500+i),'/fixture/n'+str(i)]) for i in range(4)]
            ns['exercise'](args,work,[work]*4,work,None,None,None,None,None,None,None,processes,environment)
            self.assertEqual(placement.call_count,1)
            self.assertIs(placement.call_args.args[3],environment)

    def test_placement_timeout_and_unknown_transfer_fail_closed(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        endpoints=['127.0.0.1:'+str(22500+i) for i in range(4)]
        now=[0.0];commands=[]
        def run(argv,**kwargs):
            commands.append(argv)
            now[0]+=kwargs['timeout']
            return SimpleNamespace(returncode=0,stdout=self.placement()[0],stderr='')
        with patch.object(replay.time,'monotonic',side_effect=lambda:now[0]), \
                patch.object(replay.subprocess,'run',side_effect=run),self.assertRaisesRegex(AssertionError,'timed out'):
            replay.place_follower('/fixture/efs-mgmt',endpoints,3,{},lambda x:None)
        self.assertEqual(len(commands),1)
        def refused(argv,**kwargs):
            if argv[1]=='raft-step-down':return SimpleNamespace(returncode=1,stdout='rc=-1',stderr='')
            return SimpleNamespace(returncode=0,stdout=self.placement()[endpoints.index(argv[2])],stderr='')
        with patch.object(replay.subprocess,'run',side_effect=refused),self.assertRaisesRegex(AssertionError,'transfer refused'):
            replay.place_follower('/fixture/efs-mgmt',endpoints,3,{},lambda x:None)

    def test_absent_hints_require_covering_cold_cursors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hints = replay.marker_hints(root)
            self.assertEqual(hints, {0: None, 2: None})
            old = replay.hint_indexes(hints)
            self.assertEqual(old, {0: 0, 2: 0})
            frontiers = {0: (17, 17), 2: (39, 38)}
            self.assertEqual(replay.validate_cursor_proof('0 17\n2 38\n', old, frontiers),
                             {0: 17, 2: 38})
            for text in ('', '0 17\n', '0 17\n0 17\n2 38\n', '0 17\n1 38\n',
                         '0 17\n2 37\n', '0 0\n2 38\n', '0 -1\n2 38\n',
                         '0 17 99\n2 38\n', '0 17\n2 %d\n' % (1 << 64)):
                with self.subTest(text=text), self.assertRaises((AssertionError, ValueError)):
                    replay.validate_cursor_proof(text, old, frontiers)

    def test_present_hint_validation_and_advancement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'mdraft').mkdir()
            path = root/'mdraft/applied.0'
            path.write_bytes(record(12))
            hints = replay.marker_hints(root)
            self.assertEqual(hints, {0: record(12), 2: None})
            old = replay.hint_indexes(hints)
            self.assertEqual(old, {0: 12, 2: 0})
            for text in ('0 12\n2 23\n', '0 11\n2 23\n'):
                with self.assertRaises(AssertionError):
                    replay.validate_cursor_proof(text, old, {0: (12, 12), 2: (23, 23)})
            self.assertEqual(replay.validate_cursor_proof('0 13\n2 23\n', old,
                             {0: (13, 13), 2: (23, 23)}), {0: 13, 2: 23})
            for malformed in (b'', b'\0'*15, b'\0'*17, b'\0'*16, record(12)[:-1]+b'\0'):
                path.write_bytes(malformed)
                with self.subTest(malformed=malformed), self.assertRaises(AssertionError):
                    replay.marker_hints(root)
            path.unlink()
            path.mkdir()
            with self.assertRaises(IsADirectoryError):
                replay.marker_hints(root)

    def test_all_mutation_frontiers_mandatory(self):
        for old, frontiers in (({0: 0}, {0: (1, 1), 2: (2, 2)}),
                               ({0: 0, 2: 0}, {0: (1, 1)}),
                               ({0: 0, 2: 0}, {0: (0, 1), 2: (2, 2)})):
            with self.assertRaises(AssertionError):
                replay.validate_cursor_proof('0 1\n2 2\n', old, frontiers)

    def test_actual_exercise_requires_stopped_follower_cursor_before_restart(self):
        # Extract the actual control-flow slice. Stubs prove ordering and that
        # failed/missing cursor proof prevents restart even without marker files.
        tree = ast.parse(SOURCE.read_text())
        exercise = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name=='exercise')
        first = next(i for i, n in enumerate(exercise.body)
                     if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                     and isinstance(n.value.func, ast.Name) and n.value.func.id=='stop')
        last = next(i for i, n in enumerate(exercise.body[first:], first)
                    if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                    and isinstance(n.value.func, ast.Name) and n.value.func.id=='start')
        selected = ast.fix_missing_locations(ast.Module(body=exercise.body[first:last+1], type_ignores=[]))
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            stale='test-applied-marker: retaining checkpoint old\n'
            (work/'n3.log').write_text(stale)
            gate = work/'gate';gate.touch()
            for cold in ('0 10\n2 20\n', '0 10\n2 19\n', ''):
                events = []
                def run(args, **kwargs):
                    events.append('cursor' if '--cursor' in args else 'compile')
                    return type('Result', (), {'stdout': cold})()
                ns = dict(stop=lambda **kw: events.append('stop'), checkpoints=lambda: {0: None, 2: None},
                          baseline={0: None, 2: None}, work=work, fault_log_start=len(stale),
                          fault_log=work/'n3.log',
                          mgmt=Path('/fixture/efs-mgmt'), run=run, roots=[None, None, work], target=2,
                          validate_cursor_proof=replay.validate_cursor_proof, old={0: 0, 2: 0},
                          before={0: (10, 10), 2: (20, 20)}, gate=gate,
                          start=lambda: events.append('start'))
                if cold=='0 10\n2 20\n':
                    exec(compile(selected, str(SOURCE), 'exec'), ns)
                    self.assertEqual(events, ['stop', 'compile', 'cursor', 'start'])
                    self.assertFalse(ns['marker_write_eio'])
                    (work/'n3.log').write_text(stale+'test-applied-marker: retaining checkpoint new\n')
                    gate.touch()
                    exec(compile(selected, str(SOURCE), 'exec'), ns)
                    self.assertTrue(ns['marker_write_eio'])
                    (work/'n3.log').write_text(stale)
                else:
                    with self.assertRaises(AssertionError):
                        exec(compile(selected, str(SOURCE), 'exec'), ns)
                    self.assertNotIn('start', events)
                gate.touch()


if __name__=='__main__':
    unittest.main()
