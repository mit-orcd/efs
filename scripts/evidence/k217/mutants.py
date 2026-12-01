"""K217: broken builds of write.c / read.c must fail a unit case. Run at the repo root; restores the sources."""
import os, shutil, subprocess, sys, tempfile
W, R = 'src/client/write.c', 'src/client/read.c'
TAIL = '''        putid_drop_snapshot(ino, ci, gen, seq); /* first: a pull keeps a row an identity still owns */
        dcache_drop_locked(ino, ci, 1);         /* keeps it if a write() got in meanwhile */
        dcache_forget_images(ino, ci);
        efs_client_map_opened(ino);             /* the next read() asks for the row again */
'''
def lines(*order):
    l = TAIL.splitlines(True)
    return ''.join(l[i] for i in order)
M = [
 ('no-drop', W, '    if (drop) {\n        pthread_mutex_lock', '    if (0) {\n        pthread_mutex_lock', 'k201_ordered_size k38_stale_span_replay'),
 ('bump-before-drop', W, TAIL, lines(0, 2, 1, 3), 'k201_ordered_size'),
 ('open-before-identity', W, TAIL, lines(3, 0, 1, 2), 'k201_ordered_size'),
 ('invalidate-before-bump', W, '    __atomic_add_fetch(&g_dcache_discards, 1, __ATOMIC_RELEASE);\n    efs_rdcache_invalidate(ino, ci);\n',
  '    efs_rdcache_invalidate(ino, ci);\n    __atomic_add_fetch(&g_dcache_discards, 1, __ATOMIC_RELEASE);\n', 'k201_ordered_size'),
 ('unconditional-drop', W, 'dcache_drop_locked(ino, ci, 1);         /* keeps', 'dcache_drop_locked(ino, ci, 0);         /* keeps', 'k201_ordered_size'),
 ('drop-with-lost-byte', W, 'int drop = settled && !noted;', 'int drop = settled;', 'k201_ordered_size k38_stale_span_replay'),
 ('drop-dead-unit', W, '        drop = 0; /* K201 discards a dead unit whole, at the next claim */\n', '', 'k201_ordered_size'),
 ('stall-kept', W, '                e->stalled = 0;\n                wb_error_record_resolve(ino);\n            }\n            dcache_pin_release(e);',
  '            }\n            dcache_pin_release(e);', 'k201_ordered_size'),
 ('release-before-veto', W, '    int drop = settled && !noted;\n', '    int drop = settled && !noted;\n    if (drop && e) {\n        e->stalled = 0;\n        dcache_pin_release(e);\n    }\n', 'k201_ordered_size'),
 ('ignore-newer', W, 'settled = !e->dirty && !e->snapshots && !efs_writer_state_owned(e->writer);', 'settled = 1;', 'k201_ordered_size'),
 ('report-drop-no-bump', W, '    dcache_forget_images(ino, ci);\n    pthread_mutex_lock(dcache_mu(s));', '    efs_rdcache_invalidate(ino, ci);\n    pthread_mutex_lock(dcache_mu(s));', 'k201_ordered_size'),
 ('worker-no-recheck', R, '        if (efs_dcache_discards() != discards)\n            efs_rdcache_invalidate(job->ino, job->ci);\n', '        (void)discards;\n', 'k185_read'),
 ('worker-late-read', R, '        uint64_t discards = efs_dcache_discards(); /* K217: read before the overlay */\n        int whole = !efs_dcache_overlay(job->ino, job->ci, job->chunk, chunk_size) && observed_key;\n',
  '        int whole = !efs_dcache_overlay(job->ino, job->ci, job->chunk, chunk_size) && observed_key;\n        uint64_t discards = efs_dcache_discards();\n', 'k185_read'),
]
bad = 0
for name, path, a, b, tests in M:
    src = open(path).read()
    assert src.count(a) == 1, name
    keep = tempfile.mktemp(); shutil.copy2(path, keep)
    try:
        open(path, 'w').write(src.replace(a, b))
        for t in tests.split():
            r = subprocess.run([sys.executable, f'tests/test_{t}.py'], capture_output=True, text=True, timeout=600)
            out = (r.stdout + r.stderr).splitlines()
            why = next((x for x in out if 'FAIL' in x or 'ssert' in x or 'error:' in x), '')
            print(f'{name:24} {t:24} {"caught" if r.returncode else "NOT CAUGHT"}  {why[:130]}', flush=True)
            bad += not r.returncode
    finally:
        shutil.copy2(keep, path); os.unlink(keep)
print('uncaught:', bad)
