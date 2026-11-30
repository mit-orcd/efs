#!/usr/bin/env python3
"""Evidence only (K171): does the arrival-order case of test_k171_append_identity.py catch a sleeper that leaves its
identity sleep under a shut window, when a sleeper is late to look?

In a temporary copy of the tree, a woken identity sleeper that finds no room waits 20 ms, its lock released, before
it looks again. The `order` case runs on that code, and on it with the pool mutant `identity: leaves without room`.
Exit 0: every run of the first passes and every run of the second fails.
usage: late_sleeper.py [runs, default 5] [a test file to use instead of the tree's]
"""
from pathlib import Path
import shutil, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[3]
runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5
WAKE = '        if (pthread_cond_timedwait(&opid_turn_cv, &opid_mu, &until)) break;\n'
LATE = ('        if (!opid_room_locked()) { pthread_mutex_unlock(&opid_mu); '
        'nanosleep(&(struct timespec){0, 20000000}, 0); pthread_mutex_lock(&opid_mu); }\n')


def once(s, old, new):
    assert s.count(old) == 1, old
    return s.replace(old, new)


with tempfile.TemporaryDirectory(prefix='efs-k171-late-') as d:
    for tree in ('src', 'include', 'deps', 'tests'):
        shutil.copytree(root / tree, Path(d) / tree, ignore=shutil.ignore_patterns('*.o', '__pycache__'))
    if len(sys.argv) > 2:
        shutil.copy(sys.argv[2], Path(d) / 'tests/test_k171_append_identity.py')
    rpc = Path(d) / 'src/client/inode_rpc.c'
    late = once(rpc.read_text(), WAKE, WAKE + LATE)
    ok = True
    for name, code in (('late', late), ('late+mutant', once(late, ' && opid_room_locked()) {', ') {'))):
        rpc.write_text(code)
        passed = 0
        for _ in range(runs):
            p = subprocess.run([sys.executable, 'tests/test_k171_append_identity.py', 'order'], cwd=d,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120)
            assert 'error:' not in p.stderr, p.stderr[-1500:]
            passed += p.returncode == 0
        print(f'{name}: {passed} of {runs} runs passed')
        ok = ok and passed == (runs if name == 'late' else 0)
print('late sleeper:', 'PASS' if ok else 'FAIL')
sys.exit(0 if ok else 1)
