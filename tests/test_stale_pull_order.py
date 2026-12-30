#!/usr/bin/env python3
"""A GETCHUNKS reply that arrives after a newer one for the same chunk: what does read() on that mount return?

Built from the whole of src/client/read.c and src/client/ops.c (read(), the K263 revalidation, the pulls,
apply_chunk_recs, the freshness window, the decoded cache) on the real row table (metadata.c, common.c).
Model: the metadata server (one file, one chunk: generation, content epoch, revision), the members (a generation's
bytes stay fetchable after it is superseded, as before GC), and this mount's writer cache and PUT windows (empty).

Stubbed, against the source: efs_client_rpc_getchunks notes authority_epoch (inode_rpc.c:3995), the GETATTRs note
content_epoch (inode_rpc.c:2329, 2428); fetch_mapping (read.c) returns the bytes its row's generation names.
Every other outside symbol aborts with its name.

The older reply is asked before the rewrite by a second thread (a mapping-ahead or prefetch pull) and held.
  between: released after a newer pull, before the next read()
  inside:  released during the next read(), after its own lookup, before the row is used
each with and without a truncate, cached and strict (K236 shared) reads.
rights_given_back=1 adds the open stamp a mount puts on the file when it returns its cached rights
(efs_client_map_opened, delegation.c:388) between the old request and the rewrite; without it no stamp is modelled.
The first control is built without the request number on the row (K560) and must serve the old bytes.

  body: a read-ahead job decodes the old body from the old map after the rewrite (old object held), then read()
  fallback: never-truncated file, read()'s second pull fails and it serves the rows it has
  late: a whole-chunk read, released after read()'s freshness check and before its worker copies the row
  merge: write.c's merge-base fetch with its reply refused (a later pull, this mount's commit, the row gone): its bytes
  and the row it names are the new ones, and the unset members of its pull do not matter
  refused: after the earlier-sent reply is refused, the row, the decoded cache and two reads stay on the new bytes
K560: red before the request number was kept on the row (devel b2e704eded and v1.0.0-alpha, every "late truncate=0"
arm). Not seen on a mount.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import os
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from sanitize_env import cflags, wrap  # noqa: E402

STUBS = r'''
#include "client_internal.h"
#include "efs/metrics.h"
#include "put_window.h"
#include <assert.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

struct efs_client g_client;
#define INO ((efs_ino_t)42)
#define CS 131072u
#define OLD_GEN 7
#define NEW_GEN 900

/* The server's one file. */
static struct { uint64_t gen, epoch, rev; } srv = {OLD_GEN, 1, 5};
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static int held, released, pulls_sent;
static __thread int hold_me;
static pthread_t holder;


static uint64_t seq;
static int slow_proof, proof_pulls; /* "fallback": the read's proof takes past the freshness window, later pulls fail */
uint64_t efs_client_seq_next(void) { return __atomic_add_fetch(&seq, 1, __ATOMIC_ACQ_REL); }

int efs_client_rpc_getchunks(efs_export_id_t x, efs_ino_t ino, uint32_t ci, struct efs_chunk_rec *r, uint32_t *n)
{
    (void)x;
    __atomic_add_fetch(&pulls_sent, 1, __ATOMIC_ACQ_REL);
    uint64_t gen = srv.gen, epoch = srv.epoch, rev = srv.rev; /* what the server held when the request arrived */
    if (slow_proof) {
        if (proof_pulls++)
            return EFS_ERR_NET;
        usleep(250000);
    }
    memset(r, 0, sizeof(*r));
    r->ino = ino, r->chunk_index = ci, r->chunk_generation = gen;
    r->read_view.chunk_size = CS;
    r->read_view.count = 1;
    r->read_view.parts[0].len = CS;
    r->read_view.fence_epoch = epoch;
    r->read_view.revision = rev; /* protocol.h: efs_chunk_rec_view_valid */
    *n = ci == 0 ? 1 : 0;
    if (hold_me) {
        pthread_mutex_lock(&mu);
        held = 1;
        pthread_cond_broadcast(&cv);
        while (!released)
            pthread_cond_wait(&cv, &mu);
        pthread_mutex_unlock(&mu);
    }
    efs_client_epoch_note(ino, epoch);
    return EFS_OK;
}

static int hook_armed, hook_fired, hook_in_fetch;
static void release_old_reply(void);
static int after_check; /* "late": released after the freshness check */
static void late_point(void)
{
    if (after_check) {
        after_check = 0, hook_fired++;
        release_old_reply();
    }
}
/* The strict (shared) read's own lookup: its records never enter the row table. */
int efs_client_rpc_getchunks_fileid(efs_export_id_t x, efs_ino_t ino, uint64_t generation, uint32_t ci,
                                    struct efs_chunk_rec *r, uint32_t *n, uint64_t *resolved)
{
    int rc = efs_client_rpc_getchunks(x, ino, ci, r, n);
    if (resolved)
        *resolved = generation;
    return rc;
}

static void *old_pull(void *a)
{
    hold_me = 1;
    assert(efs_client_pull_chunks_range(INO, 0, 1) == EFS_OK);
    return a;
}
static void hold_old_reply(void)
{
    held = released = 0;
    assert(!pthread_create(&holder, NULL, old_pull, NULL));
    pthread_mutex_lock(&mu);
    while (!held)
        pthread_cond_wait(&cv, &mu);
    pthread_mutex_unlock(&mu);
}
/* Returns once the old reply has been applied. */
static void release_old_reply(void)
{
    pthread_mutex_lock(&mu);
    released = 1;
    pthread_cond_broadcast(&cv);
    pthread_mutex_unlock(&mu);
    assert(!pthread_join(holder, NULL));
}

static void fill(efs_ino_t ino, struct efs_inode *r)
{
    memset(r, 0, sizeof(*r));
    r->ino = ino;
    r->mode = 0100644;
    r->nlink = 1;
    r->size = CS;
    r->generation = 1; /* the file's: a rewrite keeps it */
    r->content_epoch = srv.epoch;
    r->revision = srv.rev;
    efs_client_epoch_note(ino, r->content_epoch);
}
int efs_client_rpc_getattr(efs_export_id_t x, efs_ino_t ino, struct efs_inode *r) { (void)x; fill(ino, r); return EFS_OK; }
struct efs_conn *efs_client_rpc_getattr_send(efs_ino_t ino, efs_node_id_t *nid)
{
    static char c;
    (void)ino;
    *nid = 1;
    return (struct efs_conn *)&c;
}
int efs_client_rpc_getattr_recv(efs_ino_t ino, efs_node_id_t nid, struct efs_conn *c, struct efs_inode *r)
{
    (void)nid; (void)c;
    fill(ino, r);
    return EFS_OK;
}

/* The members and this mount's idle writer. */
static uint8_t byte_of(uint64_t gen) { return gen == OLD_GEN ? 'O' : gen == NEW_GEN ? 'N' : '?'; }
static int members_fetch;
int stale_model_fetch(uint8_t *buf, uint32_t len, const struct efs_chunk_entry *ce)
{
    __atomic_add_fetch(&members_fetch, 1, __ATOMIC_ACQ_REL);
    if (hook_armed && hook_in_fetch) { /* the shared read never asks the writer cache */
        hook_armed = 0, hook_fired++;
        release_old_reply();
    }
    memset(buf, byte_of(ce->generation), len);
    return EFS_OK;
}
/* client_read_run asks the writer cache after its own lookup and before it takes the row: the "inside" release. */
int efs_dcache_copy(efs_ino_t i, uint32_t c, uint32_t o, uint8_t *p, uint32_t n)
{
    (void)i; (void)c; (void)o; (void)p; (void)n;
    late_point(); /* whole chunk: chunk_get_worker asks this first, after the freshness check, before it copies the row */
    if (hook_armed) {
        hook_armed = 0, hook_fired++;
        release_old_reply();
    }
    return -1;
}
int efs_dcache_copy_unpub(efs_ino_t i, uint32_t c, uint32_t o, uint8_t *p, uint32_t n)
{ (void)i; (void)c; (void)o; (void)p; (void)n; return -1; }
int efs_dcache_copy_kept(efs_ino_t i, uint32_t c, uint32_t o, uint8_t *p, uint32_t n)
{ (void)i; (void)c; (void)o; (void)p; (void)n; return -1; }
int efs_dcache_probe_mark(efs_ino_t i, uint32_t c, uint32_t o, uint32_t n, uint64_t *mark)
{ (void)i; (void)c; (void)o; (void)n; *mark = 0; return -1; }
int efs_dcache_own_aside(efs_ino_t i, uint32_t c, uint32_t n, uint8_t **a) { (void)i; (void)c; (void)n; *a = NULL; return EFS_OK; }
void efs_dcache_aside_paint(const uint8_t *a, uint8_t *d, uint32_t n) { (void)a; (void)d; (void)n; }
int efs_dcache_overlay(efs_ino_t i, uint32_t c, uint8_t *d, uint32_t n) { (void)i; (void)c; (void)d; (void)n; return EFS_OK; }
int efs_dcache_has(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; }
uint64_t efs_dcache_discards(void) { return 0; }
void efs_dcache_yield_extra(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
/* v1.0.0-alpha names the reader's window wait so; its windows are empty here too */
int efs_dcache_put_win_wait(efs_ino_t i, uint32_t cs, uint64_t o, uint64_t n) { (void)i; (void)cs; (void)o; (void)n; return 0; }
uint64_t put_win_mark(void) { return 0; }
int put_win_open_in(efs_ino_t i, uint32_t a, uint32_t b) { (void)i; (void)a; (void)b; return 0; }
int put_win_opened_since(efs_ino_t i, uint32_t c, uint64_t m) { (void)i; (void)c; (void)m; return 0; }
int put_win_wait_ci_mark(efs_ino_t i, uint32_t c, uint64_t m, unsigned ms) { (void)i; (void)c; (void)m; (void)ms; return 0; }
int efs_client_ino_has_unpublished_data(efs_ino_t i) { (void)i; return 0; }
void efs_client_stage_touch(efs_ino_t i) { (void)i; }
int efs_client_stage_is_open(efs_ino_t i) { (void)i; return 0; }
int efs_client_rpc_past_deadline(void) { return 0; }
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
int efs_wait_cancelled(void) { return 0; }
void *efs_buf_alloc_read(uint32_t n) { return malloc(n); }
void efs_buf_free(void *p, uint32_t n) { (void)n; free(p); }
void efs_buf_pressure_progress(void) {}
void *efs_buf_alloc_prefetch(uint32_t n) { return malloc(n); }

void efs_client_rpc_set_deadline_ms(uint64_t ms) { (void)ms; }
uint64_t efs_wait_now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}
uint64_t efs_client_boot_ms(void) { return efs_wait_now_ms(); }
struct efs_metric_scope efs_metric_begin(enum efs_metric id) { struct efs_metric_scope s = {id, 0, 0}; return s; }
void efs_metric_end(struct efs_metric_scope *s) { (void)s; }
static uint8_t out[CS];
static size_t want = 4096;
static int last_rc;
static char first_byte(int strict)
{
    size_t got = 0;
    efs_client_strict_ino = strict ? INO : 0;
    int rc = efs_client_read_open(INO, 0, want, (char *)out, &got);
    efs_client_strict_ino = 0;
    last_rc = rc;
    if (rc != EFS_OK || got != want)
        return 'E';
    for (size_t k = 1; k < got; k++)
        assert(out[k] == out[0]);
    return (char)out[0];
}
static uint64_t row_gen(void)
{
    struct efs_chunk_entry ce;
    return efs_export_get_chunk(&g_client.export, INO, 0, &ce) == EFS_OK ? ce.generation : 0;
}
int merge_base(efs_ino_t ino, uint32_t ci, uint8_t *base, uint32_t len, struct efs_chunk_entry *obs, int *have);
static uint8_t merged[CS];
static struct efs_chunk_entry merged_obs;
static int merged_rc = -1, merged_have;
static void *old_merge(void *a) /* a writer's merge-base fetch, its reply held */
{
    hold_me = 1;
    merged_rc = merge_base(INO, 0, merged, CS, &merged_obs, &merged_have);
    return a;
}
static void rewrite(int truncate)
{
    srv.gen = NEW_GEN;
    srv.rev++;
    if (truncate)
        srv.epoch++;
}

int main(int argc, char **argv)
{
    assert(argc == 7);
    int late = !strcmp(argv[1], "late"), inside = late || !strcmp(argv[1], "inside"), truncate = atoi(argv[2]), strict = atoi(argv[3]);
    int slow = atoi(argv[4]); /* hold past the 200 ms freshness window */
    int reads_first = atoi(argv[5]); /* "between": a read() between the rewrite and the late reply */
    int stamped = atoi(argv[6]); /* the mount gave its rights back after the old request left (delegation.c:388) */
    pthread_mutex_init(&g_client.idx_mu, NULL);
    efs_export_init(&g_client.export, 1, "t");
    g_client.export.chunk_size = CS;
    g_client.export_id = g_client.export.id;
    g_client.conn_pool_size = 16;
    if (!strcmp(argv[1], "fallback"))
        srv.epoch = 0; /* never truncated: read.c's `!inode.content_epoch` */
    struct efs_inode ino;
    fill(INO, &ino);
    assert(efs_export_upsert_inode(&g_client.export, &ino) == 0);

    char warm = first_byte(strict); /* this mount has read the file once */
    if (warm != 'O') {
        fprintf(stderr, "warm read: %c rc=%d fetches=%d pulls=%d\n", warm, last_rc, members_fetch, pulls_sent);
        return 4;
    }
    if (!strcmp(argv[1], "body")) { /* a read-ahead job decodes the old body from the old map; the old object is held */
        efs_rdcache_invalidate(INO, 0);
        rewrite(truncate);
        int fetched = __atomic_load_n(&members_fetch, __ATOMIC_ACQUIRE);
        efs_client_prefetch_open(INO, CS);
        uint8_t probe[16] = {0};
        for (int k = 0; k < 500 && efs_rdcache_copy(INO, 0, 0, probe, sizeof(probe)); k++)
            usleep(10000);
        if (members_fetch == fetched || probe[0] != 'O')
            return fprintf(stderr, "the old body never reached the cache (%d fetches)\n", members_fetch - fetched), 3;
        char g = first_byte(strict);
        printf("body truncate=%d strict=%d: old body cached by a read-ahead job, read()=%s row=%llu\n", truncate, strict,
               g == 'O' ? "OLD" : g == 'N' ? "new" : "error", (unsigned long long)row_gen());
        return g == 'O' ? 1 : 0;
    }
    if (!strcmp(argv[1], "fallback")) { /* the run's second pull fails on a never-truncated file */
        usleep(250000);
        rewrite(0);
        slow_proof = 1, proof_pulls = stamped; /* control (stamped): the first pull of the read already fails */
        want = CS; /* the fallback is the batch path's: a read inside one chunk returns the pull's error */
        char g = first_byte(strict);
        printf("fallback strict=%d: proof slow, next pull fails (%d pulls), read()=%s row=%llu\n", strict, proof_pulls,
               g == 'O' ? "OLD" : g == 'N' ? "new" : "error", (unsigned long long)row_gen());
        if (!stamped && proof_pulls < (strict ? 1 : 2))
            return 3;
        return g == 'O' ? 1 : 0;
    }
    if (!strcmp(argv[1], "merge")) { /* truncate argument: how the row moved past the held reply */
        held = released = 0;
        assert(!pthread_create(&holder, NULL, old_merge, NULL));
        pthread_mutex_lock(&mu);
        while (!held)
            pthread_cond_wait(&cv, &mu);
        pthread_mutex_unlock(&mu);
        rewrite(0);
        if (truncate == 0) /* a later-sent pull installed */
            assert(efs_client_pull_chunks_range(INO, 0, 1) == EFS_OK);
        else if (truncate == 1) /* this mount committed the chunk (K485) */
            efs_client_row_committed(INO, 0);
        else { /* the row left the table */
            pthread_mutex_lock(&g_client.idx_mu);
            efs_client_row_floor_raise(INO);
            assert(efs_export_drop_chunk(&g_client.export, INO, 0));
            pthread_mutex_unlock(&g_client.idx_mu);
        }
        release_old_reply();
        printf("merge row %s: rc=%d base=%c row the image names=%llu\n",
               truncate == 0 ? "newer" : truncate == 1 ? "committed" : "gone", merged_rc, merged[0],
               (unsigned long long)(merged_have ? merged_obs.generation : 0));
        return merged_rc == EFS_OK && merged[0] == 'N' && merged_have && merged_obs.generation == NEW_GEN ? 0 : 1;
    }
    if (!strcmp(argv[1], "refused")) {
        uint8_t probe[16] = {0};
        assert(!efs_rdcache_copy(INO, 0, 0, probe, sizeof(probe)) && probe[0] == 'O'); /* the old body is cached */
        hold_old_reply();
        rewrite(truncate);
        assert(efs_client_pull_chunks_range(INO, 0, 1) == EFS_OK);
        release_old_reply();
        uint64_t row = row_gen();
        int served_old = !efs_rdcache_copy(INO, 0, 0, probe, sizeof(probe)) && probe[0] == 'O';
        char one = first_byte(strict), two = first_byte(strict);
        printf("refused truncate=%d: row=%llu, cached old body served=%d, reads=%c%c\n", truncate,
               (unsigned long long)row, served_old, one, two);
        return row == NEW_GEN && !served_old && one == 'N' && two == 'N' ? 0 : 1;
    }
    usleep(250000);
    hold_old_reply(); /* asked now: the server still has the old generation */
    if (stamped) {
        usleep(1000);
        efs_client_map_opened(INO);
        usleep(1000);
    }
    rewrite(truncate);
    if (slow)
        usleep(250000);

    char got;
    if (inside) {
        if (late)
            want = CS, after_check = 1;
        else
            hook_armed = 1, hook_in_fetch = strict; /* a pool thread fetches: not the thread-local mark */
        got = first_byte(strict);
        if (!hook_fired)
            release_old_reply();
        printf("%s truncate=%d strict=%d slow=%d rights_given_back=%d: read()=%s row=%llu hook=%d\n", argv[1], truncate, strict, slow, stamped,
               got == 'O' ? "OLD" : got == 'N' ? "new" : "error", (unsigned long long)row_gen(), hook_fired);
        if (!hook_fired)
            return 3; /* the arm did not test what it names */
    } else {
        if (reads_first)
            assert(first_byte(strict) == 'N');
        else
            assert(efs_client_pull_chunks_range(INO, 0, 1) == EFS_OK);
        assert(row_gen() == NEW_GEN || (strict && reads_first)); /* a shared read() writes no row */
        release_old_reply();
        uint64_t after = row_gen();
        if (after != NEW_GEN && !(strict && reads_first)) { /* a shared read() writes no row */
            printf("between: the earlier-sent reply replaced the row (%llu)\n", (unsigned long long)after);
            return 1;
        }
        int before = pulls_sent;
        got = first_byte(strict);
        printf("between truncate=%d strict=%d slow=%d read_first=%d: row after the late reply=%llu, next read()=%s, "
               "lookups in it=%d\n", truncate, strict, slow, reads_first, (unsigned long long)after,
               got == 'O' ? "OLD" : got == 'N' ? "new" : "error", pulls_sent - before);
    }
    return got == 'O' ? 1 : 0;
}
'''

MODEL = r'''
int stale_model_fetch(uint8_t *buf, uint32_t len, const struct efs_chunk_entry *ce);
static int fetch_mapping(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len,
                         const struct efs_chunk_entry *ce, int published)
{
    (void)ino; (void)ci; (void)published;
    return stale_model_fetch(buf, len, ce);
}
'''


# write.c's dcache_fetch_merge_base on the real pulls. The stack under it is filled first, so that a member its pull
# leaves unset is never a lucky zero: an unset `refused` is not NULL and its range [rbase, rend) is [0, ~0).
BASE = r'''
#include <string.h>
#include "client_internal.h"
#define BASE_STEP(rc, call) (rc) = (call)
/* macros, not stubs: a call before the pull would write its arguments over the filled stack */
#define cbase_hint(i, c, d) ((void)(i), (void)(c), (void)(d), (uint64_t)0)
static int dcache_trace_on(void) { return 0; }
static int export_chunk_copy(efs_ino_t ino, uint32_t ci, struct efs_chunk_entry *out)
{
    pthread_mutex_lock(&g_client.idx_mu);
    int rc = efs_export_get_chunk(&g_client.export, ino, ci, out);
    pthread_mutex_unlock(&g_client.idx_mu);
    return rc == EFS_OK ? 0 : -1;
}
%s
static __attribute__((noinline)) void fill_stack(void)
{
    volatile uint64_t w[32768]; /* 256 KiB; 8-byte words, so every 8-byte slot reads {0, ~0} as two uint32_t */
    for (unsigned i = 0; i < 32768; i++)
        w[i] = (uint64_t)UINT32_MAX << 32;
}
int merge_base(efs_ino_t ino, uint32_t ci, uint8_t *base, uint32_t len, struct efs_chunk_entry *obs, int *have)
{
    fill_stack();
    return dcache_fetch_merge_base(ino, ci, base, len, obs, have);
}
'''


def build(d, unproven=False, unordered=False):
    read = (root / 'src/client/read.c').read_text()
    if unproven:  # control: read_open_view() proves nothing
        for a, b in (('    if (read_view_paired(ino, off, size, row))', '    if (0)'),
                     ('    return efs_client_pull_chunks_range(ino, (uint32_t)(off / cs),\n',
                      '    return 0 & efs_client_chunk_size() & (uint32_t)(off / cs),\n'
                      '           efs_client_chunk_size() ? EFS_OK : efs_client_pull_chunks_range(ino, (uint32_t)(off / cs),\n')):
            assert read.count(a) == 1, a
            read = read.replace(a, b)
    a = re.search(r'^static int fetch_mapping\([^;{]*\)\s*\{', read, re.M).start()  # the definition
    end = read.index('\n}\n', a) + 3
    (d / 'read_model.c').write_text(read[:a] + MODEL + read[end:])
    (d / 'stubs.c').write_text(STUBS)
    write = (root / 'src/client/write.c').read_text()
    a = write.index('static int dcache_fetch_merge_base(efs_ino_t ino, uint32_t ci, uint8_t *base,\n'
                    '                                    uint32_t len, struct efs_chunk_entry *obs,\n'
                    '                                    int *have_obs)\n{')
    (d / 'base.c').write_text(BASE % write[a:write.index('\n}\n', a) + 3])
    inc = ['-I' + str(root / p) for p in ('include', 'src/common', 'src/client', 'deps/blake3')]
    cc = shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-D_GNU_SOURCE', '-pthread'] + inc
    ops = root / 'src/client/ops.c'
    if unordered:  # control: a row does not keep its request's number, as before K560
        a = 'recs[i].chunk_index, asked, 0);'
        text = ops.read_text()
        assert text.count(a) == 1
        ops = d / 'ops.c'
        ops.write_text(text.replace(a, 'recs[i].chunk_index, have ? 0 : floor, 0);'))
    objs = []
    for src in (d / 'read_model.c', ops, d / 'stubs.c', d / 'base.c', root / 'src/meta/metadata.c',
                root / 'src/common/common.c'):
        obj = d / (src.stem + '.o')
        subprocess.run(cc + ['-w', '-c', str(src), '-o', str(obj)], check=True)
        objs.append(str(obj))
    # every symbol nothing defines aborts with its name, so a path that needs a model says which
    link = cc + objs
    r = subprocess.run(link + ['-o', str(d / 'test')], capture_output=True, text=True)
    if r.returncode:
        mac = platform.system() == 'Darwin'
        missing = []
        for line in r.stderr.splitlines():
            if mac and line.startswith('  "') and '", referenced from' in line:
                missing.append(line.split('"')[1][1:])
            elif not mac and 'undefined reference to' in line:
                missing.append(line.split('undefined reference to ')[1].strip("`'"))
        missing = sorted(set(missing))
        assert missing, r.stderr[-2000:]
        (d / 'aborts.c').write_text('#include <stdio.h>\n#include <stdlib.h>\n' + ''.join(
            'void %s(void) { fputs("unmodelled: %s\\n", stderr); abort(); }\n' % (n, n) for n in missing))
        subprocess.run(cc + ['-w', '-c', str(d / 'aborts.c'), '-o', str(d / 'aborts.o')], check=True)
        subprocess.run(link + [str(d / 'aborts.o'), '-o', str(d / 'test')], check=True)
    return str(d / 'test')


ARMS = [('between', t, s, slow, rf, 0) for t in (0, 1) for s in (0, 1) for slow in (0, 1) for rf in (0, 1)] + \
       [('inside', t, s, slow, 0, g) for t in (0, 1) for s in (0, 1) for slow in (0, 1) for g in (0, 1)] + \
       [('late', t, 0, slow, 0, g) for t in (0, 1) for slow in (0, 1) for g in (0, 1)] + \
       [('body', t, 0, 0, 0, 0) for t in (0, 1)] + [('refused', t, 0, 0, 0, 0) for t in (0, 1)] + [('merge', t, 0, 0, 0, 0) for t in (0, 1, 2)] + [('fallback', 0, s, 0, 0, 0) for s in (0, 1)]

with tempfile.TemporaryDirectory(prefix='efs-stale-pull-') as tmp:
    exe = build(Path(tmp))
    bad = 0
    (Path(tmp) / 'unordered').mkdir()
    old = build(Path(tmp) / 'unordered', unordered=True)
    r = subprocess.run(wrap() + [old, 'late', '0', '0', '1', '0', '1'], capture_output=True, text=True, timeout=30)
    print('control, rows without the request number: %s' % ('OLD, as required' if r.returncode == 1 else
                                                         'FAIL rc=%d %s' % (r.returncode, r.stdout + r.stderr[-300:])))
    bad |= r.returncode != 1
    (Path(tmp) / 'unproven').mkdir()
    r = subprocess.run(wrap() + [build(Path(tmp) / 'unproven', unproven=True), 'fallback', '0', '0', '0', '0', '1'],
                       capture_output=True, text=True, timeout=30)
    print('control, fallback with no proof: %s' % ('OLD, as required' if r.returncode == 1 else
                                                  'FAIL rc=%d %s' % (r.returncode, r.stdout + r.stderr[-300:])))
    bad |= r.returncode != 1
    # the arms mostly sleep on their holds and share nothing: run them side by side
    with ThreadPoolExecutor(8) as pool:
        ran = list(pool.map(lambda arm: subprocess.run(wrap() + [exe] + [str(x) for x in arm], capture_output=True,
                                                       text=True, timeout=30), ARMS))
    for arm, r in zip(ARMS, ran):
        print(r.stdout.strip() or '%s: no result' % (arm,))
        if r.returncode:
            bad = 1
            print('  FAIL rc=%d %s' % (r.returncode, r.stderr.strip()[-300:]))
    print('stale pull order: %s' % ('FAIL' if bad else 'PASS'))
    sys.exit(bad)
