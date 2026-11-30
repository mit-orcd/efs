#!/usr/bin/env python3
"""K171: each mutant of the flush threads' count of waiting whole chunks
(src/client/write.c), and the code before the fix when its commit is given as
the first argument, must fail the cases named with it of
tests/test_k171_reclaim_count.py. Each runs on a copy of src/, include/ and
tests/; a build error counts as survived."""
from pathlib import Path
import shutil, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[3]
F = 'src/client/write.c'
COUNT = '''    __atomic_add_fetch(&g_reclaim.full_kicks, 1, __ATOMIC_SEQ_CST);
    __atomic_add_fetch(&g_reclaim.complete, 1, __ATOMIC_SEQ_CST);
'''
RESTORE = '''                    if (__atomic_load_n(&g_reclaim.full_kicks,
                                        __ATOMIC_SEQ_CST) != kicked)
'''
LOAD = '''                kicked = __atomic_load_n(&g_reclaim.full_kicks,
                                         __ATOMIC_SEQ_CST);
'''
SPEND = '''                            while (c && !__atomic_compare_exchange_n(
                                            &g_reclaim.complete, &c, c - 1, 0,
                                            __ATOMIC_SEQ_CST,
                                            __ATOMIC_SEQ_CST))
                                ;
'''
MUTANTS = {  # name: ([(old, new)], cases that must fail)
    'a kick is not counted for the walk': ([(COUNT, COUNT.split('\n')[1] + '\n')], 'behind half-kicked'),
    'the two counts of a kick swapped': ([(COUNT, '\n'.join(COUNT.split('\n')[1::-1]) + '\n')], 'half-kicked'),
    'an empty walk drops the count': ([(RESTORE, '                    if (kicked == UINT64_MAX)\n')], 'behind'),
    'the test flipped': ([(RESTORE, RESTORE.replace('!= kicked', '== kicked'))], 'behind stale'),
    'the count always kept': ([(RESTORE, '                    if (kicked != UINT64_MAX)\n')], 'stale'),
    'kicks read after the walk': ([(RESTORE, '                    ' + LOAD.strip() + '\n' + RESTORE)], 'behind'),
    'check, then subtract': ([(SPEND, '''                            if (c)
                                __atomic_fetch_sub(&g_reclaim.complete, 1,
                                                   __ATOMIC_SEQ_CST);
''')], 'last-count'),
    'spent after the shard is unlocked': ([
        ('                        found = 1;\n                        if (is_full) {', '                        found = 1;\n                        full = is_full;\n                        if (0) {'),
        ('                int found = 0, pwhole = 0;\n', '                int found = 0, pwhole = 0;\n                int full = 0;\n'),
        ('                st = dcache_steal_dirty(pino, pci,', '''                if (full) {
                    uint64_t c = __atomic_load_n(&g_reclaim.complete, __ATOMIC_SEQ_CST);
                    while (c && !__atomic_compare_exchange_n(&g_reclaim.complete, &c, c - 1, 0,
                                                             __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST))
                        ;
                }
                st = dcache_steal_dirty(pino, pci,''')], 'claim'),
}

def run(name, edits, want, before=None):
    with tempfile.TemporaryDirectory(prefix='efs-k171-mut-') as td:
        for d in ('src', 'include', 'tests'):
            shutil.copytree(root / d, Path(td) / d, ignore=shutil.ignore_patterns('*.o', '__pycache__'))
        p = Path(td) / F
        if before:
            p.write_text(subprocess.check_output(['git', '-C', str(root), 'show', f'{before}:{F}'], text=True))
        else:
            t = p.read_text()
            for old, new in edits:
                assert t.count(old) == 1, (name, old)
                t = t.replace(old, new)
            p.write_text(t)
        r = subprocess.run([sys.executable, str(Path(td) / 'tests/test_k171_reclaim_count.py')],
                           capture_output=True, text=True, timeout=200)
        out = r.stdout + r.stderr
        last = out.strip().split('\n')[-1]
        failed = last.split('FAIL: ')[-1].split() if 'reclaim count FAIL: ' in last else []
        ok = r.returncode and set(want.split()) <= set(failed)
        print(f"{'KILLED' if ok else 'SURVIVED'} {name}: failing cases {' '.join(failed) or '(none: ' + last[-200:] + ')'}")
        return ok

results = [run(n, e, w) for n, (e, w) in MUTANTS.items()]
if sys.argv[1:]:
    results.append(run(f'the code at {sys.argv[1]}', [], 'behind half-kicked claim last-count', sys.argv[1]))
print(f'{sum(map(bool, results))} of {len(results)} killed')
raise SystemExit(0 if all(results) else 1)
