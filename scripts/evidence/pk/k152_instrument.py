#!/usr/bin/env python3
"""Logging only, on a scratch copy of the source: timestamp the K152 test's transaction steps.

    k152_instrument.py SRCROOT test      # the test's member reads only (no rebuild)
    k152_instrument.py SRCROOT daemon    # plus efsd lines; rebuild tests/faults/efsd

Every line is "K152 <CLOCK_MONOTONIC ns> ...", the clock of time.monotonic_ns(), so one host's
processes order against each other. Never run it on a tree you commit.
"""
import sys
from pathlib import Path

root, mode = Path(sys.argv[1]), sys.argv[2]
assert mode in ('test', 'daemon'), mode


def sub(rel, old, new, count=1):
    p = root / rel
    s = p.read_text()
    assert s.count(old) == count, f'{rel}: {s.count(old)} of {old!r}, want {count}'
    p.write_text(s.replace(old, new))


T = 'tests/test_k152_double_stale.py'
# One scan, as before, now also listing the kind-52 keys with the member's applied index.
sub(T, """            d = kv_digest(c, i, g)
            if d:
""", """            t_ = time.monotonic_ns()
            d = kv_digest(c, i, g, KIND_PUB_STAGE)
            if d:
                print(f'K152 {t_} read-begin member={i} group={g}')
                print(f'K152 {time.monotonic_ns()} read-end member={i} group={g} applied={d["applied"]} '
                      f'commit={d["commit"]} chunk={d["kinds"].get(KIND_CHUNK, (0, ""))[0]} '
                      f'stage={d["kinds"].get(KIND_PUB_STAGE, (0, ""))[0]} '
                      f'keys={[(len(k) // 2, k[:4], k[-32:]) for k, _ in d["listed"]]}', flush=True)
""")
sub(T, """        assert e.errno == 5, f'fsync failed with {e}, want EIO'
""", """        print(f'K152 {time.monotonic_ns()} eio errno={e.errno}', flush=True)
        assert e.errno == 5, f'fsync failed with {e}, want EIO'
""")
# Observation after a nonzero read, before the unchanged assertion: does the row go away, and when.
sub(T, """    assert all(v[1] == 0 and v[2] == 0 for v in now.values()), f'intents or stages left: {now}'
""", """    if any(v[1] or v[2] for v in now.values()):
        end_ = time.monotonic() + 8
        while any(v[1] or v[2] for v in held(c, members).values()) and time.monotonic() < end_:
            pass
        print(f'K152 {time.monotonic_ns()} observed-after left={ {k: v for k, v in held(c, members).items() if v[1] or v[2]} }')
    assert all(v[1] == 0 and v[2] == 0 for v in now.values()), f'intents or stages left: {now}'
""")
if mode == 'test':
    sys.exit(0)

H = 'src/server/raft_host.c'
sub(H, """#define HOST_RETIRE_LEN 29u /* EFS_MD_CMD_TXN_RETIRE; see pack_retire */
static int apply_txn_cmd(struct efs_raft_host *h, const uint8_t *cmd,
                         uint32_t clen)
{
""", """#define HOST_RETIRE_LEN 29u /* EFS_MD_CMD_TXN_RETIRE; see pack_retire */
static unsigned long long k152_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned long long)t.tv_sec * 1000000000ull + (unsigned long long)t.tv_nsec;
}
static const char *k152_hex(const uint8_t *b, char *out) /* 16 bytes */
{
    for (int i = 0; i < 16; i++)
        snprintf(out + 2 * i, 3, "%02x", b[i]);
    return out;
}
static int apply_txn_cmd_k152(struct efs_raft_host *h, const uint8_t *cmd,
                              uint32_t clen);
static int apply_txn_cmd(struct efs_raft_host *h, const uint8_t *cmd,
                         uint32_t clen)
{
    int rc = apply_txn_cmd_k152(h, cmd, clen);
    char x[33];
    const uint8_t *id = cmd + (cmd[0] == EFS_MD_CMD_PREPARE ? 2 : 1);
    uint32_t sh = 0, kind = 0, dec = 0;

    if (clen >= 22 && cmd[0] != EFS_MD_CMD_PREPARE) {
        sh = rd32be(cmd + 17);
        dec = cmd[0] == EFS_MD_CMD_DECIDE || cmd[0] == EFS_MD_CMD_RESOLVE ? cmd[21] : 0;
    } else if (clen >= 19 && cmd[0] == EFS_MD_CMD_PREPARE) {
        uint32_t off = 19u + 4u * cmd[18];
        if (clen >= off + 5u) {
            sh = ((uint32_t)cmd[off + 2] << 8) | cmd[off + 3];
            kind = cmd[off + 4];
        }
    }
    if (raft_dbg_on() && clen >= 19)
        efs_telemetry_log(0, "K152 %llu member=%u apply op=%s txid=%s shard=%u group=%u kind=%u dec=%u rc=%d\\n",
                          k152_ns(), h->s ? h->s->id : 0,
                          cmd[0] == EFS_MD_CMD_PREPARE ? "PREPARE" : cmd[0] == EFS_MD_CMD_DECIDE ? "DECIDE" :
                          cmd[0] == EFS_MD_CMD_RESOLVE ? "RESOLVE" : cmd[0] == EFS_MD_CMD_TXN_RETIRE ? "RETIRE" : "DROP",
                          k152_hex(id, x), sh, (unsigned)efs_raft_shard_group(sh), kind, dec, rc);
    return rc;
}
static int apply_txn_cmd_k152(struct efs_raft_host *h, const uint8_t *cmd,
                              uint32_t clen)
{
""")
# The clock helpers sit above the earlier users (finisher, report, unit paths all follow or precede them).
sub(H, """static void host_fin_add(struct efs_raft_host *h, const struct efs_txid *t,
                         const struct efs_txn_parts *p, uint32_t coord,
                         int retire_only)
{
    struct host_fin_item *it;
""", """static unsigned long long k152_ns(void);
static const char *k152_hex(const uint8_t *b, char *out);
static void host_fin_add(struct efs_raft_host *h, const struct efs_txid *t,
                         const struct efs_txn_parts *p, uint32_t coord,
                         int retire_only)
{
    struct host_fin_item *it;
    char x_[33];

    if (raft_dbg_on())
        efs_telemetry_log(0, "K152 %llu member=%u finisher-add txid=%s coord=%u mode=%d\\n", k152_ns(),
                          h->s ? h->s->id : 0, k152_hex(t->bytes, x_), coord, retire_only);
""")
sub(H, """    pack_retire(cmd, t, coord);
    rc = host_bg_propose(h, efs_raft_shard_group(coord), cmd, HOST_RETIRE_LEN, 0);
""", """    pack_retire(cmd, t, coord);
    char x_[33];
    if (raft_dbg_on())
        efs_telemetry_log(0, "K152 %llu member=%u retire-propose txid=%s coord=%u\\n", k152_ns(),
                          h->s ? h->s->id : 0, k152_hex(t->bytes, x_), coord);
    rc = host_bg_propose(h, efs_raft_shard_group(coord), cmd, HOST_RETIRE_LEN, 0);
""")
sub(H, """                fprintf(stderr, "fault: EFS_FAULT_FWD_TXN_STALE answered a forwarded TXN_BATCH "
""", """                efs_telemetry_log(0, "K152 %llu member=%u refuse group=%u idx=%llu\\n", k152_ns(),
                                  h->s->id, group, (unsigned long long)idx);
                fprintf(stderr, "fault: EFS_FAULT_FWD_TXN_STALE answered a forwarded TXN_BATCH "
""")
sub(H, """    host_txn_batch_init(&batch, HOST_TXN_BATCH_BYTES, 0, refs, &k, HOST_PUB_SET_REFS);
""", """    char x_[33];
    if (raft_dbg_on())
        efs_telemetry_log(0, "K152 %llu member=%u unit-begin txid=%s coord=%u ci=%u units=%u\\n", k152_ns(),
                          h->s ? h->s->id : 0, k152_hex(t.bytes, x_), efs_txn_coordinator(&t, &parts),
                          u->ci0, nunits);
    host_txn_batch_init(&batch, HOST_TXN_BATCH_BYTES, 0, refs, &k, HOST_PUB_SET_REFS);
""")
# REPORT in and out: a wrapper around the one definition.
sub(H, """static void host_report_once(const struct efs_chunk_rec *recs, uint32_t count,""",
    """static void host_report_once_k152(const struct efs_chunk_rec *recs, uint32_t count,
                             const struct efs_ino_size_rec *irecs,
                             uint32_t ino_count, uint32_t flags, const struct efs_opid *session,
                             const struct efs_report_pubid *pubid,
                             struct efs_msg_inode_reply *out);
static void host_report_once(const struct efs_chunk_rec *recs, uint32_t count,
                             const struct efs_ino_size_rec *irecs,
                             uint32_t ino_count, uint32_t flags, const struct efs_opid *session,
                             const struct efs_report_pubid *pubid,
                             struct efs_msg_inode_reply *out)
{
    unsigned me = g_host && g_host->s ? g_host->s->id : 0;
    if (raft_dbg_on())
        efs_telemetry_log(0, "K152 %llu member=%u report-in count=%u seq=%llu\\n", k152_ns(), me, count,
                          pubid ? (unsigned long long)pubid->seq : 0ull);
    host_report_once_k152(recs, count, irecs, ino_count, flags, session, pubid, out);
    if (raft_dbg_on())
        efs_telemetry_log(0, "K152 %llu member=%u report-out count=%u seq=%llu status=%d\\n", k152_ns(), me,
                          count, pubid ? (unsigned long long)pubid->seq : 0ull, (int)out->status);
}
static void host_report_once_k152(const struct efs_chunk_rec *recs, uint32_t count,""")
