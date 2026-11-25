#!/usr/bin/env python3
"""K167 trace patch (measurement only, never part of the product): patch a COPY of a devel tree so that the client and the
member print one `R2*` or `R1REN` line per stage (CLOCK_REALTIME microseconds, `t=`), for the open / rename / close race
(scripts/evidence/k126/rename_open.py with K131_WRITE=1 K131_MODES=wronly) and for the truncate held by the K165 pin
(scripts/evidence/k165/held_pin_truncate.py). usage: trace_patch.py TREE   (then `make -j16 all efsd tests/faults/efsd`)
Lines: client mount log: R2OPEN/R2OPENEND (FUSE open, ino, rc), R2FIRST (first=1: this open takes the server lease),
R2MB (GETCHUNKS of the flush's merge base, rc), R2PIPE (the flush pipeline's steal, rc), R2GONE (dcache_retire_gone: rc and
ino), R2TR (truncate: flush rc, truncate rc, errno), R2ADM (put-ticket admit answer);
member log: R1REN begin/pin/done (rename with a victim: ino, rc), R2XPUT (the victim's lease-held read: held=0|1),
R2LEASE (a lease edge applied: flags 1 = OPEN, 2 = CLOSE, verdict), R2TL (truncate's inode read refused: rc).
Analysis: scripts/evidence/k167/analyze.py."""
import sys

T = sys.argv[1]
US = '({struct timespec ts_; clock_gettime(CLOCK_REALTIME,&ts_); (unsigned long long)ts_.tv_sec*1000000ULL+ts_.tv_nsec/1000;})'


def sub(f, old, new):
    p = T + '/' + f
    s = open(p).read()
    assert s.count(old) == 1, (f, old, s.count(old))
    open(p, 'w').write(s.replace(old, new, 1))


def head(f):  # the stdio and time declarations the logged files may lack
    p = T + '/' + f
    s = open(p).read()
    if not s.startswith('#include <stdio.h>'):
        open(p, 'w').write('#include <stdio.h>\n#include <time.h>\n' + s)


head('src/meta/session.c')
sub('src/client/efs_fuse/open.c', '''    efs_client_stage_pin((efs_ino_t)ino);
    int rc = efs_fuse_open_ino_run(ino, fi);
    efs_client_stage_unpin((efs_ino_t)ino);
    return rc;''', '''    efs_client_stage_pin((efs_ino_t)ino);
    fprintf(stderr, "R2OPEN t=%llu ino=%llu flags=%x\\n", ''' + US + ''', (unsigned long long)ino, fi?fi->flags:0);
    int rc = efs_fuse_open_ino_run(ino, fi);
    fprintf(stderr, "R2OPENEND t=%llu ino=%llu rc=%d\\n", ''' + US + ''', (unsigned long long)ino, rc);
    efs_client_stage_unpin((efs_ino_t)ino);
    return rc;''')
sub('src/client/efs_fuse/open.c', '''    int first = efs_open_note(ino);
    rc = first < 0 ? first : EFS_OK;''', '''    int first = efs_open_note(ino);
    fprintf(stderr, "R2FIRST t=%llu ino=%llu first=%d\\n", ''' + US + ''', (unsigned long long)ino, first);
    rc = first < 0 ? first : EFS_OK;''')
sub('src/client/inode_rpc.c', '''            if(!probe_only && reply.salt!=EFS_PUT_TICKET_ADMITTED)return EFS_ERR_STALE;''',
    '''            if(!probe_only && reply.salt!=EFS_PUT_TICKET_ADMITTED){fprintf(stderr,"R2ADM t=%llu ino=%llu ok-salt=%u -> STALE\\n",''' + US + ''',(unsigned long long)ticket[0].ino,(unsigned)reply.salt);return EFS_ERR_STALE;}''')
sub('src/client/inode_rpc.c', '''            if(reply.rc==EFS_ERR_FENCED)efs_client_session_fence(reply.rc);
            return reply.rc;
        }
        if(rpc_writer_retry_pause(attempt)!=EFS_OK)return EFS_ERR_BUSY;
    }
    return EFS_ERR_BUSY;
}''', '''            if(reply.rc==EFS_ERR_FENCED)efs_client_session_fence(reply.rc);
            fprintf(stderr,"R2ADM t=%llu ino=%llu probe=%d rc=%d\\n",''' + US + ''',(unsigned long long)ticket[0].ino,probe_only,reply.rc);
            return reply.rc;
        }
        if(rpc_writer_retry_pause(attempt)!=EFS_OK)return EFS_ERR_BUSY;
    }
    return EFS_ERR_BUSY;
}''')
sub('src/client/write.c', '''    int rc = efs_client_pull_chunks_range_absent(ino, ci, ci + 1, &absent);
    if (rc != EFS_OK)
        return rc;
    if (absent & 1) {''', '''    int rc = efs_client_pull_chunks_range_absent(ino, ci, ci + 1, &absent);
    if (rc != EFS_OK)
        fprintf(stderr, "R2MB t=%llu ino=%llu ci=%u pull_chunks rc=%d\\n", ''' + US + ''', (unsigned long long)ino, ci, rc);
    if (rc != EFS_OK)
        return rc;
    if (absent & 1) {''')
sub('src/client/write.c', '''        if (st < 0 && dcache_retire_gone(ino, ci, st))
            continue;
        if (st < 0)
            pipe.rc = st;''', '''        if (st < 0) fprintf(stderr, "R2PIPE t=%llu ino=%llu ci=%u steal rc=%d\\n", ''' + US + ''', (unsigned long long)ino, ci, st);
        if (st < 0 && dcache_retire_gone(ino, ci, st))
            continue;
        if (st < 0)
            pipe.rc = st;''')
sub('src/client/write.c', '''    fprintf(stderr, "dcache-inode-gone ino=%llu ci=%u: removed on the server; its "''',
    '''    fprintf(stderr, "R2GONE t=%llu ino=%llu rc=%d\\n", ''' + US + ''', (unsigned long long)ino, rc);
    fprintf(stderr, "dcache-inode-gone ino=%llu ci=%u: removed on the server; its "''')
sub('src/client/efs_fuse/namespace.c', '''    int rc = efs_dcache_flush_ino((efs_ino_t)ino);
    if (rc == EFS_OK)
        rc = efs_client_truncate((efs_ino_t)ino, (uint64_t)size);
    return efs_rc_to_errno(rc);''', '''    int rc = efs_dcache_flush_ino((efs_ino_t)ino);
    fprintf(stderr, "R2TR t=%llu ino=%llu flush rc=%d\\n", ''' + US + ''', (unsigned long long)ino, rc);
    if (rc == EFS_OK)
        rc = efs_client_truncate((efs_ino_t)ino, (uint64_t)size);
    fprintf(stderr, "R2TR t=%llu ino=%llu truncate rc=%d errno=%d\\n", ''' + US + ''', (unsigned long long)ino, rc, efs_rc_to_errno(rc));
    return efs_rc_to_errno(rc);''')
sub('src/meta/session.c', '''    uint8_t close_key[EFS_KV_KEY_MAX],close_value[EFS_CLOSE_STEP_VALUE];
    uint32_t close_len=0;
    if(deferred && verdict==EFS_OK) {''', '''    fprintf(stderr,"R2LEASE t=%llu ino=%llu flags=%u verdict=%d\\n",''' + US + ''',(unsigned long long)ino,(unsigned)flags,verdict);
    uint8_t close_key[EFS_KV_KEY_MAX],close_value[EFS_CLOSE_STEP_VALUE];
    uint32_t close_len=0;
    if(deferred && verdict==EFS_OK) {''')
sub('src/server/raft_host.c', '''            int held = efs_lease_any(h->kv, nrow.ino, nrow.generation);
            if (held < 0)
                rc = held;
            else if (held)
                xput = 1;''', '''            int held = efs_lease_any(h->kv, nrow.ino, nrow.generation);
            efs_telemetry_log(0, "R2XPUT t=%llu ino=%llu held=%d\\n", ''' + US + ''', (unsigned long long)nrow.ino, held);
            if (held < 0)
                rc = held;
            else if (held)
                xput = 1;''')
sub('src/server/raft_host.c', '''            rc = host_ug_pin_victim(h, &ug, &t, &parts, k_nino, kn, xput ? &nd : NULL, &hint);''',
    '''            efs_telemetry_log(0, "R1REN begin t=%llu ino=%llu\\n", ''' + US + ''', (unsigned long long)ug.ino);
            rc = host_ug_pin_victim(h, &ug, &t, &parts, k_nino, kn, xput ? &nd : NULL, &hint);
            efs_telemetry_log(0, "R1REN pin t=%llu ino=%llu rc=%d\\n", ''' + US + ''', (unsigned long long)ug.ino, rc);''')
sub('src/server/raft_host.c', '''rename_done:
    host_ug_free(&ug);''', '''rename_done:
    if (ug.on) efs_telemetry_log(0, "R1REN done t=%llu ino=%llu rc=%d\\n", ''' + US + ''', (unsigned long long)ug.ino, rc);
    host_ug_free(&ug);''')
sub('src/server/raft_host.c', '''        if (rc == EFS_OK)
            rc = efs_meta_apply_get_inode_tx(h->kv, ino, host_txn_coord, h, &row);
        if (rc == EFS_OK && !S_ISREG(row.mode))
            rc = EFS_ERR_INVAL;''', '''        if (rc == EFS_OK)
            rc = efs_meta_apply_get_inode_tx(h->kv, ino, host_txn_coord, h, &row);
        if (rc != EFS_OK) efs_telemetry_log(0, "R2TL t=%llu attempt=%d ino=%llu get_inode_tx rc=%d\\n", ''' + US + ''', attempt, (unsigned long long)ino, rc);
        if (rc == EFS_OK && !S_ISREG(row.mode))
            rc = EFS_ERR_INVAL;''')
print('patched', T)
