#!/usr/bin/env python3
"""K497: a second copy of a REPORT record at another member, judged while a third writer has replaced its base.

The real host_pub_pack / host_pub_pack_inner over the real publish apply and PUT tickets (memory KV). Order: copy 2
reads its ticket (ADMITTED); copy 1 applies; a third writer replaces the base; copy 2 is judged. The hook point is
the one the fault build calls between the ticket read and the judgement. Asserted for each record shape: copy 2
stores nothing, the third writer's mapping stands, and the ticket reads PUBLISHED, which is what a STALE mount asks
(K225, efs_client_put_published) before it stores anything again.

What orders copy 2 behind copy 1: the PUT ticket is replicated state that publish_ticketed reads in the apply that
would write (PUBLISHED answers OK, anything but ADMITTED is STALE). The judge refuses or skips some copies earlier
(base compare, chunk_holds).

K500 (a REPORT that names a base its object was not built on) does not change this: it moves an own later object
only on a known answer to the first object's REPORT, and here that answer is unknown. The base a record names is
older than its own publication either way, so it never equals a third writer's later generation."""
from pathlib import Path
import subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]; h = (root / 'src/server/raft_host.c').read_text()


def fn(name):
    """The definition (not a declaration) of the static function `name`."""
    i = 0
    while True:
        i = h.index(name + '(', i + 1)
        start = h.rindex('\nstatic ', 0, i) + 1
        brace, semi = h.index('{', i), h.find(';', i)
        if brace < semi:
            return h[start:h.index('\n}\n', brace) + 3]


code = r'''
#include "efs/checksum.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "efs/raft.h"
#include "efs/session.h"
#include <stdio.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#define EFS_FAULTS 1
struct efs_raft_host { struct efs_kv *kv; };
#define HOST_PUB_F_REJECT_GONE 1
#define HOST_ACTIVATE_AT_LEN 64
static struct efs_meta_pub packed;
static void (*race)(struct efs_raft_host *);
void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; }
static int raft_dbg_on(void) { return 0; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
static __thread int host_pub_unit_other;
static void host_pub_stale_note(const char *why, const struct efs_chunk_rec *r, uint64_t w, uint64_t got)
{ (void)r; printf("  server: STALE why=%s want=%llx have=%llx\n", why, (unsigned long long)w, (unsigned long long)got); }
static int host_fault_report_refuse(const struct efs_chunk_rec *r) { (void)r; return EFS_OK; }
static void host_fault_pub_race_release(struct efs_raft_host *h, const struct efs_put_ticket *t)
{ (void)t; void (*r)(struct efs_raft_host *) = race; race = NULL; if (r) r(h); }
static int holds_calls, holds_rc;
static int holds_seen(struct efs_kv *kv, efs_ino_t i, uint64_t g, uint32_t ci, uint64_t o, uint32_t off, uint32_t len, uint64_t *cur)
{ holds_calls++; return holds_rc = efs_meta_apply_chunk_holds(kv, i, g, ci, o, off, len, cur); }
#define efs_meta_apply_chunk_holds holds_seen
static uint64_t now_ns(void) { return 1000000000ull; }
static uint32_t host_report_chunk_size(struct efs_raft_host *h) { (void)h; return 128 * 1024; }
static int pack_report_rec(uint8_t *out, uint32_t *len, const struct efs_meta_pub *p, int flags)
{ (void)out; (void)flags; packed = *p; *len = 1; return EFS_OK; }
static int pack_activate_at_cmd(uint8_t *o, uint32_t *l, efs_ino_t i, uint64_t m, uint64_t e)
{ (void)o; (void)l; (void)i; (void)m; (void)e; abort(); }
static int host_propose_wait(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t l, int *hint)
{ (void)h; (void)g; (void)c; (void)l; (void)hint; abort(); }
static int host_bootstrap_lane(struct efs_raft_host *h, efs_ino_t i, uint64_t gen, uint8_t lane, uint64_t e, int a, int *hint)
{ (void)h; (void)i; (void)gen; (void)lane; (void)e; (void)a; (void)hint; abort(); }
''' + ''.join(fn(n) for n in ('host_holds_chunks', 'host_pub_candidate_gen', 'host_size_claim', 'host_publish_authority', 'host_pub_pack_inner',
                              'host_report_ticket', 'host_pub_pack')) + r'''
#define CHECK(c, ...) do { if (!(c)) { printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); exit(1); } } while (0)
static struct efs_raft_host host;
static efs_ino_t ino;
static uint64_t igen, epoch;

/* One REPORT record of client `who`, object/put sequence `seq`, on base `base`; span: bytes [0,16). */
static struct efs_chunk_rec rec(uint8_t who, uint64_t seq, uint64_t base, int span)
{
    struct efs_chunk_rec r;
    memset(&r, 0, sizeof r);
    r.ino = ino; r.file_generation = igen; r.publish_epoch = epoch; r.put_seq = seq; r.base_gen = base;
    { uint8_t u[16] = {who}; r.chunk_generation = efs_meta_candidate_gen(u, 1, seq, 0, 0); } r.put_fragment_len = 64 * 1024; r.put_member_mask = 7;
    r.publish_flags = EFS_CHUNK_REC_F_FRESH_OBJECT | EFS_CHUNK_REC_F_CAPTURED_EPOCH | EFS_CHUNK_REC_F_CAPTURED_FILEID;
    r.written_len = 128 * 1024;
    if (span) { r.delta_off = 0; r.delta_len = 16; r.written_len = 16; }
    for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        r.nodes[i] = i + 1;
        memset(r.checksums[i], (int)(who * 16 + seq * 4 + i), EFS_SUM_SIZE);
    }
    return r;
}

static struct efs_opid session(uint8_t who)
{
    struct efs_opid s;
    memset(&s, 0, sizeof s);
    s.client_uuid[0] = who; s.session_epoch = 1;
    return s;
}

static void admit(uint8_t who, const struct efs_chunk_rec *r)
{
    struct efs_opid s = session(who);
    struct efs_meta_pub t;
    struct efs_put_ticket k;
    CHECK(host_report_ticket(r, &s, &t) == EFS_OK, "ticket body");
    CHECK(efs_put_ticket_from_pub(&t, &k) == EFS_OK && efs_put_ticket_admit(host.kv, &k) == EFS_OK, "admit");
}

static uint32_t ticket_state(uint8_t who, const struct efs_chunk_rec *r)
{
    struct efs_opid s = session(who);
    struct efs_meta_pub t;
    struct efs_put_ticket k;
    uint32_t st = 0;
    CHECK(host_report_ticket(r, &s, &t) == EFS_OK && efs_put_ticket_from_pub(&t, &k) == EFS_OK, "ticket");
    CHECK(efs_put_ticket_state(host.kv, &k, &st) == EFS_OK, "ticket state");
    return st;
}

/* One member judges one record; a packed command then goes through the log: applied here. */
static int report(uint8_t who, const struct efs_chunk_rec *r)
{
    struct efs_opid s = session(who);
    uint8_t cmd[4096], lg;
    uint32_t len = 0;
    int hint = 0;
    int rc = host_pub_pack(&host, r, NULL, &hint, 0, NULL, &s, 0, cmd, &len, &lg);
    if (who == 93 && r->put_seq == 2) printf("  chunk_holds asked: %d, last answer %d\\n", holds_calls, holds_rc);
    if (rc != EFS_OK || !len) {
        if (who == 93 && r->put_seq == 2) printf("  client %u: judge answered %d, nothing proposed\\n", who, rc);
        return rc;
    }
    struct efs_meta_pub p = packed;
    int applied = efs_meta_apply_publish(host.kv, &p);
    if (who == 93 && r->put_seq == 2) printf("  client %u: judge proposed, apply answered %d\\n", who, applied);
    if (applied) printf("  apply refused client %u: why %d\\n", who, efs_meta_apply_publish_stale_why());
    return applied;
}

static struct efs_chunk_rec first, third;
static int span;
static void admit(uint8_t who, const struct efs_chunk_rec *r);
static void copy1_then_third(struct efs_raft_host *unused)
{
    (void)unused;
    int rc = report(93, &first);
    CHECK(rc == EFS_OK, "copy 1 rc %d", rc);
    if (span == 1) { /* the third writer read copy 1's span and folds it into its whole image */
        struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
        uint32_t nd = 0;
        CHECK(efs_meta_apply_get_chunk_deltas(host.kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX, &nd, &third.delta_base_seq) == EFS_OK &&
              nd == 1, "one span");
        third.delta_base_n = nd;
    }
    admit(94, &third); /* after copy 1: it built on that result (an earlier ticket is refused as late, K122) */
    rc = report(94, &third);
    CHECK(rc == (span == 2 ? EFS_ERR_STALE : EFS_OK), "third writer rc %d", rc);
}

static struct efs_meta_chunk chunk(void)
{
    struct efs_meta_chunk c;
    CHECK(efs_meta_apply_get_chunk(host.kv, ino, 0, &c) == EFS_OK, "chunk");
    return c;
}

/* shape: 0 first write of a chunk (base 0), 1 whole image on a compared base, 2 unconditional image,
 * 3 span folded by the third writer's image, 4 span with the third writer's span over the same bytes (refused: only an
 * image, which moves the base, removes a span) */
static void scenario(int shape, const char *name)
{
    struct efs_meta_attrs a = {0, 0, 1};
    struct efs_meta_row row;
    host.kv = efs_kv_mem_create();
    CHECK(host.kv && efs_meta_apply_init(host.kv, 1) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(host.kv, &a, EFS_ROOT_INO, S_IFREG | 0600, "f", &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(host.kv, ino, &row) == EFS_OK, "inode");
    igen = row.generation; epoch = row.content_epoch;
    for (uint8_t who = 93; who <= 94; who++) {
        struct efs_opid s = session(who);
        uint32_t sh = efs_kv_lane_shard(ino, 0);
        CHECK(efs_session_create(host.kv, s.client_uuid, 1) == EFS_OK &&
              efs_session_register(host.kv, s.client_uuid, 1, sh) == EFS_OK &&
              efs_session_establish(host.kv, sh, s.client_uuid, 1) == EFS_OK, "session");
    }
    uint64_t base = 0;
    if (shape) {
        struct efs_chunk_rec seed = rec(93, 1, 0, 0);
        admit(93, &seed);
        CHECK(report(93, &seed) == EFS_OK, "seed");
        base = chunk().generation;
    }
    first = rec(93, 2, shape == 2 ? EFS_CHUNK_BASE_UNCOND : base, shape >= 3);
    admit(93, &first);
    /* a span leaves the base as it was; an image becomes it */
    third = rec(94, 1, shape >= 3 ? base : first.chunk_generation, shape == 4);
    span = shape == 3 ? 1 : shape == 4 ? 2 : 0;
    race = copy1_then_third;
    printf("%s:\n", name);
    int rc = report(93, &first); /* copy 2 */
    CHECK(!race, "the race ran");
    struct efs_meta_chunk now = chunk();
    printf("  copy 2 answers rc=%d; third writer %s; ticket state %u\n", rc,
           shape == 4 ? "was refused" : now.generation == third.chunk_generation ? "stands" : "REPLACED", ticket_state(93, &first));
    CHECK(rc == (shape == 1 ? EFS_ERR_STALE : EFS_OK), "copy 2 rc %d", rc); /* 1: the judge's base compare */
    if (shape == 4) { /* refused above: ours is the one span, stored once */
        struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
        uint32_t nd = 0;
        uint64_t newest = 0;
        CHECK(efs_meta_apply_get_chunk_deltas(host.kv, ino, 0, ds, EFS_CHUNK_DELTA_MAX, &nd, &newest) == EFS_OK, "spans");
        CHECK(now.generation == base && nd == 1 && ds[0].generation == first.chunk_generation, "span list (%u)", nd);
    } else {
        CHECK(now.generation == third.chunk_generation, "copy 2 stored over the third writer");
    }
    CHECK(ticket_state(93, &first) == EFS_PUT_TICKET_PUBLISHED, "the mount cannot learn that copy 1 stored it");
    /* a copy judged later, at a member with no receipt: the replicated ticket answers before the chunk is looked at */
    int asked = holds_calls;
    rc = report(93, &first);
    CHECK(rc == EFS_OK && holds_calls == asked && chunk().generation == now.generation, "late copy rc %d", rc);
    efs_kv_mem_free(host.kv);
}

int main(void)
{
    scenario(0, "first write of a chunk (base 0)");
    scenario(1, "whole image on a compared base");
    scenario(2, "unconditional whole image");
    scenario(3, "span, folded by the third writer");
    scenario(4, "span, a third writer's span over the same bytes");
    return 0;
}
'''
# the store, the apply and the ticket code, from source (BLAKE3 portable only)
sources = [str(p) for p in sorted((root / 'src').rglob('*.c'))
           if p.parts[len(root.parts) + 1] in ('common', 'kv', 'meta', 'sim', 'data', 'wire')]
sources += [str(root / 'deps/blake3' / n) for n in ('blake3.c', 'blake3_portable.c', 'blake3_dispatch.c')]
portable = ['-DBLAKE3_NO_SSE2', '-DBLAKE3_NO_SSE41', '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512', '-DBLAKE3_USE_NEON=0']
with tempfile.TemporaryDirectory(prefix='efs-k497b-') as d:
    c = Path(d) / 't.c'; c.write_text(code)
    flags = ['-std=gnu11', '-D_GNU_SOURCE', *cflags(), *portable, '-I' + str(root / 'include'),
             '-I' + str(root / 'deps/blake3')]
    objs = []
    for n, src in enumerate(sources):
        o = str(Path(d) / f'{n}.o')
        if not subprocess.run(['cc', *flags, '-c', src, '-o', o], capture_output=True).returncode:
            objs.append(o)  # a Linux-only file that the unit does not reach may fail on a Mac
    subprocess.run(['ar', 'rcs', str(Path(d) / 'l.a'), *objs], check=True)
    b = subprocess.run(['cc', *flags, str(c), str(Path(d) / 'l.a'), '-lpthread', '-o', str(c.with_suffix(''))],
                       capture_output=True, text=True)
    assert b.returncode == 0, b.stderr[-4000:]
    p = subprocess.run(wrap() + [str(c.with_suffix(''))], capture_output=True, text=True, timeout=30)
    print(p.stdout, end='')
    if p.returncode:
        sys.exit(f'K497 second copy: FAIL (rc {p.returncode}) {p.stderr[-2000:]}')
print('K497 second copy: stores nothing over a third writer; the ticket reads PUBLISHED PASS')
