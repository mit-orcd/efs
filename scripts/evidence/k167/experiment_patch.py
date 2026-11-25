#!/usr/bin/env python3
"""K167 scratch experiments (never part of the product; the proposal on the K167 page is measured with these): patch a COPY of a
devel tree. usage: experiment_patch.py TREE [a] [b]   (default both)
 a: after the rename's victim pin, the victim's lease set is read again; a lease that arrived since the first read (the
    xput decision) refuses the attempt with STALE, and the client's retry reads again (server_raft_host_rename_at, raft_host.c);
 b: a truncate by path (no open descriptor) whose inode is gone returns ESTALE instead of ENOENT, so the kernel walks the path
    again (efs_fuse_truncate_run, namespace.c; open.c does the same for O_TRUNC). It needs the R2TR line of trace_patch.py."""
import sys

T = sys.argv[1]
which = set(sys.argv[2:]) or {'a', 'b'}


def sub(f, old, new):
    p = T + '/' + f
    s = open(p).read()
    assert s.count(old) == 1, (f, old, s.count(old))
    open(p, 'w').write(s.replace(old, new, 1))


if 'a' in which:
    sub('src/server/raft_host.c', '''            if (rc == EFS_OK && ug.plan->npins)
                rc = host_ug_pin(h, &ug, &hint);
            if (rc != EFS_OK) {''', '''            if (rc == EFS_OK && ug.plan->npins)
                rc = host_ug_pin(h, &ug, &hint);
            if (rc == EFS_OK && xist && !xdir && !xput && nrow.nlink <= 1) {
                int held2 = efs_lease_any(h->kv, nrow.ino, nrow.generation);
                if (held2) {
                    efs_telemetry_log(0, "R2RECHECK ino=%llu held=%d\\n", (unsigned long long)nrow.ino, held2);
                    rc = held2 < 0 ? held2 : EFS_ERR_STALE;
                }
            }
            if (rc != EFS_OK) {''')
if 'b' in which:
    sub('src/client/efs_fuse/namespace.c', '''errno=%d\\n", ({struct timespec ts_; clock_gettime(CLOCK_REALTIME,&ts_); (unsigned long long)ts_.tv_sec*1000000ULL+ts_.tv_nsec/1000;}), (unsigned long long)ino, rc, efs_rc_to_errno(rc));
    return efs_rc_to_errno(rc);''', '''errno=%d\\n", ({struct timespec ts_; clock_gettime(CLOCK_REALTIME,&ts_); (unsigned long long)ts_.tv_sec*1000000ULL+ts_.tv_nsec/1000;}), (unsigned long long)ino, rc, efs_rc_to_errno(rc));
    if (rc == EFS_ERR_NOT_FOUND && !(fi && fi->fh))
        return -ESTALE;
    return efs_rc_to_errno(rc);''')
print('patched', T, sorted(which))
