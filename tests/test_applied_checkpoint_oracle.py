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
