"""Offline only. Run eight.sh in an empty tree with a harmless writer stand-in."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

WRAPPER = Path(__file__).resolve().with_name('eight.sh')
STUB = """
import os, sys
from pathlib import Path
name = Path(os.environ['TMPDIR']).name
mode = os.environ.get(name, 'ok')
if mode == 'missing':
    sys.exit(0)
if mode == 'skip':
    print('NOTRUN: needs FUSE')
    sys.exit(0)
print('longest call 0.10s, bound 8.00s (tag+pwrite+fsync or close timing only): PASS')
if mode != 'partial':
    print('final content check: PASS (tags [], 0 bytes)')
    print('replicas identical: ' + ('FAIL' if mode == 'bad' else 'PASS'))
print('finished ' + name, file=sys.stderr)
sys.exit(int(mode) if mode.isdecimal() else 0)
"""
NAMES = [f'c{i}' for i in range(1, 9)] + ['solo']


class ParallelWrapper(unittest.TestCase):
    def check_case(self, **modes):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / 'scripts/evidence/task-gb/same_chunk_writers.py'
            stub.parent.mkdir(parents=True)
            stub.write_text(STUB)
            work = root / 'work dir'
            result = subprocess.run(['sh', str(WRAPPER), str(work)], cwd=root,
                                    env=dict(PATH=os.environ['PATH'], **modes),
                                    text=True, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, int(bool(modes)), result)
            for name in NAMES:
                mode = modes.get(name, 'ok')
                rc = int(mode) if mode.isdecimal() else 0
                self.assertEqual((work / (name + '.rc')).read_text(), f'{rc}\n')
                output = (work / (name + '.out')).read_text()
                if mode == 'missing':
                    self.assertEqual(output, '')
                elif mode == 'skip':
                    self.assertIn('NOTRUN', output)
                else:
                    self.assertIn('finished ' + name, output)

    def test_all(self):
        self.check_case()

    def test_early(self):
        self.check_case(c1='7')

    def test_multiple(self):
        self.check_case(c2='3', c6='5', c8='8', solo='9')

    def test_missing(self):
        self.check_case(c4='missing')

    def test_notrun(self):
        self.check_case(c7='skip')

    def test_solo(self):
        self.check_case(solo='11')

    def test_partial(self):
        self.check_case(solo='partial')

    def test_failure_text(self):
        self.check_case(c3='bad')


if __name__ == '__main__':
    unittest.main()
