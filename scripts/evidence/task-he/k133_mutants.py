#!/usr/bin/env python3
"""K133 mutants (Task HE). Run from the root of a scratch COPY of the tree (it edits sources in place and restores them).
Each mutant breaks one new check; the named test must fail (nonzero). Prints KILLED / SURVIVED per mutant, exit 1 if any survives.
  python3 scripts/evidence/task-he/k133_mutants.py [live]    (`live` adds the 60 s daemon gate, needs FUSE)"""
import os, subprocess, sys
M = [  # (name, file, old, new, [test make target + run command])
 ('stream floor not enforced on PUT', 'src/server/put_fence.c', 'if(rc==EFS_OK && seq<=floor)rc=EFS_ERR_STALE;', '', ['test_put_seq_floor', 'test_put_orphan_server']),
 ('seal writes no certificate', 'src/server/put_fence.c', 'if(rc==EFS_OK && seq>old){\n        uint8_t b[PUT_STREAM_CERT_BYTES]', 'if(0){\n        uint8_t b[PUT_STREAM_CERT_BYTES]', ['test_put_seq_floor']),
 ('delete without the stream seal', 'src/server/put_orphan.c', 'rc = server_put_stream_seal(s, t.id.client_uuid, t.id.session_epoch,\n                                efs_kv_lane_shard(t.ino, t.ci % EFS_META_LANES), t.id.seq);', 'rc = EFS_OK;', ['test_put_orphan_server']),
 ('batch syncfs failure ignored', 'src/server/put_orphan.c', 'src != EFS_OK && i < n', '0 && i < n', ['test_put_orphan_server']),
 ('batch never synced', 'src/server/put_orphan.c', 'int src = server_gc_sync_roots(s);', 'int src = EFS_OK;', ['test_put_orphan_server']),
 ('a round runs no call inline', 'src/meta/put_orphan.c', 'if (!spawned[k])\n                member_call_run(&mc[k]);', 'if (0)\n                member_call_run(&mc[k]);', ['test_put_orphan']),
 ('a failed member call counts as deleted', 'src/meta/put_orphan.c', 'mc[k].crc == EFS_OK && mc[k].rc[j] == EFS_OK', 'mc[k].crc != EFS_OK || mc[k].rc[j] == EFS_OK', ['test_put_orphan']),
 ('PUT takes only the session guard (no stream floor)', 'src/server/put_fence.c',
  'int rc=server_put_stream_begin(s,ticket->id.client_uuid,ticket->id.session_epoch,\n        efs_kv_lane_shard(ticket->ino,ticket->ci%EFS_META_LANES),ticket->id.seq,guard);',
  'int rc=server_put_session_begin(s,ticket->id.client_uuid,ticket->id.session_epoch,guard);', ['test_put_upload_server']),
 ('PUT asks the floor of the wrong shard', 'src/server/put_fence.c',
  'efs_kv_lane_shard(ticket->ino,ticket->ci%EFS_META_LANES),ticket->id.seq,guard);', '0,ticket->id.seq,guard);', ['test_put_upload_server']),
 ('PUT drops the guard before the store', 'src/server/put_upload.c',
  '    if(rc!=EFS_OK)return rc;\n    pthread_mutex_lock(&s->lock);\n    struct efs_export *ex=server_export_acquire_or_create_locked(s,export_id);',
  '    if(rc!=EFS_OK)return rc;\n    server_put_session_end(&guard);\n    pthread_mutex_lock(&s->lock);\n    struct efs_export *ex=server_export_acquire_or_create_locked(s,export_id);', ['test_put_upload_server']),
 ('a failed seal still deletes', 'src/server/put_orphan.c',
  'efs_kv_lane_shard(t.ino, t.ci % EFS_META_LANES), t.id.seq);\n    if (rc != EFS_OK)\n        return rc;',
  'efs_kv_lane_shard(t.ino, t.ci % EFS_META_LANES), t.id.seq);\n    rc = EFS_OK;', ['test_put_orphan_server']),
 ('equal-or-lower seal answers OK without a durable certificate', 'src/server/put_fence.c',
  'if(rc==EFS_OK && seq<=old && sealed_durable(stripe,path,uuid,seq)){pthread_rwlock_unlock(mu);return EFS_OK;}',
  'if(rc==EFS_OK && seq<=old){pthread_rwlock_unlock(mu);return EFS_OK;}', ['test_put_seq_floor']),
 ('the floor may be lowered', 'src/server/put_fence.c', 'if(rc==EFS_OK && seq>old){\n        uint8_t b[PUT_STREAM_CERT_BYTES]', 'if(rc==EFS_OK && seq!=old){\n        uint8_t b[PUT_STREAM_CERT_BYTES]', ['test_put_seq_floor']),
 ('a refused ACK reruns the pass at once', 'src/server/raft_host.c', 'visited >= limit && crc == EFS_OK && collected', 'visited >= limit', ['tests/test_put_orphan_spin.py']),
 ('collector pass takes no work', 'src/server/raft_host.c', 'if (scan->n && __atomic_load_n(&h->gc_running, __ATOMIC_ACQUIRE))\n        crc = efs_put_orphan_collect', 'if (0)\n        crc = efs_put_orphan_collect', ['LIVE']),
]
live = len(sys.argv) > 1 and sys.argv[1] == 'live'
bad = 0
for name, f, old, new, tests in M:
    src = open(f).read()
    if old not in src:
        print(f'NOMATCH {name}: pattern not found in {f}'); bad += 1; continue
    open(f, 'w').write(src.replace(old, new, 1))
    try:
        for t in tests:
            if t == 'LIVE':
                if not live: print(f'SKIPPED {name} (needs `live`)'); continue
                subprocess.run(['make', '-j8', 'tests/faults/efsd'], check=True, capture_output=True)
                r = subprocess.run(['python3', 'tests/test_k133_orphan_bodies.py'], capture_output=True)
            elif t.endswith('.py'):
                r = subprocess.run(['python3', t], capture_output=True)
            else:
                subprocess.run(['rm', '-f', f'tests/{t}'])
                b = subprocess.run(['make', f'tests/{t}'], capture_output=True)
                if b.returncode:
                    print('BUILDFAIL', name, 'by', t, '(mutant does not compile: not a kill)'); bad += 1; continue
                r = subprocess.run([f'./tests/{t}'], capture_output=True)
            print(('KILLED  ' if r.returncode else 'SURVIVED'), name, 'by', t, flush=True)
            bad += r.returncode == 0
    finally:
        open(f, 'w').write(src)
        subprocess.run(['rm', '-f'] + [f'tests/{t}' for t in tests if t != 'LIVE' and not t.endswith('.py')])
sys.exit(1 if bad else 0)
