#!/usr/bin/env python3
'''K128 stage timeline (measurement only, never part of the product): patch a COPY of the tree so that the client
(src/client/write.c, src/client/inode_rpc.c) and the server (src/server/raft_host.c) print one line per stage:
    K128T <t0_ns> <t1_ns> <tid> <name> <arg>        (CLOCK_MONOTONIC, the same clock as Python's time.monotonic_ns)
A stage is a function body (K128T_SCOPE: the line is printed when the function returns, on any path) or one wait
(K128T_WAITED). The names are listed in scripts/evidence/k128/stage_timeline.py. usage: stage_trace_patch.py TREE'''
import re, sys

DEFS = '''#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
static inline unsigned long long k128t_now(void){struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);return (unsigned long long)ts.tv_sec*1000000000ull+(unsigned long long)ts.tv_nsec;}
struct k128t_s{const char*n;long a;unsigned long long t0;};
static inline void k128t_end(struct k128t_s*s){fprintf(stderr,"K128T %llu %llu %ld %s %ld\\n",s->t0,k128t_now(),(long)syscall(SYS_gettid),s->n,s->a);}
#define K128T_SCOPE(n,a) struct k128t_s k128t_v __attribute__((cleanup(k128t_end),unused))={(n),(long)(a),k128t_now()}
#define K128T_WAITED(n,stmt) do{unsigned long long k128t_t=k128t_now();stmt;fprintf(stderr,"K128T %llu %llu %ld %s %d\\n",k128t_t,k128t_now(),(long)syscall(SYS_gettid),(n),__LINE__);}while(0)
#define K128T_EV(n,a) fprintf(stderr,"K128T %llu %llu %ld %s %ld\\n",k128t_now(),k128t_now(),(long)syscall(SYS_gettid),(n),(long)(a))
'''


class P:
    def __init__(self, path):
        self.path, self.s = path, open(path).read()
        i = self.s.index('#include "')
        self.s = self.s[:i] + DEFS + self.s[i:]

    def scope(self, header, name, arg='0', nth=1):
        """insert K128T_SCOPE after the opening brace of the function whose definition starts with `header`"""
        hits = [m.start() for m in re.finditer(re.escape(header), self.s)]
        defs = [h for h in hits if re.match(r'[^;{]*\)\s*\n?\{', self.s[h:h + 600])]
        assert len(defs) == 1, (header, len(defs))
        b = self.s.index('\n{\n', defs[0]) + 3
        self.s = self.s[:b] + f'    K128T_SCOPE({name}, {arg});\n' + self.s[b:]

    def rep(self, a, b, count=1, within=None):
        lo, hi = within or (0, len(self.s))
        seg = self.s[lo:hi]
        assert seg.count(a) == count, (a[:60], seg.count(a))
        self.s = self.s[:lo] + seg.replace(a, b) + self.s[hi:]

    def save(self):
        open(self.path, 'w').write(self.s)


root = sys.argv[1]
w = P(root + '/src/client/write.c')
w.scope('static int report_dirty_ino_run(', '"report_dirty_ino"')          # one fsync/close REPORT cycle of an inode
w.scope('static int dcache_flush_ino_pass(', '"dcache_flush_ino"')           # client flush of an inode's dirty chunks
w.scope('static int put_fragments_parallel_run(', '"put_fragments"')         # PUT of one chunk's fragments
w.scope('static int put_pool_run(', '"put_pool_run"')                        # a batch handed to the PUT pool
w.scope('static int unit_wait_idle(', '"unit_wait_idle"')
w.scope('int efs_client_report_admit(', '"report_admit"')
w.rep('pthread_cond_timedwait(&pub_cv, &g_client.dirty_mu, &until);',
      'K128T_WAITED("pub_cv_wait", pthread_cond_timedwait(&pub_cv, &g_client.dirty_mu, &until));', count=3)
w.rep('pthread_cond_timedwait(&g_put_sh[si].cv, &g_put_sh[si].mu, &until);',
      'K128T_WAITED("put_queue_wait", pthread_cond_timedwait(&g_put_sh[si].cv, &g_put_sh[si].mu, &until));')
w.rep('report_snapshot_lock(only_ino);', 'K128T_WAITED("snapshot_lock", report_snapshot_lock(only_ino));', count=w.s.count('report_snapshot_lock(only_ino);'))
w.save()

r = P(root + '/src/client/inode_rpc.c')
r.scope('static int rpc_send_recv_dual_once(', '(type == EFS_MSG_REPORT_CHUNKS ? "rpc_report" : "rpc_other")', 'type')
r.scope('static int rpc_writer_retry_pause(', '"pause"', 'attempt')
i = r.s.rindex('static int rpc_send_recv_dual_once(')
i = r.s.index('\n{\n', i)
j = r.s.index('\nstatic int rpc_send_recv_dual(', i)
r.rep('            conn = efs_client_conn_get(target);', '            K128T_WAITED("conn_get", conn = efs_client_conn_get(target));', within=(i, j))
r.rep('            conn = raft_dual_voter_conn(&nid, skip);', '            K128T_WAITED("conn_get", conn = raft_dual_voter_conn(&nid, skip));', within=(i, j))
i = r.s.rindex('static int rpc_send_recv_dual_once(')
i = r.s.index('\n{\n', i)
j = r.s.index('\nstatic int rpc_send_recv_dual(', i)
r.rep('        int rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);',
      '        int rc;\n        K128T_WAITED("recv", rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen));', within=(i, j))
r.save()

h = P(root + '/src/server/raft_host.c')
h.scope('void server_raft_host_report(', '"s_report"')
h.scope('static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)', '"s_read_index"', 'group')
h.scope('static int host_propose_wait(', '"s_propose_wait"', 'group')
h.scope('static int host_report_session_admit(', '"s_session_admit"')
h.scope('static int host_pub_unit_commit(', '"s_unit_commit"', 'u->ino')
h.scope('static int host_pub_batch_propose(', '"s_batch_propose"')
h.scope('static int host_pub_batch_wait(', '"s_batch_wait"')
h.rep('    host_pub_batch_reset(b);\n    return rc;\n', '    host_pub_batch_reset(b);\n    K128T_EV("s_unit_verdict", rc);\n    return rc;\n')
h.scope('static int host_txn_commit(', '"s_txn_commit"')
h.scope('static void host_pub_unit_abort(', '"s_unit_abort"')
h.scope('static int host_txn_batch_flush(', '"s_batch_flush"')
h.scope('static int host_wait_refs_each(', '"s_wait_refs"')
h.rep('    return rc != EFS_OK ? rc : verdict;\n}\n\n/* The REPORT\'s W77',
      '    K128T_EV("s_unit_verdict", rc != EFS_OK ? rc : verdict);\n    return rc != EFS_OK ? rc : verdict;\n}\n\n/* The REPORT\'s W77')
h.save()
print('patched', root)
