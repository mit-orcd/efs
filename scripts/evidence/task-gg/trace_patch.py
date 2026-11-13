#!/usr/bin/env python3
"""K106 round 6: patch a COPY of the source tree with trace lines (never committed as a build).
Usage: trace_patch.py <tree>   (a git-archive copy of the repository)
Every line is `TR <epoch ms> tid=<tid> ino=<ino> <event> ...` on stderr (the client log), CLOCK_REALTIME milliseconds so they line
up with ops.jsonl of tests/test_k106_halt_fsync_live.py. Events:
  put-begin / put-end ino chunk rc      efs_client_put_fragments_parallel (the PUT worker; sets the thread's ino)
  dial-start / dial-end node outcome    efs_client_conn_get: connect + declaration; outcome ok|refused|silent|fail, with duration
  dial-skip-down node until             efs_client_conn_get returned NULL because the member is marked down
  mark node reason until                every place a down mark is set (dial, waiter verdict, probe thread)
  k35 ...                               put_fragments_parallel_run: missing slot, resent, is_down, past deadline, failed[]
  degraded-record                       degraded_record
  put-win-expire ino                    put_win_wait gave up (dcache-flush-fail stage=put-window)
  report-run-begin / -end               report_dirty_ino_run (only_ino, sync)
  report-slot-wait / -timeout           an fsync waiting for the REPORT slot of its inode
  rpc-pick / rpc-recv type nid          rpc_send_recv_dual_once (REPORT and the rest): which member, when the receive returned
The 5-per-process cap on the declaration warning is lifted."""
import re, sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(rel, fn):
    p = root / rel
    s = p.read_text()
    s2 = fn(s)
    assert s2 != s, rel
    p.write_text(s2)


def rep(s, a, b, n=1):
    assert s.count(a) == n, (a, s.count(a))
    return s.replace(a, b)


MACRO = r'''
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
__attribute__((weak)) __thread unsigned long long tr_ino;
#define TR(fmt, ...) do { struct timespec tr_t; clock_gettime(CLOCK_REALTIME, &tr_t); \
    fprintf(stderr, "TR %lld tid=%ld ino=%llu " fmt "\n", (long long)tr_t.tv_sec * 1000 + tr_t.tv_nsec / 1000000, \
            (long)syscall(SYS_gettid), tr_ino, ##__VA_ARGS__); } while (0)
'''


def hdr(s):
    return rep(s, '#include <pthread.h>\n', '#include <pthread.h>\n#include <stdio.h>\n' + MACRO)


edit('src/client/client_internal.h', hdr)


def nc(s):
    s = rep(s, 'struct efs_conn *efs_client_conn_get(efs_node_id_t node_id)\n{',
            'struct efs_conn *efs_client_conn_get(efs_node_id_t node_id)\n{')
    s = rep(s, '''    if (g_client.node_down_until_ms[idx] > now) {
        node_probe_maybe_start(idx, now);''', '''    if (g_client.node_down_until_ms[idx] > now) {
        TR("dial-skip-down node=%u until=%+lld ms", (unsigned)node_id, (long long)(g_client.node_down_until_ms[idx] - now));
        node_probe_maybe_start(idx, now);''')
    s = rep(s, '            efs_client_rpc_set_deadline_ms((uint64_t)admission_end);\n            int fd = efs_connect_tcp(host, port);',
            '            efs_client_rpc_set_deadline_ms((uint64_t)admission_end);\n            int64_t dial_start = monotonic_ms();\n            TR("dial-start node=%u", (unsigned)node_id);\n            int fd = efs_connect_tcp(host, port);')
    s = rep(s, '            efs_client_rpc_set_deadline_ms(previous);\n            if (!nc) {\n                pthread_mutex_lock(&g_client.conn_lock[idx]);',
            '            efs_client_rpc_set_deadline_ms(previous);\n            TR("dial-end node=%u outcome=%s dur_ms=%lld", (unsigned)node_id,\n               nc ? "ok" : silent ? "silent" : fd < 0 ? "refused" : "fail", (long long)(monotonic_ms() - dial_start));\n            if (!nc) {\n                pthread_mutex_lock(&g_client.conn_lock[idx]);')
    s = rep(s, '__sync_fetch_and_add(&warned, 1) < 5', '__sync_fetch_and_add(&warned, 1) < 1000000')
    # marks: dial rule, counted failure, waiter verdict, probe thread
    if 'efs_client_op_silent_mark(node_id);' in s:   # the round 7 branch only, not devel
        s = rep(s, '                    efs_client_op_silent_mark(node_id); /* K106: this operation only */',
                '                    efs_client_op_silent_mark(node_id); /* K106: this operation only */\n                    TR("mark-op-silent node=%u", (unsigned)node_id);')
    s = rep(s, '''                        g_client.node_down_until_ms[idx] <= now)
                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;''', '''                        g_client.node_down_until_ms[idx] <= now) {
                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                        TR("mark node=%u reason=counted streak=%d until=+%d ms", (unsigned)node_id, g_client.node_fail_streak[idx], EFS_NODE_DOWN_MS);
                    }''')
    s = rep(s, '''                    g_client.node_fail_streak[idx] = EFS_NODE_DOWN_FAILS;
                    g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                    int n = pool_size();''', '''                    g_client.node_fail_streak[idx] = EFS_NODE_DOWN_FAILS;
                    g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                    TR("mark node=%u reason=waiter-verdict until=+%d ms", (unsigned)node_id, EFS_NODE_DOWN_MS);
                    int n = pool_size();''')
    s = rep(s, '        g_client.node_down_until_ms[p->idx] = monotonic_ms() + EFS_NODE_DOWN_MS;',
            '        g_client.node_down_until_ms[p->idx] = monotonic_ms() + EFS_NODE_DOWN_MS;\n        TR("mark idx=%d reason=probe-silent until=+%d ms", p->idx, EFS_NODE_DOWN_MS);')
    return s


edit('src/client/node_cache.c', nc)


def pw(s):
    return rep(s, '''        if (now >= end) {
            rc = EFS_ERR_BUSY;''', '''        if (now >= end) {
            TR("put-win-expire waited_ms=%llu", (unsigned long long)(now - (end - max_ms)));
            rc = EFS_ERR_BUSY;''')


edit('src/client/put_window.c', pw)


def wr(s):
    # PUT worker wrapper
    a = 'int efs_client_put_fragments_parallel(efs_ino_t ino, uint32_t chunk_index,'
    i = s.index(a)
    j = s.index('\n}\n', i) + 3
    body = s[i:j].replace('int efs_client_put_fragments_parallel(', 'static int put_fragments_parallel_inner(', 1)
    wrapper = '''int efs_client_put_fragments_parallel(efs_ino_t ino, uint32_t chunk_index,
                                      efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                                      const uint8_t *fragments[EFS_NUM_FRAGMENTS],
                                      uint32_t frag_len,
                                      const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_HASH_SIZE],
                                      uint32_t delta_off, uint32_t delta_len,
                                      struct efs_put_ticket *ticket)
{
    tr_ino = ino;
    TR("put-begin chunk=%u nodes=%u,%u,%u deadline_in=%lld", chunk_index, (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2],
       (long long)(efs_client_rpc_deadline_ms() ? (long long)efs_client_rpc_deadline_ms() - (long long)report_clock_ms() : -1));
    int rc = put_fragments_parallel_inner(ino, chunk_index, nodes, fragments, frag_len, checksums, delta_off, delta_len, ticket);
    TR("put-end chunk=%u rc=%d", chunk_index, rc);
    tr_ino = 0;
    return rc;
}
'''
    s = s[:i] + body + wrapper + s[j:]
    # K35 decision per loop iteration
    s = rep(s, '            int slot = __builtin_ctz(missing);\n            if (!resent &&',
            '            int slot = __builtin_ctz(missing);\n            TR("k35 missing=%x unreachable=%x resent=%d failed=%d,%d,%d is_down=%d past_deadline=%d", missing, *unreachable_mask, resent,\n               failed[0], failed[1], failed[2], efs_client_node_is_down(nodes[slot]), efs_client_rpc_past_deadline());\n            if (!resent &&')
    s = rep(s, '''                efs_client_node_reprobe(nodes[mi])) {
                reprobed = 1;''', '''                efs_client_node_reprobe(nodes[mi])) {
                TR("k35-reprobe-ok node=%u", (unsigned)nodes[mi]);
                reprobed = 1;''')
    s = rep(s, '''static int degraded_record(efs_ino_t ino, uint32_t chunk_index, uint64_t object,
                           const efs_node_id_t nodes[EFS_NUM_FRAGMENTS], uint32_t missing,
                           int failed)
{''', '''static int degraded_record(efs_ino_t ino, uint32_t chunk_index, uint64_t object,
                           const efs_node_id_t nodes[EFS_NUM_FRAGMENTS], uint32_t missing,
                           int failed)
{
    TR("degraded-record chunk=%u missing=%x failed=%d", chunk_index, missing, failed);''')
    s = rep(s, '''        fprintf(stderr, "dcache-flush-fail ino=%llu stage=put-window rc=%d\\n",
                (unsigned long long)ino, w);''', '''        tr_ino = ino;
        TR("flush-fail stage=put-window");
        fprintf(stderr, "dcache-flush-fail ino=%llu stage=put-window rc=%d\\n",
                (unsigned long long)ino, w);''')
    # round 8: every attempt of the fragment PUT, and every connection checkout inside it
    s = rep(s, '        rc = put_fragments_parallel_once(ticket, fragments, failed, acked, quota, seq, epoch, pos);\n',
            '        TR("put-attempt-begin attempt=%d", attempt);\n        rc = put_fragments_parallel_once(ticket, fragments, failed, acked, quota, seq, epoch, pos);\n'
            '        TR("put-attempt-end attempt=%d rc=%d failed=%d,%d,%d acked=%d,%d,%d quota=%d,%d,%d", attempt, rc, failed[0], failed[1], failed[2], acked[0], acked[1], acked[2], quota[0], quota[1], quota[2]);\n')
    s = rep(s, '        conns[i] = efs_client_conn_get(nodes[i]);\n',
            '        TR("checkout-begin node=%u", (unsigned)nodes[i]);\n        conns[i] = efs_client_conn_get(nodes[i]);\n        TR("checkout-end node=%u conn=%d", (unsigned)nodes[i], conns[i] != NULL);\n')
    # REPORT run wrapper and slot wait
    a = 'static int report_dirty_ino_run(efs_ino_t only_ino, int sync,\n                               uint64_t completion_deadline, int *resolved_stale)'
    i = s.index(a)
    j = s.index('\n}\n', i) + 3
    body = s[i:j].replace('static int report_dirty_ino_run(', 'static int report_dirty_ino_run_inner(', 1)
    wrapper = '''static int report_dirty_ino_run(efs_ino_t only_ino, int sync,
                               uint64_t completion_deadline, int *resolved_stale)
{
    unsigned long long was = tr_ino;
    tr_ino = only_ino;
    TR("report-run-begin sync=%d deadline_in=%lld", sync, (long long)(efs_client_rpc_deadline_ms() ? (long long)efs_client_rpc_deadline_ms() - (long long)report_clock_ms() : -1));
    int rc = report_dirty_ino_run_inner(only_ino, sync, completion_deadline, resolved_stale);
    TR("report-run-end rc=%d", rc);
    tr_ino = was;
    return rc;
}
'''
    s = s[:i] + body + wrapper + s[j:]
    s = rep(s, '        pthread_mutex_lock(&g_client.dirty_mu);\n        while ((only_ino && pub_has_locked(only_ino)) || pub_full_locked()) {\n',
            '        pthread_mutex_lock(&g_client.dirty_mu);\n        TR("report-slot-wait only_ino=%llu has=%d full=%d", (unsigned long long)only_ino, only_ino && pub_has_locked(only_ino), pub_full_locked());\n        while ((only_ino && pub_has_locked(only_ino)) || pub_full_locked()) {\n')
    s = rep(s, '                fprintf(stderr, "report-slot-timeout ino=%llu wait_ms=%llu\\n",', '                TR("report-slot-timeout");\n                fprintf(stderr, "report-slot-timeout ino=%llu wait_ms=%llu\\n",', 2)
    return s


edit('src/client/write.c', wr)


def pc(s):
    b = '            if (efs_client_node_is_down(nodes[i])) {\n                efs_client_conn_drop(nodes[i], conns[i]);\n                if (failed_out)'
    if b not in s:  # a tree without the poll-loop check (devel): nothing to trace
        return s + '\n'
    return rep(s, b, '            if (efs_client_node_is_down(nodes[i])) {\n                TR("pollcheck-down node=%u slot=%d", (unsigned)nodes[i], i);\n                efs_client_conn_drop(nodes[i], conns[i]);\n                if (failed_out)')


edit('src/client/write.c', pc)


def ir(s):
    k = s.index('static int rpc_send_recv_dual_once(')
    while s.index('{', k) > s.index(';', k):   # skip the prototype
        k = s.index('static int rpc_send_recv_dual_once(', k + 1)
    head, tail = s[:k], s[k:]

    def first(t, a, b):
        assert a in t, a
        return t.replace(a, b, 1)
    tail = first(tail, '''        unsigned long long t2 = prof ? rpc_prof_now_us() : 0;
        if (nid && nid <= 64)
            rpc_tl_sent |= 1ull << (nid - 1);''', '''        unsigned long long t2 = prof ? rpc_prof_now_us() : 0;
        TR("rpc-pick type=%u nid=%u attempt=%d", type, (unsigned)nid, attempt);
        if (nid && nid <= 64)
            rpc_tl_sent |= 1ull << (nid - 1);''')
    tail = first(tail, '''        int rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);
        unsigned long long t3 = prof ? rpc_prof_now_us() : 0;''', '''        int rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);
        unsigned long long t3 = prof ? rpc_prof_now_us() : 0;
        TR("rpc-recv type=%u nid=%u rc=%d", type, (unsigned)nid, rc);''')
    return head + tail


edit('src/client/inode_rpc.c', ir)


def ir2(s):
    # rpc_put_ticket: every exchange outcome (the second of three identical reply lines is rpc_put_ticket)
    a = 'int efs_client_rpc_put_ticket_batch('
    k = s.index('        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,bytes);free(payload);\n        if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;')
    s = s[:k] + '        TR("ticket-reply op=%d nid=%u rc=%d hint=%d", probe_only, (unsigned)nid, ((struct efs_msg_raft_mkfs_reply *)payload)->rc, ((struct efs_msg_raft_mkfs_reply *)payload)->leader_hint);\n' + s[k:]
    s = s.replace('        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,bytes);free(payload);\n        if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;',
                  '        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,bytes);free(payload);\n        if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;', 1)
    s = s.replace('        if(rpc_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes)) {\n            free(payload);',
                  '        TR("ticket-send op=%d nid=%u attempt=%u", probe_only, (unsigned)nid, attempt);\n        if(rpc_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes)) {\n            TR("ticket-exchange-lost op=%d nid=%u", probe_only, (unsigned)nid);\n            free(payload);', 1)
    return s


edit('src/client/inode_rpc.c', ir2)


def po(s):
    s = rep(s, '    uint64_t gen = 0;\n    int rc = file_generation(ino, &gen);',
            '    uint64_t gen = 0;\n    tr_ino = ino;\n    TR("admit-begin ci=%u", ci);\n    int rc = file_generation(ino, &gen);\n    TR("admit-gen rc=%d", rc);')
    s = rep(s, '        efs_client_put_settle_kick();\n        if (efs_client_rpc_past_deadline() || attempt >= 50) return EFS_ERR_BUSY;\n        usleep(20000);',
            '        TR("admit-ledger-busy attempt=%u", attempt);\n        efs_client_put_settle_kick();\n        if (efs_client_rpc_past_deadline() || attempt >= 50) return EFS_ERR_BUSY;\n        usleep(20000);')
    s = rep(s, '    rc = efs_client_session_admit(ticket_shard(out), &out->id);\n    if (rc == EFS_OK && admit_batched(out))\n        return EFS_OK;',
            '    TR("admit-session-begin");\n    rc = efs_client_session_admit(ticket_shard(out), &out->id);\n    TR("admit-session-end rc=%d", rc);\n    if (rc == EFS_OK) { TR("admit-batched-begin"); }\n    int batched = rc == EFS_OK && admit_batched(out);\n    if (rc == EFS_OK) { TR("admit-batched-end admitted=%d", batched); }\n    if (batched)\n        return EFS_OK;')
    s = rep(s, '        rc = efs_client_rpc_put_ticket(out, 0, &state);', '        TR("admit-single-begin attempt=%u", attempt);\n        rc = efs_client_rpc_put_ticket(out, 0, &state);\n        TR("admit-single-end rc=%d state=%u", rc, state);')
    s = rep(s, '            rc = efs_client_rpc_put_ticket_batch(batch, n, 0, &mask);', '            TR("admit-sender-begin n=%u", n);\n            rc = efs_client_rpc_put_ticket_batch(batch, n, 0, &mask);\n            TR("admit-sender-end n=%u rc=%d mask=%x", n, rc, mask);')
    s = rep(s, '            pthread_cond_wait(&g_admit.cv, &g_admit.mu);\n            continue;', '            TR("admit-wait-sender");\n            pthread_cond_wait(&g_admit.cv, &g_admit.mu);\n            continue;')
    return s


edit('src/client/put_ticket_owner.c', po)
print('patched', root)
