#!/usr/bin/env python3
"""K335: ftruncate() into another mount's committed write must not wait for a lock that already has a verdict.

An earlier attempt of the shrink locked the file's lane in the other metadata group, was decided ABORT, and its RESOLVE
there was lost. Mount A's set, committed, cannot apply on that lane (the lock), so its pin stands, and the pin refuses
every shrink: the two wait for each other until the recovery pass, after the caller's time.
The cell builds that state with the production apply functions on a memory KV and runs the production steps the truncate
handler takes before it captures (host_locks_finish, host_pins_finish, sliced from raft_host.c; the proposals are
applied directly). PASS: A's set applies, the pin is gone and the shrink applies; an undecided lock is left alone; a
second RESOLVE of either verdict answers OK and changes nothing.
Links libefs.a (make). Design: docs/status/2026-12/k335-design-20261211.md.
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too
import os, subprocess, tempfile
from pathlib import Path
import csrc

root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')


def cut(start, end):
    a = s.index(start)
    return s[a:s.index(end, a)]


pins = cut('#define HOST_PIN_FINISH 4u', '\n/* Decision sweeper (W83).')
# absent before the fix: then the handler's only step is the pins one, and the first cell is red
has = 'static void host_locks_finish(' in s
locks = cut('static int host_lane_lock(', '\n/* K204: the mount drops') if has else \
    'static void host_locks_finish(struct efs_raft_host *h, efs_ino_t ino){(void)h;(void)ino;}\n' \
    'static int host_file_held(struct efs_raft_host *h, efs_ino_t ino){(void)h;(void)ino;return 0;}\n'
if has:
    handler = cut('static void host_truncate_lazy(', '\nvoid server_raft_host_setattr(')
    assert handler.index('host_locks_finish(h, ino)') < handler.index('host_pins_finish(h, ino)'), 'the handler order'

fixtures = (root / 'tests/test_k208_old_epoch_set.c').read_text().replace('\nint main(void)', '\nint k208_main(void)')

code = fixtures + r'''
struct efs_raft_host {struct efs_kv *kv;};
#define APPLY_LOG(...) do {} while (0)
static int host_txn_coord(void *user, const struct efs_txid *t, uint32_t shard, int *dec)
{
    return efs_txn_decision_get(((struct efs_raft_host *)user)->kv, shard, t, dec);
}
/* host_resolve_shards then host_txn_retire, each proposal applied at once. */
static unsigned drives;
static int host_decision_drive(struct efs_raft_host *h, const struct efs_txid *t, const struct efs_txn_parts *parts,
                               uint32_t coord, int decision, int stop)
{
    int first = EFS_OK;
    drives++;
    for (uint32_t i = 0; i < parts->n; i++) {
        int rc = efs_meta_apply_txn_resolve(h->kv, t, parts->shard[i], decision);
        if (rc != EFS_OK && first == EFS_OK)
            first = rc;
        if (rc != EFS_OK && stop)
            break;
    }
    if (first == EFS_OK)
        (void)efs_meta_apply_txn_retire(h->kv, coord, t, T0 + 2000);
    return first;
}
''' + locks + '\n' + pins + r'''
/* The lock an attempt of ftruncate() takes on the lanes of the other group: the production capture's pins, PREPAREd. */
static void lock_lanes(struct fixture *f, struct set *x, uint64_t n)
{
    static struct efs_meta_pin_plan plan;
    struct coord_ctx cc = {f->kv, 0};

    CHECK(efs_meta_capture_lane_pins(f->kv, f->ino, coord_fn, &cc, &plan) == EFS_OK && plan.npins, "capture");
    for (uint64_t k = n;; k++) { /* the decision row lives with the inode row */
        mint(&x->t, k);
        if (efs_txn_coordinator(&x->t, &plan.parts) == f->ish)
            break;
    }
    x->parts = plan.parts;
    for (uint32_t i = 0; i < plan.npins; i++) {
        const struct efs_meta_mtime_image *im = &plan.pins[i];
        uint8_t pay[9 + 2 * EFS_OPID_VAL_MAX];
        uint32_t pn = 0;
        int del = im->new_len == EFS_TXN_ABSENT;
        CHECK(efs_txn_encode_excl_value(pay, sizeof(pay), &pn, im->expected, im->expected_len,
                                        del ? EFS_TXN_DEL : EFS_TXN_PUT, im->value, del ? 0 : im->new_len) == EFS_OK &&
              efs_txn_apply_prepare(f->kv, EFS_TXN_EXCL_VALUE, &x->t, &x->parts, im->key, im->klen, pay, pn) == EFS_OK,
              "lock a lane");
    }
}

static void cell_cycle(int decided)
{
    struct fixture f;
    struct set a, x;
    struct efs_raft_host h;
    int dec = 0;

    start(&f);
    h.kv = f.kv;
    CHECK(prepare(&f, &a, 7) == EFS_OK, "A's set staged and pinned");
    lock_lanes(&f, &x, 1000);
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &a.t, &a.parts, EFS_TXN_COMMIT) == EFS_OK, "A decided COMMIT");
    if (decided)
        CHECK(efs_txn_decide_parts(f.kv, f.ish, &x.t, &x.parts, EFS_TXN_ABORT) == EFS_OK, "the attempt decided ABORT");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &a.t, f.ish, EFS_TXN_COMMIT) == EFS_OK, "A applies in the inode's group");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &a.t, f.lsh1, EFS_TXN_COMMIT) == EFS_ERR_BUSY, "the lock refuses A");
    CHECK(cut_to(&f, 10) == EFS_ERR_BUSY, "A's pin refuses the shrink");

    drives = 0;
    host_locks_finish(&h, f.ino);
    host_pins_finish(&h, f.ino);
    if (decided) {
        CHECK(efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK, "K335: the pin is gone");
        CHECK(cut_to(&f, 10) == EFS_OK, "K335: the shrink applies");
        CHECK(gen_of(&f, 1) == G(1, 0xC2) && size_now(&f) == 10, "A's bytes applied, then cut");
        CHECK(efs_meta_apply_check(f.kv) == EFS_OK, "check");
    } else {
        int rc = efs_txn_decision_get(f.kv, f.ish, &x.t, &dec);
        CHECK(rc != EFS_OK || (dec != EFS_TXN_COMMIT && dec != EFS_TXN_ABORT), "an undecided lock is not decided");
        CHECK(efs_meta_apply_txn_resolve(f.kv, &a.t, f.lsh1, EFS_TXN_COMMIT) == EFS_ERR_BUSY, "and still stands");
        CHECK(cut_to(&f, 10) == EFS_ERR_BUSY, "so the shrink waits");
    }
}

/* The owner's RESOLVE and ours are two log entries of one command: whichever applies second answers OK, writes nothing. */
static void cell_twice(int decision)
{
    struct dump one = {0, 0}, two = {0, 0};
    struct fixture f;
    struct set x;

    start(&f);
    lock_lanes(&f, &x, 2000);
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &x.t, &x.parts, decision) == EFS_OK, "decide");
    for (uint32_t i = 0; i < x.parts.n; i++)
        CHECK(efs_meta_apply_txn_resolve(f.kv, &x.t, x.parts.shard[i], decision) == EFS_OK, "first RESOLVE");
    CHECK(efs_kv_scan_prefix(f.kv, NULL, 0, dump_cb, &one) == EFS_OK && one.n, "state after one");
    for (uint32_t i = 0; i < x.parts.n; i++)
        CHECK(efs_meta_apply_txn_resolve(f.kv, &x.t, x.parts.shard[i], decision) == EFS_OK, "second RESOLVE answers OK");
    CHECK(efs_kv_scan_prefix(f.kv, NULL, 0, dump_cb, &two) == EFS_OK, "state after two");
    CHECK(one.n == two.n && one.h == two.h, "and changes nothing");
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &x.t, T0 + 3000) == EFS_OK, "retire");
    for (uint32_t i = 0; i < x.parts.n; i++)
        CHECK(efs_meta_apply_txn_resolve(f.kv, &x.t, x.parts.shard[i], decision) == EFS_OK, "after the retire too");
}

/* The reply's file_held: no for a file nothing stands on (an overloaded member's BUSY), yes for a lane lock alone and
 * for a pinned set alone. */
static void cell_held(void)
{
    struct fixture f;
    struct set a, x;
    struct efs_raft_host h;

    start(&f);
    h.kv = f.kv;
    CHECK(!host_file_held(&h, f.ino), "nothing stands on the file");
    lock_lanes(&f, &x, 3000);
    CHECK(host_file_held(&h, f.ino), "a lane lock");
    start(&f);
    h.kv = f.kv;
    CHECK(prepare(&f, &a, 7) == EFS_OK && host_file_held(&h, f.ino), "a pinned set");
}

/* A live appender: its OPEN reservation refuses the truncate and says file_held; once it ends the truncate applies. */
static void cell_open_append(void)
{
    struct fixture f;
    struct efs_raft_host h;
    struct coord_ctx cc;
    struct efs_opid op;
    uint64_t off = 0;

    start(&f);
    h.kv = f.kv;
    cc = (struct coord_ctx){f.kv, 0};
    op = g_session;
    op.seq = 400;
    CHECK(efs_meta_apply_append_reserve(f.kv, f.ino, 8, &op, coord_fn, &cc, &off) == EFS_OK, "an OPEN append");
    CHECK(cut_to(&f, 10) == EFS_ERR_BUSY, "refuses the truncate");
    CHECK(host_file_held(&h, f.ino), "and the reply says the file is held");
    CHECK(efs_meta_apply_append_resolve(f.kv, f.ino, off, EFS_META_APPEND_COMPLETED) == EFS_OK, "the append ends");
    CHECK(!host_file_held(&h, f.ino), "nothing stands");
    CHECK(cut_to(&f, 10) == EFS_OK && size_now(&f) == 10, "the truncate applies");
}

int main(void)
{
    cell_open_append();
    cell_held();
    cell_cycle(1);
    cell_cycle(0);
    cell_twice(EFS_TXN_ABORT);
    cell_twice(EFS_TXN_COMMIT);
    if (failures)
        return 1;
    puts("K335 decided lock: the shrink resolves it, an undecided one stays, a second RESOLVE changes nothing PASS");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k335-') as d:
    p = Path(d) / 'test.c'
    p.write_text('#define host_read_mark(h,s) ((void)0)\n#define host_read_mark_group(h,g) ((void)0)\n#define host_read_mark_all() ((void)0)\n' + code)
    exe = str(p.with_suffix(''))
    subprocess.run(['cc', *cflags(), '-std=gnu11', '-D_GNU_SOURCE', '-g', *os.environ.get('EFS_TEST_CFLAGS', '').split(), '-I' + str(root / 'include'), '-I' + str(root / 'tests'),
                    '-I' + str(root / 'src/common'), str(p), libefs(), '-lpthread', '-lm', '-ldl',
                    '-libverbs', '-o', exe], check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
