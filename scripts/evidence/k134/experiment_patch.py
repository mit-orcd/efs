#!/usr/bin/env python3
"""K134 scratch experiment (never part of the product; the proposal on the K134 page is measured with it): patch a COPY of a
devel tree so that the utimens handler (host_regular_mtime, src/server/raft_host.c) runs its whole attempt once more at once
when the first one was refused BUSY and no exclusive intent can be seen any more (efs_report_blocked on the inode row and
its lanes); when one still stands, it waits for the next apply of the group that holds it, as the K165 REPORT wait does,
bounded by one read grant (HOST_READ_TRIES x HOST_TICK_US). No sleep is added. The wait branch never ran in the measured
runs (every refusal was a STALE mapped to BUSY, no intent stood at the second look): the measured effect is the one rerun.
usage: experiment_patch.py TREE"""
import sys

p = sys.argv[1] + '/src/server/raft_host.c'
s = open(p).read()
old = '''static int host_regular_mtime(struct efs_raft_host *h, efs_ino_t ino,
                               const struct efs_meta_utimens *u,
                               const struct efs_opid_req *q, int *hint)
{'''
assert s.count(old) == 1
new = '''static int host_regular_mtime_once(struct efs_raft_host *h, efs_ino_t ino,
                               const struct efs_meta_utimens *u,
                               const struct efs_opid_req *q, int *hint);
static int host_regular_mtime(struct efs_raft_host *h, efs_ino_t ino,
                               const struct efs_meta_utimens *u,
                               const struct efs_opid_req *q, int *hint)
{
    uint64_t end = now_us_() + (uint64_t)HOST_READ_TRIES * HOST_TICK_US;
    int rc, once_rerun = 0;
    for (;;) {
        rc = host_regular_mtime_once(h, ino, u, q, hint);
        if (rc != EFS_ERR_BUSY || now_us_() >= end)
            return rc;
        int g = -1;
        for (uint32_t ci = 0; ci < EFS_META_LANES && g < 0; ci++) {
            int b = efs_report_blocked(h->kv, ino, ci);
            if (b == 1)
                g = efs_raft_shard_group(efs_kv_inode_shard(ino));
            else if (b == 2)
                g = efs_raft_shard_group(efs_kv_lane_shard(ino, (uint8_t)ci));
        }
        if (g < 0) {
            if (once_rerun)
                return rc; /* still BUSY after one immediate rerun: the client's ladder */
            once_rerun = 1; /* the intent ended between the refusal and this look: one immediate rerun, no wait */
            continue;
        }
        struct host_view v;
        host_view_get(&h->gv, (uint8_t)g, &v);
        if (!v.has || host_wait_applied(h, (uint8_t)g, v.applied + 1, hint) != EFS_OK)
            return rc;
    }
}

static int host_regular_mtime_once(struct efs_raft_host *h, efs_ino_t ino,
                               const struct efs_meta_utimens *u,
                               const struct efs_opid_req *q, int *hint)
{'''
open(p, 'w').write(s.replace(old, new, 1))
print('patched', sys.argv[1])
