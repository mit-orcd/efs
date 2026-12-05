#!/usr/bin/env python3
"""K236 C1: mutants of the chunk take-back (src/client/write.c) against tests/test_k201_ordered_size.py, and of
the write gate (src/client/efs_fuse/delegation.c) against tests/delegation_lifetime.py.

Run from the repository root. Each mutant is written into write.c, the test is run, and the file is restored.
Prints KILLED or SURVIVED per mutant; exit status 1 if one survives."""
import pathlib, subprocess, sys

root = pathlib.Path(__file__).resolve().parents[3]
path = root / 'src/client/write.c'
orig = path.read_text()
i = orig.index('static int shared_take_back_chunk(efs_ino_t ino, uint32_t ci)\n{')
fn = orig[i:orig.index('\n}\n', i)]
mutants = [
    ('no identity drop', fn, fn.replace('    putid_drop(ino, ci, 0);\n', '')),
    ('no row forget', fn, fn.replace('    export_forget_unreported(ino, ci);\n', '')),
    ('no image forget', fn, fn.replace('    dcache_forget_images(ino, ci);\n', '')),
    ('no body drop', fn, fn.replace('        dcache_drop_locked(ino, ci, 0);', '        (void)0;')),
    ('in-upload not marked', fn, fn.replace('        e->taken_back = 1;', '        (void)0;')),
    ('stalled kept', fn, fn.replace('        e->stalled = 0;\n', '')),
    ('loss recorded', fn, fn.replace('wb_error_record_resolve(ino);', 'wb_error_record_lost(ino);')),
    ('mark ignored at PUT end', '        e->given_up_seq = 0;\n        return 2;', '        e->given_up_seq = 0;\n        return 0;'),
    ('marked twice', 'if (e && e->snapshots && !e->taken_back) {', 'if (e && e->snapshots) {'),
    ('mark count kept after the discard', fn, fn.replace('        __atomic_sub_fetch(&g_taken_back, 1, __ATOMIC_RELEASE);\n', '')),
    ('pending without a look', '    if (!__atomic_load_n(&g_taken_back, __ATOMIC_ACQUIRE))\n        return 0;', '    if (__atomic_load_n(&g_taken_back, __ATOMIC_ACQUIRE))\n        return 1;'),
    ('pending ignores the mark', '        pending = e && e->taken_back;', '        pending = 0;'),
]
survived = 0
try:
    for name, a, b in mutants:
        assert a != b and orig.count(a) == 1, name + ' did not apply'
        path.write_text(orig.replace(a, b))
        rc = subprocess.run([sys.executable, str(root / 'tests/test_k201_ordered_size.py')], capture_output=True).returncode
        print(name, 'KILLED' if rc else 'SURVIVED', flush=True)
        survived += not rc
finally:
    path.write_text(orig)
gate = root / 'src/client/efs_fuse/delegation.c'
whole = gate.read_text()
wait = '    while (rc == EFS_OK && (f->shared_write || (use->shared && f->cached_writes)))'
try:
    for name, b in (('gate: shared writes not alone', wait.replace('f->shared_write || ', '')),
                    ('gate: shared beside cached', wait.replace(' || (use->shared && f->cached_writes)', '')),
                    ('gate: cached not counted', None)):
        a = wait if b else '            f->cached_writes++;'
        assert whole.count(a) == 1, name + ' did not apply'
        gate.write_text(whole.replace(a, b or '            (void)0;'))
        rc = subprocess.run([sys.executable, str(root / 'tests/delegation_lifetime.py')], capture_output=True).returncode
        print(name, 'KILLED' if rc else 'SURVIVED', flush=True)
        survived += not rc
finally:
    gate.write_text(whole)
sys.exit(1 if survived else 0)
