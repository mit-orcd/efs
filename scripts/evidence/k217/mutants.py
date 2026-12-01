"""K217: broken builds of write.c / read.c must fail a unit case. Run at the repo root; restores the sources."""
import os, shutil, subprocess, sys, tempfile
W, R = 'src/client/write.c', 'src/client/read.c'
TAIL = '''    putid_drop_snapshot(ino, ci, gen, seq); /* first: a pull keeps a row an identity still owns */
    dcache_drop_locked(ino, ci, 1);         /* keeps it if a write() got in meanwhile */
    dcache_forget_images(ino, ci);
    efs_client_map_opened(ino);             /* the next read() asks for the row again */
'''
def lines(*order):
    l = TAIL.splitlines(True)
    return ''.join(l[i] for i in order)
CALL = 'if (!noted && !dead) /* K201'
UNLOCKED = '''            pthread_mutex_unlock(mu);
            pthread_mutex_unlock(io);
            efs_buf_free(copy, len);
            dcache_given_up_drop(ino, ci, drop_gen, drop_seq);
'''
K, P = 'k201_ordered_size', 'put_window_callers'
M = [
 ('no-drop', W, CALL, 'if (0 && !noted && !dead) /* K201', K + ' k38_stale_span_replay'),
 ('drop-with-lost-byte', W, CALL, 'if ((void)noted, !dead) /* K201', K),
 ('drop-dead-unit', W, CALL, 'if ((void)dead, !noted) /* K201', K),
 ('bump-before-drop', W, TAIL, lines(0, 2, 1, 3), K),
 ('open-before-identity', W, TAIL, lines(3, 0, 1, 2), K),
 ('invalidate-before-bump', W, '    __atomic_add_fetch(&g_dcache_discards, 1, __ATOMIC_RELEASE);\n    efs_rdcache_invalidate(ino, ci);\n',
  '    efs_rdcache_invalidate(ino, ci);\n    __atomic_add_fetch(&g_dcache_discards, 1, __ATOMIC_RELEASE);\n', K),
 ('unconditional-drop', W, 'dcache_drop_locked(ino, ci, 1);         /* keeps', 'dcache_drop_locked(ino, ci, 0);         /* keeps', K),
 ('stall-kept', W, '            e->stalled = 0;\n            wb_error_record_resolve(ino);\n        }\n        dcache_pin_release(e);',
  '        }\n        dcache_pin_release(e);', K),
 ('ignore-newer', W, 'int newer = e->object_gen != gen || e->object_seq != seq || e->dirty || efs_writer_state_owned(e->writer);',
  'int newer = 0;', K),
 ('no-mark', W, 'e->given_up_seq = seq;\n', '(void)0;\n', K),
 ('drop-while-flying', W, 'if (newer || e->snapshots) {', 'if (newer) {', K),
 ('mark-outlives-put', W, '    e->given_up_seq = 0;\n', '', K),
 ('release-any-object', W, 'return seq && seq == e->object_seq && e->object_gen;', 'return seq && e->object_gen;', K),
 ('release-no-object', W, 'return seq && seq == e->object_seq && e->object_gen;', 'return seq && seq == e->object_seq;', K),
 ('release-drops-nothing', W, '    if (drop)\n        dcache_given_up_drop(ino, ci, gen, seq);\n',
  '    (void)drop, (void)gen, (void)seq;\n', K),
 ('flush-drops-nothing', W, '            dcache_given_up_drop(ino, ci, drop_gen, drop_seq);\n',
  '            if (0) dcache_given_up_drop(ino, ci, drop_gen, drop_seq);\n', P),
 ('flush-drops-after-failure', W, 'dcache_snapshot_done_locked(held) && prc == EFS_OK;', 'dcache_snapshot_done_locked(held);', P),
 ('flush-drops-locked', W, UNLOCKED, UNLOCKED.split('\n', 2)[2].replace('drop_seq);\n',
  'drop_seq);\n            pthread_mutex_unlock(mu);\n            pthread_mutex_unlock(io);\n'), P),
 ('report-drop-no-bump', W, '    dcache_forget_images(ino, ci);\n    pthread_mutex_lock(dcache_mu(s));', '    efs_rdcache_invalidate(ino, ci);\n    pthread_mutex_lock(dcache_mu(s));', K),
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
