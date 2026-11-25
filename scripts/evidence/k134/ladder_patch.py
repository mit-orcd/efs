#!/usr/bin/env python3
"""K134 trace patch (measurement only, never part of the product): patch a COPY of a devel tree so that the client prints one
`R2LAD t=<us> type=<rpc type> status=<answer> attempt=<n> us=<pause us>` line to its mount log before each sleep of the
inode RPC retry ladder (src/client/inode_rpc.c, every site that calls rpc_writer_retry_pause after a BUSY, STALE or
route answer). type 63 = SETATTR (utimensat), 67 = REPORT_CHUNKS (the writer); status 5 = BUSY, 11 = STALE.
The member log also gets `R2MT utimens-refused busy|stale-mapped-to-busy` (host_regular_mtime: what the handler refused with,
before the K128 mapping of STALE to BUSY). usage: ladder_patch.py TREE   then `make -j16 all efsd tests/faults/efsd`; summary: ladder_summary.py MOUNT_LOG..."""
import sys

p = sys.argv[1] + '/src/client/inode_rpc.c'
s = open(p).read()
old = '''            unsigned long long sleep_us = rpc_prof_now_us() - sleep_start;
'''
new = old + '''            fprintf(stderr, "R2LAD t=%llu type=%u status=%d attempt=%d us=%llu\\n", ({struct timespec ts_; clock_gettime(CLOCK_REALTIME,&ts_); (unsigned long long)ts_.tv_sec*1000000ULL+ts_.tv_nsec/1000;}), (unsigned)type, (int)r->status, (int)attempt, sleep_us);
'''
assert 'R2LAD' not in s, 'already patched'
n = s.count(old)
assert n >= 1
open(p, 'w').write(s.replace(old, new))
print('sites', n)

p = sys.argv[1] + '/src/server/raft_host.c'
s = open(p).read()
old = '''    return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;
}

int server_raft_host_lane_bootstrap('''
assert s.count(old) == 1
new = '''    if (rc == EFS_ERR_STALE || rc == EFS_ERR_BUSY)
        efs_telemetry_log(0, "R2MT utimens-refused %s\\n", rc == EFS_ERR_STALE ? "stale-mapped-to-busy" : "busy");
    return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;
}

int server_raft_host_lane_bootstrap('''
open(p, 'w').write(s.replace(old, new, 1))
