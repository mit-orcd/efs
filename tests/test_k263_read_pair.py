#!/usr/bin/env python3
"""K263: a cached sequential read asks GETATTR and GETCHUNKS at the same time, and never mixes two views.

Compiles read_open_view() and what stands before it from src/client/read.c. Each RPC costs one tick of a fake clock
from the moment it is sent, so the ticks of one call are its serial waits: 2 before the change, 1 after.
"""
from pathlib import Path
import subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/read.c').read_text()
a = s.index('static int read_round_check(')
b = s.index('\n}', s.index('static int read_open_view(')) + 2

code = r'''
#include "client_internal.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>

struct efs_client g_client;
__thread efs_ino_t efs_client_strict_ino;
static uint32_t data_chunk_size(void) { return 131072; }
#define MIB 1048576ull

/* The server: one row; each view of it can be made to differ. */
struct view { uint64_t size, epoch, gen; };
static const struct view first = {8 * MIB, 3, 7};
static __thread struct view attr_view, serial_view; /* paired GETATTR; the serial fallback */
static __thread uint64_t map_epoch;                 /* authority epoch of the GETCHUNKS reply */
static __thread int attr_rc, map_rc, send_fail, serial_rc, unpublished, leased;
static __thread uint64_t stamp, seen, now, arrives;
static __thread int sends, recvs, serials, pulls;
static __thread uint32_t pull_end;
static __thread char held;

static void fill(struct efs_inode *r, const struct view *v)
{
    memset(r, 0, sizeof(*r));
    r->size = v->size;
    r->content_epoch = v->epoch;
    r->generation = v->gen;
    if (v->epoch > seen)
        seen = v->epoch;
}
int efs_client_data_view(efs_ino_t n, struct efs_inode *r)
{
    (void)n;
    serials++;
    now++;
    if (serial_rc)
        return serial_rc;
    fill(r, &serial_view);
    return EFS_OK;
}
struct efs_conn *efs_client_rpc_getattr_send(efs_ino_t n, efs_node_id_t *nid)
{
    (void)n;
    *nid = 1;
    if (send_fail)
        return NULL;
    sends++;
    arrives = now + 1;
    return (struct efs_conn *)&held;
}
int efs_client_rpc_getattr_recv(efs_ino_t n, efs_node_id_t nid, struct efs_conn *c, struct efs_inode *r)
{
    (void)n;
    assert(nid == 1 && c == (struct efs_conn *)&held);
    recvs++;
    if (now < arrives)
        now = arrives;
    if (attr_rc)
        return attr_rc;
    fill(r, &attr_view);
    return EFS_OK;
}
int efs_client_pull_chunks_range(efs_ino_t n, uint32_t lo, uint32_t hi)
{
    (void)n;
    assert(lo < hi);
    pulls++;
    pull_end = hi;
    now++;
    if (map_rc)
        return map_rc;
    if (map_epoch > seen)
        seen = map_epoch;
    return EFS_OK;
}
int efs_client_epoch_seen(efs_ino_t n, uint64_t *e) { (void)n; *e = seen; return EFS_OK; }
int efs_client_ino_has_unpublished_data(efs_ino_t n) { (void)n; return unpublished; }
uint64_t efs_client_map_open_stamp(efs_ino_t n) { (void)n; return stamp; }
void efs_client_map_opened(efs_ino_t n) { (void)n; stamp++; }
int efs_client_stage_is_open(efs_ino_t n) { (void)n; return leased; }
int efs_client_stat_local(efs_ino_t n, struct efs_inode *r) { (void)n; fill(r, &first); r->nlink = 0; return EFS_OK; }
int efs_client_stat_refresh(efs_ino_t n, struct efs_inode *r) { return efs_client_stat_local(n, r); }
int efs_export_get_chunk(struct efs_export *e, efs_ino_t n, uint32_t ci, struct efs_chunk_entry *r)
{ (void)e; (void)n; (void)ci; (void)r; return -1; }
''' + s[a:b] + r'''

static __thread efs_ino_t ino = 42;
static __thread struct efs_inode row;
static __thread int was_leased;

/* A reader that has read [0, 1 MiB) of an 8 MiB file once; then everything is quiet. */
static void warm(void)
{
    attr_view = serial_view = first;
    map_epoch = first.epoch;
    attr_rc = map_rc = send_fail = serial_rc = unpublished = leased = 0;
    stamp++;
    seen = 0;
    assert(read_open_view(ino, 0, MIB, &row, &was_leased) == EFS_OK);
    now = 0;
    sends = recvs = serials = pulls = 0;
}
static int next(uint64_t off) { return read_open_view(ino, off, MIB, &row, &was_leased); }
/* The pair was asked and refused, and the serial sequence answered. */
static void refused(void)
{
    assert(next(MIB) == EFS_OK && sends == 1 && recvs == 1 && serials == 1);
    assert(row.size == serial_view.size && row.content_epoch == serial_view.epoch);
}

static void cases(void)
{
    warm();
    assert(next(MIB) == EFS_OK);
    printf("cached sequential read: %llu serial waits\n", (unsigned long long)now);
    assert(now == 1 && sends == 1 && recvs == 1 && !serials && pulls == 1 && pull_end == 16 && row.size == first.size);

    /* Kept serial: first read after an open, unpublished data, a range reaching past the known size, shared mode. */
    warm(); stamp++; assert(next(MIB) == EFS_OK && !sends && serials == 1 && now == 2);
    warm(); unpublished = 1; assert(next(MIB) == EFS_OK && !sends && serials == 1);
    warm(); efs_client_strict_ino = ino; assert(next(MIB) == EFS_OK && !sends); efs_client_strict_ino = 0;
    /* A peer appended: only the serial order (size, then mappings) may read past the old end. */
    warm(); attr_view.size = serial_view.size = 9 * MIB;
    assert(next(8 * MIB) == EFS_OK && !sends && serials == 1 && pull_end == 72 && row.size == 9 * MIB);
    assert(next(7 * MIB) == EFS_OK && sends == 1 && serials == 1); /* and the new size is known now */

    /* Growth between the two replies leaves a range inside the known size as it was. */
    warm(); attr_view.size = 9 * MIB; assert(next(MIB) == EFS_OK && !serials && row.size == 9 * MIB);

    /* Truncate before GETATTR: shorter size, new epoch. The serial sequence clamps, and ends at EOF. */
    warm(); attr_view = serial_view = (struct view){MIB + 131072, 4, 7};
    refused(); assert(pull_end == 9);
    warm(); attr_view = serial_view = (struct view){0, 4, 7};
    refused(); assert(pulls == 1);
    /* Truncate (and regrowth) seen by GETCHUNKS only: GETATTR was answered first. */
    warm(); map_epoch = 4; serial_view.epoch = 4; refused();
    /* Truncate and regrowth seen by GETATTR only. */
    warm(); attr_view.epoch = serial_view.epoch = 4; refused();
    /* A size below the range in an unchanged epoch is not trusted either. */
    warm(); attr_view.size = serial_view.size = MIB; refused();
    warm(); attr_view.gen = serial_view.gen = 8; refused();

    /* Either call fails: the serial sequence decides what read() gets. */
    warm(); map_rc = EFS_ERR_BUSY;
    assert(next(MIB) == EFS_ERR_BUSY && sends == 1 && recvs == 1 && serials == 1);
    warm(); attr_rc = EFS_ERR_NET; refused();
    warm(); send_fail = 1; assert(next(MIB) == EFS_OK && !recvs && serials == 1);
    warm(); attr_rc = serial_rc = EFS_ERR_NOT_FOUND;
    assert(next(MIB) == EFS_ERR_NOT_FOUND && recvs == 1);
    warm(); attr_rc = serial_rc = EFS_ERR_NOT_FOUND; leased = 1;
    assert(next(MIB) == EFS_OK && was_leased && recvs == 1);

    /* A pool too small to hold a second connection per pair stays serial. */
    int pool = g_client.conn_pool_size;
    g_client.conn_pool_size = 2; warm(); assert(next(MIB) == EFS_OK && !sends && serials == 1);
    g_client.conn_pool_size = pool;
}

static void *reader(void *arg)
{
    ino = 100 + (efs_ino_t)(uintptr_t)arg % 2 * 64; /* two files, one slot */
    for (int i = 0; i < 2000; i++) {
        warm();
        assert(next(MIB) == EFS_OK && sends == recvs);
    }
    return NULL;
}

int main(void)
{
    pthread_mutex_init(&g_client.idx_mu, NULL);
    g_client.conn_pool_size = 64;
    cases();
    pthread_t t[4];
    for (int i = 0; i < 4; i++)
        assert(!pthread_create(&t[i], NULL, reader, (void *)(uintptr_t)i));
    for (int i = 0; i < 4; i++)
        pthread_join(t[i], NULL);
    assert(!read_pairs);
    return 0;
}
'''
if 'read_pairs' not in s:      # unchanged source: report the count that makes this fail
    code = code.replace('    assert(!read_pairs);\n', '')
with tempfile.TemporaryDirectory(prefix='efs-k263-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = p.with_suffix('')
    subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wno-unused-function', *cflags(),
                    '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), '-o', str(exe)], check=True)
    subprocess.run([*wrap(), str(exe)], check=True, timeout=60)
print('k263 read pair: one wait per cached read; truncate, epoch, error and first-read cases fall back PASS')
