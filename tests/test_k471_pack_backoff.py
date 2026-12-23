#!/usr/bin/env python3
"""K471: the pause after a failed copy is the longest one any job of the pass asked for. pk_segment (up to the
admission, compiled from src/server/packer.c, its builders and the proposal stubbed) fails in two jobs at once, on
both paths that pause the group, while the compaction pass reads the pause; under ThreadSanitizer the plain
accesses are reports, and without it a failed job still must not shorten a longer pause already set."""
from pathlib import Path
import os, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
s = (root / 'src/server/packer.c').read_text()


def fn(sig, end='\n}\n'):
    a = s.index(sig)
    return s[a:s.index(end, a) + len(end)]


def line(sig):
    a = s.index(sig)
    return s[a:s.index('\n', a) + 1]


a = s.index('static uint32_t pk_segment(')
segment = s[a:s.index('        server_pack_crash_point("admitted");', a)] + '    }\nout:\n    return 0;\n}\n'

head = r'''
#include "efs/checksum.h"
#include "efs/common.h"
#include "efs/erasure.h"
#include "efs/meta_cmd.h"
#include "efs/protocol.h"
#include "efs/pack_mapping.h"
#include "efs/packed_segment.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static struct {
    int stop;
    uint64_t fail_backoff_ns, interval_ms, compact_batch_budget_ns;
    struct { uint32_t compact_req; uint64_t backoff_until_ns; } g[2];
    struct { uint64_t admit_errors; } st;
} pk;
#define PK_FAIL_BACKOFF_NS pk.fail_backoff_ns
#define STAT_ADD(f, n) __atomic_fetch_add(&pk.st.f, (n), __ATOMIC_RELAXED)
#define efs_telemetry_log(...) ((void)0)
#define S 1000000000ull
static uint64_t clock_ns = 1000 * S;
static uint64_t pk_now_ns(void) { return clock_ns; }
static int pk_gi(uint8_t group) { return group ? 1 : 0; }
''' + line('struct pk_entry {') + fn('struct pk_file {', '\n};\n') + r'''
static int place_fails;
int efs_pack_build(uint64_t id, uint64_t gen, uint32_t group, const struct efs_pack_record *rec, uint32_t n,
                   uint8_t *image, size_t cap, size_t *geometry, struct efs_pack_ref *refs)
{ (void)id; (void)gen; (void)group; (void)rec; (void)n; (void)image; (void)cap; (void)refs; *geometry = 128; return EFS_OK; }
int efs_encode_segment(const uint8_t *body, size_t len, size_t size, uint8_t *frag[EFS_NUM_FRAGMENTS])
{ (void)body; (void)len; (void)size; (void)frag; return EFS_OK; }
void efs_sum(const void *data, size_t len, uint8_t out[EFS_SUM_SIZE]) { (void)data; (void)len; memset(out, 0, EFS_SUM_SIZE); }
int efs_pack_ledger_init(const uint8_t *image, size_t geometry, const struct efs_pack_ref *refs, uint32_t n,
                         const struct efs_opid *owner, uint32_t members, uint32_t flags, struct efs_pack_ledger *l)
{ (void)image; (void)geometry; (void)refs; (void)n; (void)owner; (void)members; (void)flags; (void)l; return EFS_OK; }
int efs_pack_object_encode(const struct efs_pack_object *o, uint8_t *out, size_t cap, size_t *len)
{ (void)o; (void)out; (void)cap; *len = 1; return EFS_OK; }
static void pk_owner(uint8_t group, uint64_t term, struct efs_opid *o) { (void)group; (void)term; memset(o, 0, sizeof(*o)); }
static uint64_t pk_segment_id(void) { return 1; }
static int pk_place(const struct efs_node *nodes, uint32_t count, uint8_t group, uint64_t id, uint32_t *skip,
                    efs_node_id_t *dest)
{ (void)nodes; (void)count; (void)group; (void)id; (void)skip; for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) dest[i] = 1 + i;
  return place_fails ? -1 : 0; }
static int pk_propose(uint8_t group, const uint8_t *cmd, uint32_t len) { (void)group; (void)cmd; (void)len; return EFS_ERR_BUSY; }
static uint32_t pk_compact(struct efs_kv *kv, uint8_t group, uint64_t term, const struct efs_node *nodes,
                           uint32_t count, uint32_t *passed)
{ (void)kv; (void)group; (void)term; (void)nodes; (void)count; *passed = 1; return 1; }
''' + fn('static void pk_back_off(') + fn('static uint64_t pk_backoff_until(') + segment + fn('static uint32_t pk_compact_batch(')

tail = r'''
static void *job(void *arg)
{
    struct pk_file f = {0};
    struct pk_entry done[1];
    uint32_t ndone = 0;
    (void)arg;
    f.c.ino = 2;
    for (int i = 0; i < 200; i++)
        pk_segment(0, 1, NULL, 0, &f, 1, done, &ndone, 0);
    return NULL;
}
int main(void)
{
    pk.fail_backoff_ns = 30 * S;
    pk.interval_ms = 1000;
    pk.compact_batch_budget_ns = S;
    for (place_fails = 0; place_fails < 2; place_fails++) {
        /* side by side first, so a plain access is reported before any check can end the run */
        pk.g[0].backoff_until_ns = 0;
        pthread_t t[2];
        assert(!pthread_create(&t[0], NULL, job, NULL) && !pthread_create(&t[1], NULL, job, NULL));
        (void)pk_compact_batch(NULL, 0, 1, NULL, 0, 4, 0);
        pthread_join(t[0], NULL);
        pthread_join(t[1], NULL);
        assert(pk.g[0].backoff_until_ns == clock_ns + 30 * S);
        pk.g[0].backoff_until_ns = clock_ns + 100 * S; /* a longer pause another job set */
        job(NULL);
        if (pk.g[0].backoff_until_ns != clock_ns + 100 * S) {
            printf("FAIL %s: a failed job cut the pause to %llu s\n", place_fails ? "placement" : "admission",
                   (unsigned long long)((pk.g[0].backoff_until_ns - clock_ns) / S));
            return 1;
        }
    }
    puts("k471 pack backoff PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k471-') as d:
    c = Path(d) / 't.c'
    x = Path(d) / 't'
    c.write_text(head + tail)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-O1', '-Wall', '-Wno-unused-function', '-Wno-unused-variable',
                    '-I' + str(root / 'include'), '-o', str(x), str(c), '-lpthread'], check=True)
    r = subprocess.run(wrap() + [str(x)])
    raise SystemExit(r.returncode)
