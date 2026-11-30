#!/usr/bin/env python3
"""python3 trace_forward.py <tree>: add the K205 diagnostic line to a copy of the tree's src/server/raft_host.c.

Evidence runs only; not for a commit to src/ (the unit tests that slice these two functions do not stub it).
  raft-host: forward-slow cmd=  sub=  group= to= ms= rc= reply= leader_sent= leader_now= resend=
      one forwarded raft command that took 1 s or more, or ended not OK. cmd and sub are the command's first two bytes (cmd 0 = empty,
      a ReadIndex; for cmd 88, TXN_BATCH, sub is 5 PREPARE, 7 RESOLVE, 8 DROP); to/leader_* are raft ids (member N is raft id N-1, -1 none); rc is the transport result,
      reply the receiver's; resend=1 when host_remote_cmd_impl picks a member and sends again. kinds is "-" unless the
      command is a PREPARE (plain, or a batch of them): then one "<prepare kind>/<KV key kind>" per member, in order
      (prepare kind: include/efs/txn.h EFS_TXN_*; key kind: include/efs/kv_key.h EFS_KV_KIND_*).
  raft-host: forward-prepare group= to= ms= rc= reply= kinds=
      only with EFS_K205_ALL_PREPARE set in the daemon's environment: every forwarded PREPARE exchange, slow or not.
  raft-host: forward-any cmd=  sub=  group= to= ms= rc= reply= kinds=   /   forward-any rpc= to= ms= rc=
      only with EFS_K205_ALL_FORWARD set: every forwarded command exchange (cmd 0 left out) and inode RPC.
  raft-host: forward-slow rpc=  to= ms= rc=
      one forwarded inode RPC (host_inode_rpc_peer) that took 1 s or more.
  raft-host: forward-mark-end cmd=  sub=  group= asks= refused= ms= rc=
      a re-sent command that a down mark cut, when it ends: asks counts exchanges, refused those refused before any
      byte by a mark that arrived while the connection was being got (these print no forward-slow line).
  raft-host: truncate-end ino= rc= ms=
      a shrinking or growing truncate handler that ended not OK, or after 1 s or more. get/capture/pin/propose count the
      attempts that ended not OK at that step (row read, pin capture, pin PREPARE, entry).
  raft-host: truncate-pending shard= tx= pin_only= parts= coord= decision= drc= age=
      on a truncate that ended not OK, at most once per 5 s per member: every pending transaction record this member holds
      (decision as this member reads it: 0 none, 1 COMMIT, 2 ABORT).
  raft-host: dec-page shard= visited= live= from_start= complete=
      one page of the decision sweep that did not reach the end of the shard's decision keys.
"""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/server/raft_host.c'
text = path.read_text()


def replace_once(old, new):
    global text
    assert text.count(old) == 1, old
    text = text.replace(old, new)


replace_once('''        rc = host_rpc_submit(h, rid, group, cmd, clen, rep, io_ms);
        if (rc != EFS_OK) {
''', '''        int led = host_local_leader(h, group);
        uint64_t t0 = now_us_();
        rc = host_rpc_submit(h, rid, group, cmd, clen, rep, io_ms);
        uint64_t us = now_us_() - t0;
        char k205_k[EFS_MD_TXN_BATCH_MAX * 8];
        int refused = rc != EFS_OK && us < 1000ull && host_submit_fwd && host_submit_fwd->lw.cut == HOST_CUT_MARK;
        k205_asks++;
        k205_refused += refused;
        if (getenv("EFS_K205_ALL_PREPARE") && k205_kinds(cmd, clen, k205_k, sizeof(k205_k))[0] != '-')
            efs_telemetry_log(0, "raft-host: forward-prepare group=%u to=%d ms=%llu rc=%d reply=%d kinds=%s\\n", group, rid,
                    (unsigned long long)(us / 1000ull), rc, rc == EFS_OK ? rep->rc : 0, k205_k);
        if (getenv("EFS_K205_ALL_FORWARD") && clen && cmd[0])
            efs_telemetry_log(0, "raft-host: forward-any cmd=%u sub=%u group=%u to=%d ms=%llu rc=%d reply=%d kinds=%s\\n",
                    cmd[0], clen > 1 ? cmd[1] : 0u, group, rid, (unsigned long long)(us / 1000ull), rc,
                    rc == EFS_OK ? rep->rc : 0, k205_kinds(cmd, clen, k205_k, sizeof(k205_k)));
        if (!refused && (us >= 1000000ull || rc != EFS_OK || rep->rc != EFS_OK))
            efs_telemetry_log(0,
                    "raft-host: forward-slow cmd=%u sub=%u group=%u to=%d ms=%llu rc=%d reply=%d leader_sent=%d leader_now=%d resend=%d kinds=%s\\n",
                    clen ? cmd[0] : 0u, clen > 1 ? cmd[1] : 0u, group, rid, (unsigned long long)(us / 1000ull), rc,
                    rc == EFS_OK ? rep->rc : 0, led, host_local_leader(h, group),
                    (rc != EFS_OK || rep->rc == EFS_ERR_NOT_PRIMARY) && !host_past_deadline(&end),
                    k205_kinds(cmd, clen, k205_k, sizeof(k205_k)));
        if (rc != EFS_OK) {
''')
replace_once('''    if (efs_conn_send_msg(pc, req_type, req, reqlen) != 0 ||
        efs_conn_recv_msg(pc, &rtype, &reply, &rlen) != 0) {
''', '''    uint64_t t0 = now_us_();
    int io = efs_conn_send_msg(pc, req_type, req, reqlen) != 0 ||
             efs_conn_recv_msg(pc, &rtype, &reply, &rlen) != 0;
    uint64_t us = now_us_() - t0;
    if (getenv("EFS_K205_ALL_FORWARD"))
        efs_telemetry_log(0, "raft-host: forward-any rpc=%u to=%d ms=%llu rc=%d\\n",
                req_type, rid, (unsigned long long)(us / 1000ull), -io);
    if (us >= 1000000ull)
        efs_telemetry_log(0, "raft-host: forward-slow rpc=%u to=%d ms=%llu rc=%d\\n",
                req_type, rid, (unsigned long long)(us / 1000ull), -io);
    if (io) {
''')
replace_once('''    free(plan);
    if (rc != EFS_OK)
        APPLY_LOG("raft-host: truncate not applied ino=%llu rc=%d\\n",
                  (unsigned long long)ino, rc);
''', '''    free(plan);
    if (rc != EFS_OK || now_us_() - k205_t0 >= 1000000ull)
        efs_telemetry_log(0, "raft-host: truncate-end ino=%llu rc=%d ms=%llu get=%u capture=%u pin=%u propose=%u\\n",
                  (unsigned long long)ino, rc, (unsigned long long)((now_us_() - k205_t0) / 1000ull),
                  k205_n[0], k205_n[1], k205_n[2], k205_n[3]);
    if (rc != EFS_OK)
        k205_pending(h);
''')
replace_once('''    for (int attempt = 0; attempt < HOST_TRUNC_LAZY_TRIES; attempt++) {
''', '''    uint64_t k205_t0 = now_us_();
    unsigned k205_n[4] = {0};
    for (int attempt = 0; attempt < HOST_TRUNC_LAZY_TRIES; attempt++) {
''')
replace_once('''        if (captured && (rc == EFS_ERR_BUSY || rc == EFS_ERR_STALE))
            continue;''', '''        if (rc != EFS_OK)
            k205_n[captured ? 1 : 0]++;
        if (captured && (rc == EFS_ERR_BUSY || rc == EFS_ERR_STALE))
            continue;''')
replace_once('''                continue; /* a pin was refused''', '''                k205_n[2]++;
                continue; /* a pin was refused''')
replace_once('''efs_kv_inode_shard(ino), decided);
        }
        if (rc != EFS_ERR_STALE && rc != EFS_ERR_BUSY)''', '''efs_kv_inode_shard(ino), decided);
        }
        if (rc != EFS_OK)
            k205_n[3]++;
        if (rc != EFS_ERR_STALE && rc != EFS_ERR_BUSY)''')
replace_once('''static void host_truncate_lazy(efs_ino_t ino, uint64_t size, uint64_t mtime,
                               uint32_t mtime_nsec,''', '''static void k205_pending(struct efs_raft_host *h)
{
    static uint64_t last;
    uint64_t now = now_us_(), seen = __atomic_load_n(&last, __ATOMIC_RELAXED);
    if (now - seen < 5000000ull || !__atomic_compare_exchange_n(&last, &seen, now, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED))
        return;
    unsigned lines = 0;
    for (uint32_t shard = 0; shard <= EFS_KV_SHARD_MASK && lines < 40; shard++) {
        struct efs_txn_pending_rec r[8];
        uint32_t n = 0;
        if (efs_txn_scan_pending(h->kv, shard, r, 8, &n) != EFS_OK)
            continue;
        for (uint32_t i = 0; i < n && lines < 40; i++, lines++) {
            uint32_t coord = efs_txn_coordinator(&r[i].t, &r[i].parts);
            uint64_t born;
            int dec = 0, drc = efs_txn_decision_get(h->kv, coord, &r[i].t, &dec);
            memcpy(&born, r[i].t.bytes, 8);
            efs_telemetry_log(0, "raft-host: truncate-pending shard=%u tx=%016llx%016llx pin_only=%u parts=%u coord=%u decision=%d drc=%d age=%.1fs\\n",
                    shard, (unsigned long long)rd64be(r[i].t.bytes), (unsigned long long)rd64be(r[i].t.bytes + 8),
                    (unsigned)r[i].pin_only, r[i].parts.n, coord, dec, drc, (double)(now_ns() - born) / 1e9);
        }
    }
}

static void host_truncate_lazy(efs_ino_t ino, uint64_t size, uint64_t mtime,
                               uint32_t mtime_nsec,''')
replace_once('''    for (i = 0; i < n && h->gc_running && __atomic_load_n(&h->running, __ATOMIC_ACQUIRE); i++) {
        uint64_t born = txid_ns(&recs[i].t);
        uint32_t coord''', '''    if (!pg.complete)
        efs_telemetry_log(0, "raft-host: dec-page shard=%u visited=%u live=%u from_start=%d complete=%d\\n",
                shard, pg.visited, pg.live, pg.from_start, pg.complete);
    for (i = 0; i < n && h->gc_running && __atomic_load_n(&h->running, __ATOMIC_ACQUIRE); i++) {
        uint64_t born = txid_ns(&recs[i].t);
        uint32_t coord''')
replace_once('''static int host_remote_cmd_impl(''', '''static __thread unsigned k205_asks, k205_refused;
static const char *k205_kinds(const uint8_t *cmd, uint32_t clen, char *out, size_t max)
{
    uint32_t n = 1, at = 0, len = clen, used = 0;
    int batch = clen > 4 && cmd[0] == EFS_MD_CMD_TXN_BATCH && cmd[1] == EFS_MD_CMD_PREPARE;
    if (!batch && (!clen || cmd[0] != EFS_MD_CMD_PREPARE))
        return "-";
    if (batch) {
        n = ((uint32_t)cmd[2] << 8) | cmd[3];
        at = 4;
    }
    out[0] = 0;
    for (uint32_t i = 0; i < n && used < max; i++, at += len) {
        if (batch) {
            if (clen - at < 2)
                break;
            len = ((uint32_t)cmd[at] << 8) | cmd[at + 1];
            at += 2;
        }
        if (len < 19 || len > clen - at)
            break;
        const uint8_t *m = cmd + at;
        uint32_t off = 19u + 4u * m[18];
        used += (uint32_t)snprintf(out + used, max - used, "%s%u/%u", i ? "," : "", m[1],
                                   len >= off + 5u ? m[off + 4] : 0u);
    }
    return out;
}
#define K205_MARK_END(out) do { if (k205_mark) efs_telemetry_log(0, \\
        "raft-host: forward-mark-end cmd=%u sub=%u group=%u asks=%u refused=%u ms=%llu rc=%d\\n", cmd[0], \\
        clen > 1 ? cmd[1] : 0u, group, k205_asks - k205_a0, k205_refused - k205_r0, \\
        (unsigned long long)((now_us_() - k205_m0) / 1000ull), (out)); } while (0)
static int host_remote_cmd_impl(''')
replace_once('''    struct host_fwd f = {.end_us = efs_iostats_now_us() + EFS_IO_TIMEOUT_MS * 1000ull};
''', '''    struct host_fwd f = {.end_us = efs_iostats_now_us() + EFS_IO_TIMEOUT_MS * 1000ull};
    uint64_t k205_m0 = now_us_();
    unsigned k205_a0 = k205_asks, k205_r0 = k205_refused;
    int k205_mark = 0;
''')
replace_once('''            if (rep->rc != EFS_ERR_NOT_PRIMARY)
                return rep->rc;
            led''', '''            if (rep->rc != EFS_ERR_NOT_PRIMARY) {
                K205_MARK_END(rep->rc);
                return rep->rc;
            }
            led''')
replace_once('''        if (!f.lost)
            return f.cut && none ? EFS_ERR_IO : rc;
''', '''        if (!f.lost) {
            K205_MARK_END(f.cut && none ? EFS_ERR_IO : rc);
            return f.cut && none ? EFS_ERR_IO : rc;
        }
        k205_mark |= f.lw.cut == HOST_CUT_MARK;
''')
path.write_text(text)
print('traced', path)
