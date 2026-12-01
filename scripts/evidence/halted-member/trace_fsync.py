#!/usr/bin/env python3
"""python3 trace_fsync.py <tree>: add timing lines to a COPY of a tree, to name the waits inside one fsync().

Evidence runs only; never for a commit to src/. Run scripts/evidence/k205/trace_forward.py on the same copy too and set
EFS_K205_ALL_FORWARD=1 for the member-to-member exchanges. Lines (ms = the step's duration; the log stamps its end):
  mount:  k204 admit ci= nodes= rc= ms=          one PUT ticket admission
          k204 put-try ci= try= nodes= rc= acked= failed= ms=   one attempt at the fragments (bit masks by slot)
          k204 rpc type= nid= rc= ms=            one request/reply exchange of 50 ms or more
          k204 commit nid= rc= ms=               one member's DATA_COMMIT of 50 ms or more
  member: k204 submit group= cmd= sub= rc= hint= ms=   a submitted command: sessions, PUT tickets, or 500 ms or more
          k204 put-upload fi= rc= ms=            one fragment upload
          k204 pick group= missed= marked= remembered= skip= best=   one choice of a member to forward to (raft ids)
          k204 hb-miss node= streak=             a heartbeat round that this member's probe of `node` failed
          k204 dial port= ok= ms= caller_dl= armed=   a pooled peer dial (connect and hello) that failed or took 50 ms or
                                                  more; caller_dl=1: the caller had a deadline, armed=1: a mark can cut it
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def edit(rel, old, new):
    p = tree / rel
    text = p.read_text()
    assert text.count(old) == 1, (rel, old)
    p.write_text(text.replace(old, new))


W = 'src/client/write.c'
edit(W, '        rc = efs_client_put_admit(ino, chunk_index, nodes, checksums, frag_len,\n'
        '                                  delta_off, delta_len, ticket);\n',
     '        uint64_t k204_t = report_clock_ms();\n'
     '        rc = efs_client_put_admit(ino, chunk_index, nodes, checksums, frag_len,\n'
     '                                  delta_off, delta_len, ticket);\n'
     '        fprintf(stderr, "k204 admit ci=%u nodes=%u,%u,%u rc=%d ms=%llu\\n", chunk_index, (unsigned)nodes[0],\n'
     '                (unsigned)nodes[1], (unsigned)nodes[2], rc, (unsigned long long)(report_clock_ms() - k204_t));\n')
edit(W, '        rc = put_fragments_parallel_once(ticket, fragments, failed, acked, quota, seq, epoch, pos);\n',
     '        uint64_t k204_t = report_clock_ms();\n'
     '        rc = put_fragments_parallel_once(ticket, fragments, failed, acked, quota, seq, epoch, pos);\n'
     '        fprintf(stderr, "k204 put-try ci=%u try=%d nodes=%u,%u,%u rc=%d acked=%d%d%d failed=%d%d%d ms=%llu\\n",\n'
     '                chunk_index, attempt, (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2], rc, acked[0],\n'
     '                acked[1], acked[2], failed[0], failed[1], failed[2],\n'
     '                (unsigned long long)(report_clock_ms() - k204_t));\n')
D = 'src/client/data_commit.c'
edit(D, '    efs_client_rpc_set_deadline_ms(j->deadline);\n    j->rc = EFS_ERR_NET;\n',
     '    efs_client_rpc_set_deadline_ms(j->deadline);\n    j->rc = EFS_ERR_NET;\n'
     '    uint64_t k204_t = efs_wait_now_ms();\n')
edit(D, '    efs_client_rpc_set_deadline_ms(saved);\n    pthread_mutex_lock(&j->group->mu);\n',
     '    efs_client_rpc_set_deadline_ms(saved);\n'
     '    if (efs_wait_now_ms() - k204_t >= 50)\n'
     '        fprintf(stderr, "k204 commit nid=%u rc=%d ms=%llu\\n", (unsigned)j->node, j->rc,\n'
     '                (unsigned long long)(efs_wait_now_ms() - k204_t));\n'
     '    pthread_mutex_lock(&j->group->mu);\n')
R = 'src/client/inode_rpc.c'
# The one-voter exchange (timed from before the send) and the two-voter one, which carries submits (from the send).
LINE = ('            fprintf(stderr, "k204 rpc type=%u nid=%u rc=%d ms=%llu\\n", type, nid, rc,\n'
        '                    (rpc_prof_now_us() - {0}) / 1000);\n')
edit(R, '        efs_metric_end(&wait_metric);\n        if (fault_ms > 0)\n',
     '        efs_metric_end(&wait_metric);\n        if (rpc_prof_now_us() - k204_t >= 50000)\n' +
     LINE.replace('{0}', 'k204_t') + '        if (fault_ms > 0)\n')
edit(R, '        struct efs_metric_scope send_metric = efs_metric_begin(EM_RPC_SEND);\n'
        '        int metric_send_rc = conn ? efs_conn_send_msg(conn, type, req, req_len) : -1;\n',
     '        unsigned long long k204_t = rpc_prof_now_us();\n'
     '        struct efs_metric_scope send_metric = efs_metric_begin(EM_RPC_SEND);\n'
     '        int metric_send_rc = conn ? efs_conn_send_msg(conn, type, req, req_len) : -1;\n')
# The first reply after the two-voter exchange's t_recv: the same two lines appear in other exchanges too.
p = tree / R
head, mark, tail = p.read_text().partition('        unsigned long long t_recv = rpc_prof_now_us();\n')
old = '        unsigned long long t3 = prof ? rpc_prof_now_us() : 0;\n'
assert mark and old in tail
new = '        if (rpc_prof_now_us() - t_recv >= 50000)\n' + LINE.replace('{0}', 't_recv') + old
p.write_text(head + mark + tail.replace(old, new, 1))
H = 'src/server/raft_host.c'
edit(H, 'void server_raft_host_submit(const uint8_t *payload, uint32_t plen,\n'
        '                             struct efs_msg_raft_mkfs_reply *out)\n{\n',
     'static void k204_submit(const uint8_t *payload, uint32_t plen,\n'
     '                        struct efs_msg_raft_mkfs_reply *out)\n{\n')
with open(tree / H, 'a') as f:
    f.write('''
void server_raft_host_submit(const uint8_t *payload, uint32_t plen,
                             struct efs_msg_raft_mkfs_reply *out)
{
    uint64_t t0 = now_us_();
    k204_submit(payload, plen, out);
    unsigned cmd = plen > 1 ? payload[1] : 0, sub = plen > 2 ? payload[2] : 0;
    unsigned long long ms = (unsigned long long)((now_us_() - t0) / 1000ull);
    if (cmd == 9 || cmd == 39 || cmd == 40 || ms >= 500)
        efs_telemetry_log(0, "k204 submit group=%u cmd=%u sub=%u rc=%d hint=%d ms=%llu\\n", plen ? payload[0] : 0,
                          cmd, sub, out->rc, out->leader_hint, ms);
}
''')
edit('src/server/peer_pool.c', '            struct efs_conn *nc = peer_connect(h, pt, ar);\n',
     '            uint64_t k204_t = peer_now_ms();\n'
     '            struct efs_conn *nc = peer_connect(h, pt, ar);\n'
     '            if (!nc || peer_now_ms() - k204_t >= 50)\n'
     '                efs_telemetry_log(0, "k204 dial port=%u ok=%d ms=%llu caller_dl=%d armed=%d\\n", pt, nc != NULL,\n'
     '                                  (unsigned long long)(peer_now_ms() - k204_t), caller_dl != 0, ar != NULL);\n')
PICK = ('static int {0}(struct efs_raft_host *h, const uint8_t *groups, int ng,\n'
        '                          int skip)\n{{\n')
edit(H, PICK.format('host_pick_peer'), PICK.format('k204_pick'))
edit(H, '    return best;\n}\n\n/* K168: what this member knows',
     '    return best;\n}\n\n' + PICK.format('host_pick_peer') +
     '    uint32_t mi, ma;\n'
     '    host_peers_get(&h->gv, &mi, &ma);\n'
     '    int old = __atomic_load_n(&g_fwd_leader[groups[0] >> 1], __ATOMIC_RELAXED);\n'
     '    int r = k204_pick(h, groups, ng, skip);\n'
     '    efs_telemetry_log(0, "k204 pick group=%u missed=%x marked=%x remembered=%d skip=%d best=%d\\n", groups[0], mi,\n'
     '                      ma, old, skip, r);\n'
     '    return r;\n}\n\n/* K168: what this member knows')
edit('src/server/cluster.c', '            if (hp->streak < 1000)\n                hp->streak++;\n',
     '            if (hp->streak < 1000)\n                hp->streak++;\n'
     '            efs_telemetry_log(0, "k204 hb-miss node=%u streak=%u\\n", probe[k].id, hp->streak);\n')
P = 'src/server/put_upload.c'
edit(P, '    int rc=put_upload(s,body,bytes,path_used);\n',
     '    struct timespec k204_a,k204_b;clock_gettime(CLOCK_MONOTONIC,&k204_a);\n'
     '    int rc=put_upload(s,body,bytes,path_used);\n'
     '    clock_gettime(CLOCK_MONOTONIC,&k204_b);\n'
     '    efs_telemetry_log(0,"k204 put-upload fi=%u rc=%d ms=%lld\\n",\n'
     '            bytes>=EFS_PUT_UPLOAD_HEADER_LEN?efs_put_upload_rd32(body+4):0u,rc,\n'
     '            (long long)(k204_b.tv_sec-k204_a.tv_sec)*1000+(k204_b.tv_nsec-k204_a.tv_nsec)/1000000);\n')
