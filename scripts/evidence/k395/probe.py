#!/usr/bin/env python3
"""Diagnostic lines for K387 and K395 (not for merge): probe.py TREE patches a scratch copy of the source in place.

Mount (k387probe): at each down mark, the member's held/busy/waiting connections and the age of its last accepted reply.
Members (k395probe): every 2 s each hosted group's role/leader/commit, why a hand-over was refused, failed
member-to-member forwards, and for BUSY inode replies the caller (addr2line -f -i -e efsd OFF).
Then: make all efsd efs-fuse efs-mgmt tests/faults/efsd, and run tests/test_k106_accept_starved.py six | all_starved.
The origin line in set_inode_rc prints a return address: build with CC="gcc -g" and resolve it with
addr2line -f -i -e tests/faults/efsd (at - 1). Keep passing copies' logs with K106_KEEP=1.
Written against devel dc4090580; an anchor that no longer matches fails the script."""
import sys,os
os.chdir(sys.argv[1])
def edit(p,a,b):
    s=open(p).read(); assert s.count(a)==1,(p,a[:70],s.count(a)); open(p,'w').write(s.replace(a,b))
p='src/client/node_cache.c'
edit(p,'#include <poll.h>\n','#include <poll.h>\n#include <stdint.h>\nstatic void k387probe(int idx, const char *why, int64_t now);\n')
edit(p,"static int node_mark_silent_locked(int idx, int64_t now, int *dials, int *waits)\n{",
'''static void k387probe(int idx, const char *why, int64_t now)
{
    int held = 0, busy = 0, waiting = 0, dead = 0, n = pool_size();
    for (int s = 0; s < n; s++) {
        if (!g_client.conn[idx][s]) continue;
        held++;
        busy += !!g_client.conn_busy[idx][s];
        waiting += g_client.conn_wait[idx][s] == 1;
        struct pollfd p = {.fd = g_client.conn[idx][s]->fd, .events = POLLIN};
        char c;
        if (!g_client.conn_busy[idx][s] && poll(&p, 1, 0) > 0 && recv(p.fd, &c, 1, MSG_PEEK | MSG_DONTWAIT) <= 0) dead++;
    }
    int64_t at = __atomic_load_n(&g_client.node_reply_ms[idx], __ATOMIC_RELAXED);
    fprintf(stderr, "k387probe: %s node=%u held=%d busy=%d waiting=%d idle_dead=%d reply_age_ms=%lld\\n", why,
            (unsigned)g_client.nodes[idx].id, held, busy, waiting, dead, at ? (long long)(now - at) : -1LL);
}

static int node_mark_silent_locked(int idx, int64_t now, int *dials, int *waits)
{''')
edit(p,"    int newly = g_client.node_down_until_ms[idx] <= now;\n","    int newly = g_client.node_down_until_ms[idx] <= now;\n    if (newly) k387probe(idx, \"mark-silent\", now);\n")
edit(p,"                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;\n                        /* K106: marked by silence",
 "                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;\n                        k387probe(idx, \"mark-streak-dial\", now);\n                        /* K106: marked by silence")
edit(p,"    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS)\n        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;\n",
 "    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS) {\n        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;\n        k387probe(idx, \"mark-streak-fail\", now);\n    }\n")
p='src/raft/raft.c'
edit(p,"    if (r->peer_starved_until[target] >= r->ticks)\n        return EFS_ERR_BUSY;",
 '''    {
        static uint64_t said;
        if (r->listener_starved && r->ticks - said > 40) {
            said = r->ticks;
            efs_telemetry_log(0, "k395probe: transfer group=%u to=%d peer_starved=%d acked=%d ack_age=%llu committed_term=%llu term=%llu match=%llu tail=%llu\\n",
                    r->group, target + 1, r->peer_starved_until[target] >= r->ticks, !!(r->peer_ack_bits & (1u << target)),
                    (unsigned long long)(r->ticks - r->peer_ack_tick[target]), (unsigned long long)committed_term,
                    (unsigned long long)r->current_term, (unsigned long long)r->match_index[target], (unsigned long long)tail);
        }
    }
    if (r->peer_starved_until[target] >= r->ticks)
        return EFS_ERR_BUSY;''')
p='src/server/raft_host.c'
edit(p,"        host_stop_leading(h, server_stop_requested());\n        host_pending_reads(h);",
'''        host_stop_leading(h, server_stop_requested());
        {
            static uint64_t said;
            if (now_us_() - said >= 2000000) {
                said = now_us_();
                for (unsigned i = 0; i < HOST_NGROUPS; i++) {
                    struct host_group *g = &h->g[i];
                    if (!g->hosted || !g->r) continue;
                    efs_telemetry_log(0, "k395probe: group=%u role=%d leader=%d term=%llu commit=%llu applied=%llu peers_known=%d starved=%d\\n",
                            g->group, efs_raft_role(g->r), efs_raft_leader(g->r) + 1, (unsigned long long)efs_raft_term(g->r),
                            (unsigned long long)efs_raft_commit(g->r), (unsigned long long)efs_raft_applied(g->r),
                            efs_raft_starved_peers_known(g->r), server_accept_starved());
                }
            }
        }
        host_pending_reads(h);''')
p='src/server/handler.c'
edit(p,"                    server_raft_host_report_receipted(recs, count, irecs, ino_count, flags,\n                                                      identity, publication, &r);\n            }",
'''                    server_raft_host_report_receipted(recs, count, irecs, ino_count, flags,
                                                      identity, publication, &r);
            }
            if (r.status) {
                static int said;
                if (__sync_fetch_and_add(&said, 1) % 20 == 0)
                    fprintf(stderr, "k395probe: REPORT status=%d flags=%u count=%u\\n", (int)r.status, flags, count);
            }''')
import re
p='src/server/raft_host.c'
s=open(p).read()
s,n=re.subn(r'(return |status = )EFS_INODE_RPC_BUSY;', r'\1k395busy(__LINE__);', s)
assert n>=6,n
i=s.index('static int host_inode_rpc_peer(')
s=s[:i]+'''static __attribute__((noinline)) int k395busy(int line)
{
    static int said;
    if (__sync_fetch_and_add(&said, 1) % 8 == 0) {
        Dl_info di;
        char *ra = __builtin_return_address(0);
        if (dladdr(ra, &di))
            fprintf(stderr, "k395probe: BUSY line=%d off=0x%lx n=%d\\n", line, (unsigned long)(ra - (char *)di.dli_fbase), said);
    }
    return EFS_INODE_RPC_BUSY;
}
'''+s[i:]
open(p,'w').write('#define _GNU_SOURCE\n#include <dlfcn.h>\n'+s)
edit(p,'cut_log:\n    if (w && w->cut)\n','cut_log:\n    {\n        static int said;\n        if (__sync_fetch_and_add(&said, 1) % 8 == 0)\n            fprintf(stderr, "k395probe: forward failed rpc=%u to=%d conn=%d n=%d\\n", req_type, rid + 1, pc != NULL, said);\n    }\n    if (w && w->cut)\n')

# origin of a BUSY inode reply: set_inode_rc's caller
p='src/server/raft_host.c'
s=open(p).read()
m=re.search(r'\nstatic [^\n]*set_inode_rc\([^)]*\)\s*\{\n',s); assert m,'set_inode_rc'
rc=re.search(r'set_inode_rc\(([^)]*)\)',m.group(0)).group(1).split(',')[1].split()[-1]
body=r"""    if (@RC@ == EFS_ERR_BUSY || @RC@ == EFS_ERR_AGAIN || @RC@ == EFS_ERR_NOLCK) {
        static int said;
        if (__sync_fetch_and_add(&said, 1) % 8 == 0)
            fprintf(stderr, "k395probe: origin rc=%d at=%p n=%d\n", (int)@RC@, __builtin_return_address(0), said);
    }
""".replace('@RC@',rc)
s=s[:m.start()]+'\nstatic __attribute__((noinline)) '+m.group(0)[len('\nstatic '):]+body+s[m.end():]
open(p,'w').write(s)
