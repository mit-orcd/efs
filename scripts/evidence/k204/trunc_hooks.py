#!/usr/bin/env python3
"""K204 evidence only, never merged: say what a refused shrink waits on, from the member's side.

trunc_hooks.py TREE, then build tests/faults/efsd. Every edit anchors on exact text and fails unless it is there once.
A member's log then holds, with the usual time prefix:
  k204ev enter  a SIZE SETATTR reached host_truncate_lazy
  k204ev try    one attempt of its loop ended without an answer: the last step entered and its rc
  k204ev mark   a publication mark the shrink's pin finish found, its decision and the drive's rc
  k204ev done   the call's rc, attempts and time
  k204ev pre    the caller's tuple was refused: its revision and size beside the member's before and after the pin finish
  k204ev left   when rc is not OK: the marks on the file and the pending records on its inode and lane shards
                (a shard holds other files' records too), each with age and decision (0 = none read)
"""
import sys
from pathlib import Path

DUMP = r"""/* K204 evidence only: never merged */
static void k204_left(struct efs_raft_host *h, efs_ino_t ino)
{
    struct efs_meta_row row;
    struct efs_txid mt[8];
    struct efs_txn_parts mp[8];
    struct efs_txn_pending_rec *rec = calloc(8, sizeof(*rec));
    uint32_t ish = efs_kv_inode_shard(ino), n = 0;

    if (!rec || efs_meta_apply_get_inode(h->kv, ino, &row) != EFS_OK) {
        free(rec);
        return;
    }
    if (efs_meta_pub_pins(h->kv, ino, row.generation, mt, mp, 8, &n) == EFS_OK)
        for (uint32_t i = 0; i < n; i++) {
            int d = 0;
            (void)efs_txn_decision_get(h->kv, ish, &mt[i], &d);
            efs_telemetry_log(0, "k204ev left ino=%llu mark tx=%016llx%016llx dec=%d parts=%u age=%.1f\n",
                    (unsigned long long)ino, (unsigned long long)rd64be(mt[i].bytes),
                    (unsigned long long)rd64be(mt[i].bytes + 8), d, mp[i].n, (double)(now_ns() - txid_ns(&mt[i])) / 1e9);
        }
    for (int lane = -1; lane < (int)EFS_META_LANES; lane++) {
        uint32_t sh = lane < 0 ? ish : efs_kv_lane_shard(ino, (uint8_t)lane);

        if (lane >= 0 && !(row.active_lanes & (1ull << lane)))
            continue;
        if (efs_txn_scan_pending(h->kv, sh, rec, 8, &n) != EFS_OK)
            continue;
        for (uint32_t i = 0; i < n; i++) {
            int d = 0;
            (void)efs_txn_decision_get(h->kv, efs_txn_coordinator(&rec[i].t, &rec[i].parts), &rec[i].t, &d);
            efs_telemetry_log(0, "k204ev left ino=%llu lane=%d sh=%u pending tx=%016llx%016llx dec=%d parts=%u "
                    "pin_only=%u age=%.1f\n", (unsigned long long)ino, lane, sh,
                    (unsigned long long)rd64be(rec[i].t.bytes), (unsigned long long)rd64be(rec[i].t.bytes + 8), d,
                    rec[i].parts.n, (unsigned)rec[i].pin_only, (double)(now_ns() - txid_ns(&rec[i].t)) / 1e9);
        }
    }
    free(rec);
}

"""


def edit(text, old, new):
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new)


def step(text, name, call):
    """Name the step in front of `if (rc == EFS_OK)` + its call."""
    old = '        if (rc == EFS_OK)\n' + call
    return edit(text, old, f'        if (rc == EFS_OK)\n            k204at = "{name}";\n' + old)


path = Path(sys.argv[1]) / 'src/server/raft_host.c'
s = path.read_text()
head = 'static void host_truncate_lazy(efs_ino_t ino, uint64_t size, uint64_t mtime,\n                               uint32_t mtime_nsec,'
s = edit(s, head, DUMP + head)
s = edit(s, '    for (int attempt = 0; attempt < HOST_TRUNC_LAZY_TRIES; attempt++) {\n        struct efs_meta_truncate_lazy t;\n',
         '''    const char *k204at = "start";
    uint64_t k204t0 = now_ns();
    int k204n = 0;
    efs_telemetry_log(0, "k204ev enter ino=%llu seq=%llu size=%llu\\n", (unsigned long long)ino,
            (unsigned long long)q->id.seq, (unsigned long long)size);
    for (int attempt = 0; attempt < HOST_TRUNC_LAZY_TRIES; attempt++) {
        if (k204n++)
            efs_telemetry_log(0, "k204ev try ino=%llu seq=%llu n=%d at=%s rc=%d us=%llu\\n", (unsigned long long)ino,
                    (unsigned long long)q->id.seq, attempt, k204at, rc, (unsigned long long)((now_ns() - k204t0) / 1000));
        k204at = "index";
        struct efs_meta_truncate_lazy t;
''')
s = step(s, 'row', '            rc = efs_meta_apply_get_inode_tx(h->kv, ino, host_txn_coord, h, &row);\n')
s = step(s, 'lanes', '            rc = host_read_inode_lanes_reuse(h, ino, &hint, &covered);\n        /* K121: the entry compares ONE capture')
s = step(s, 'capture', '            rc = efs_meta_capture_lane_pins(h->kv, ino, host_txn_coord, h, plan);\n')
s = step(s, 'rev', '            rc = efs_meta_apply_getattr_rev(h->kv, ino, host_txn_coord, h, &st,\n')
s = step(s, 'precond', '            rc = efs_meta_apply_truncate_precond(h->kv, ino, q, ex, rev,\n')
s = edit(s, '            rc = host_sess_gate(h, ino, q->id.client_uuid, q->id.session_epoch);\n',
         '            k204at = "session";\n            rc = host_sess_gate(h, ino, q->id.client_uuid, q->id.session_epoch);\n')
s = edit(s, '        if (host_caller_gone(ino)) {\n            rc = EFS_ERR_BUSY;\n            break;\n        }\n        if (host_trunc_own_marks(h, ino, q, plan, &hint)) {\n',
         '        k204at = "caller";\n        if (host_caller_gone(ino)) {\n            rc = EFS_ERR_BUSY;\n            break;\n        }\n        k204at = "own-marks";\n        if (host_trunc_own_marks(h, ino, q, plan, &hint)) {\n')
s = edit(s, '            rc = host_trunc_req_prepare(&pctx, &txid, &plan->parts, ino, q);\n',
         '            k204at = "prepare";\n            rc = host_trunc_req_prepare(&pctx, &txid, &plan->parts, ino, q);\n')
s = edit(s, '        rc = host_caller_gone(ino) ? EFS_ERR_BUSY : host_propose(h, g, cmd, clen, &idx, &term, &hint);\n',
         '        k204at = "propose";\n        rc = host_caller_gone(ino) ? EFS_ERR_BUSY : host_propose(h, g, cmd, clen, &idx, &term, &hint);\n        if (rc == EFS_OK)\n            k204at = "verdict";\n')
s = edit(s, '    free(plan);\n    if (rc != EFS_OK)\n        APPLY_LOG("raft-host: truncate not applied ino=%llu rc=%d\\n",\n',
         '''    efs_telemetry_log(0, "k204ev done ino=%llu seq=%llu n=%d at=%s rc=%d us=%llu\\n", (unsigned long long)ino,
            (unsigned long long)q->id.seq, k204n, k204at, rc, (unsigned long long)((now_ns() - k204t0) / 1000));
    if (rc != EFS_OK)
        k204_left(h, ino);
    free(plan);
    if (rc != EFS_OK)
        APPLY_LOG("raft-host: truncate not applied ino=%llu rc=%d\\n",
''')
s = edit(s, '            continue; /* undecided: its publisher or the recovery pass decides it */\n',
         '''        {
            efs_telemetry_log(0, "k204ev mark ino=%llu tx=%016llx%016llx dec=%d age=%.1f\\n", (unsigned long long)ino,
                    (unsigned long long)rd64be(t[i].bytes), (unsigned long long)rd64be(t[i].bytes + 8), decision,
                    (double)(now_ns() - txid_ns(&t[i])) / 1e9);
            continue; /* undecided: its publisher or the recovery pass decides it */
        }
''')
s = edit(s, '        APPLY_LOG("raft-host: truncate-pin-finish ino=%llu dec=%d rc=%d\\n",\n',
         '''        efs_telemetry_log(0, "k204ev mark ino=%llu tx=%016llx%016llx dec=%d age=%.1f drive=%d\\n",
                (unsigned long long)ino, (unsigned long long)rd64be(t[i].bytes),
                (unsigned long long)rd64be(t[i].bytes + 8), decision, (double)(now_ns() - txid_ns(&t[i])) / 1e9, rc);
        APPLY_LOG("raft-host: truncate-pin-finish ino=%llu dec=%d rc=%d\\n",
''')
# What the caller's tuple compared with before the pin finish, beside what it met after it.
s = edit(s, '        if (rc == EFS_OK && size < ex->size)\n            host_pins_finish(h, ino);',
         '''        struct efs_meta_stat k204s0;
        uint64_t k204r0 = 0;
        memset(&k204s0, 0, sizeof(k204s0));
        int k204rc0 = efs_meta_apply_getattr_rev(h->kv, ino, host_txn_coord, h, &k204s0, &k204r0, NULL);
        if (rc == EFS_OK && size < ex->size)
            host_pins_finish(h, ino);''')
s = edit(s, '        if (rc == EFS_ERR_STALE)\n            APPLY_LOG("raft-host: truncate refused: state moved since the caller looked ino=%llu\\n",\n',
         '''        if (rc == EFS_ERR_STALE)
            efs_telemetry_log(0, "k204ev pre ino=%llu seq=%llu rc0=%d rev_caller=%llu rev_before=%llu rev_after=%llu "
                    "size_caller=%llu size_before=%llu size_after=%llu\\n", (unsigned long long)ino,
                    (unsigned long long)q->id.seq, k204rc0, (unsigned long long)ex->revision,
                    (unsigned long long)k204r0, (unsigned long long)rev, (unsigned long long)ex->size,
                    (unsigned long long)k204s0.size, (unsigned long long)st.size);
        if (rc == EFS_ERR_STALE)
            APPLY_LOG("raft-host: truncate refused: state moved since the caller looked ino=%llu\\n",
''')
path.write_text(s)
print('hooked', path)
