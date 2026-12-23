#!/usr/bin/env python3
"""W77 client publication units: the production unit tracker and REPORT
shaping (src/client/write.c) compiled against mocked put/dcache state.

A multi-chunk write is one unit, merged with every unit it shares a chunk
with; a merge past EFS_PUB_UNIT_MAX asks for a drain. A REPORT carries a
unit only whole (adjacent records joined by UNIT_NEXT) when no write holds
it and every chunk's record names its newest landed object; otherwise the
whole unit is held back for re-marking. Only the carried, unchanged unit
retires after success."""
from pathlib import Path
import os, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap, timeout
import unit_block

root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/write.c').read_text()
block = unit_block.block(s)
assert 'efs_client_unit_begin' in block and 'report_units_shape' in block

code = r'''
#include "client_internal.h"
#include <assert.h>
#include <pthread.h>
static unsigned pressure_notifications;
void efs_buf_pressure_progress(void){pressure_notifications++;}
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define CS 131072u
static uint32_t data_chunk_size(void) { return CS; }
static uint64_t deadline;
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
/* Mocked chunk state: newest landed object, settledness. */
struct put_id { efs_ino_t ino; uint32_t ci; uint64_t gen; };
struct dcache_ent { int dirty, stalled; uint64_t snap_seq, object_seq, object_gen, committed_object, committed_seq; };
static pthread_mutex_t g_putid_mu = PTHREAD_MUTEX_INITIALIZER, g_dmu = PTHREAD_MUTEX_INITIALIZER;
static struct put_id g_put[1024];
static struct dcache_ent g_ent[1024];
static int g_has_ent[1024];
static struct put_id *putid_find(efs_ino_t ino, uint32_t ci)
{ return (ino == 7 || ino >= 100) && ci < 1024 && g_put[ci].gen ? &g_put[ci] : NULL; }
static void dcache_ensure(void) {}
static uint32_t dcache_slot(efs_ino_t ino, uint32_t ci) { (void)ino; return ci; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &g_dmu; }
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t ino, uint32_t ci)
{ (void)s; return ino == 7 && ci < 1024 && g_has_ent[ci] ? &g_ent[ci] : NULL; }
static unsigned marks;
void efs_client_mark_chunk_dirty(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; marks++; }
void efs_client_mark_ino_dirty(efs_ino_t ino) { (void)ino; }
static __attribute__((unused)) int report_drop_chunk(efs_ino_t i, uint32_t c, int d, uint32_t *n, uint64_t *b, uint32_t *k)
{ (void)i; (void)c; (void)d; (void)n; (void)b; (void)k; assert(0); return 0; } /* no byte is lost here */
static __attribute__((unused)) uint32_t report_drop_rest(efs_ino_t i, uint32_t *n, uint64_t *b, uint32_t *k)
{ (void)i; (void)n; (void)b; (void)k; assert(0); }
void efs_client_map_opened(efs_ino_t i) { (void)i; }
uint64_t efs_client_lost_byte(efs_ino_t i) { (void)i; return UINT64_MAX; }
''' + unit_block.gate(s) + block + r'''
static struct efs_unit_writer writers[8];
#define BEGIN(n, off, len) efs_client_unit_begin(7, off, len, &writers[n])
#define END(n, off, len) efs_client_unit_end(7, off, len, &writers[n])
static struct efs_chunk_rec rec(efs_ino_t ino, uint32_t ci, uint64_t gen)
{ struct efs_chunk_rec r; memset(&r, 0, sizeof(r)); r.ino = ino; r.chunk_index = ci; r.chunk_generation = gen; return r; }
static void landed(uint32_t ci, uint64_t gen) { g_put[ci].ino = 7; g_put[ci].ci = ci; g_put[ci].gen = gen; }
static uint32_t shape(struct efs_chunk_rec *r, uint64_t *seq, uint32_t n,
                      struct unit_sent **sent, uint32_t *ns, struct report_held **held, uint32_t *nh)
{ assert(report_units_shape(r, seq, &n, sent, ns, held, nh) == EFS_OK); return n; }
int main(void)
{
    struct efs_chunk_rec r[8]; uint64_t seq[8] = {0};
    struct unit_sent *sent = NULL; struct report_held *held = NULL; uint32_t ns = 0, nh = 0, n;

    /* A one-chunk write is no unit; a two-chunk write is one. */
    assert(BEGIN(0, 10, 100) == EFS_OK && !unit_find(7, 0) && !g_unit_writers);
    assert(BEGIN(0, CS - 10, 20) == EFS_OK);
    struct unit_ino *u = unit_find(7, 0);
    assert(u && u->n == 1 && u->span[0].lo == 0 && u->span[0].hi == 1 && u->span[0].writers == 1);
    /* A write sharing chunk 1 joins it; one sharing nothing is separate. */
    assert(BEGIN(1, CS + 5, CS) == EFS_OK);
    assert(u->n == 1 && u->span[0].lo == 0 && u->span[0].hi == 2 && u->span[0].writers == 2);
    assert(BEGIN(2, 10 * (uint64_t)CS, 2 * CS) == EFS_OK && u->n == 2);
    /* Past the cap: publish first. A refused write is no writer. */
    assert(BEGIN(3, 2 * (uint64_t)CS, 70 * (uint64_t)CS) == EFS_OK && u->n == 2 && g_unit_writers == &writers[2]);
    assert(BEGIN(3, 2 * (uint64_t)CS + 1, 63 * (uint64_t)CS) == EFS_ERR_AGAIN && g_unit_writers == &writers[2]);

    /* Held: chunks 0..2 still have a writer. */
    landed(0, 0xA); landed(1, 0xB); landed(2, 0xC);
    r[0] = rec(7, 5, 0x5); r[1] = rec(7, 2, 0xC); r[2] = rec(7, 0, 0xA); r[3] = rec(7, 1, 0xB);
    n = shape(r, seq, 4, &sent, &ns, &held, &nh);
    assert(n == 1 && r[0].chunk_index == 5 && ns == 0 && nh == 3);
    report_units_remark(held, nh); assert(marks == 3); free(held); held = NULL; nh = 0;
    deadline = 1; assert(unit_wait_idle(7) == EFS_ERR_BUSY); deadline = 0;
    assert(unit_wait_idle(8) == EFS_OK);
    END(0, CS - 10, 20);assert(!pressure_notifications);
    END(1, CS + 5, CS);assert(pressure_notifications==1);
    assert(u->span[0].writers == 0 && g_unit_writers == &writers[2] && !writers[2].next);

    /* Held: chunk 1 has a PUT in flight (the record names an older object). */
    g_has_ent[1] = 1; g_ent[1].snap_seq = 2; g_ent[1].object_seq = 1;
    r[0] = rec(7, 5, 0x5); r[1] = rec(7, 2, 0xC); r[2] = rec(7, 0, 0xA); r[3] = rec(7, 1, 0xB);
    n = shape(r, seq, 4, &sent, &ns, &held, &nh);
    assert(n == 1 && nh == 3); free(held); held = NULL; nh = 0;
    g_ent[1].object_seq = 2;
    /* Held: a newer object of chunk 1 landed after the record was built. */
    landed(1, 0xBB);
    r[0] = rec(7, 5, 0x5); r[1] = rec(7, 2, 0xC); r[2] = rec(7, 0, 0xA); r[3] = rec(7, 1, 0xB);
    n = shape(r, seq, 4, &sent, &ns, &held, &nh);
    assert(n == 1 && nh == 3); free(held); held = NULL; nh = 0;
    /* Held: chunk 1 landed but this REPORT has no record of it. */
    r[0] = rec(7, 5, 0x5); r[1] = rec(7, 2, 0xC); r[2] = rec(7, 0, 0xA);
    n = shape(r, seq, 3, &sent, &ns, &held, &nh);
    assert(n == 1 && nh == 2); free(held); held = NULL; nh = 0;

    /* Whole: adjacent, ordered, joined; records outside units first. */
    r[0] = rec(7, 5, 0x5); r[1] = rec(7, 2, 0xC); r[2] = rec(7, 0, 0xA); r[3] = rec(7, 1, 0xBB);
    seq[1] = 22; seq[2] = 20; seq[3] = 21;
    n = shape(r, seq, 4, &sent, &ns, &held, &nh);
    assert(n == 4 && nh == 0 && ns == 1 && sent[0].lo == 0 && sent[0].hi == 2);
    assert(r[0].chunk_index == 5 && !(r[0].publish_flags & EFS_CHUNK_REC_F_UNIT_NEXT));
    assert(r[1].chunk_index == 0 && seq[1] == 20 && (r[1].publish_flags & EFS_CHUNK_REC_F_UNIT_NEXT));
    assert(r[2].chunk_index == 1 && seq[2] == 21 && (r[2].publish_flags & EFS_CHUNK_REC_F_UNIT_NEXT));
    assert(r[3].chunk_index == 2 && seq[3] == 22 && !(r[3].publish_flags & EFS_CHUNK_REC_F_UNIT_NEXT));
    /* A write merging after the shape keeps the unit after success. */
    struct unit_sent kept = sent[0];
    assert(BEGIN(4, 2 * (uint64_t)CS + 1, CS) == EFS_OK);
    report_units_published(&kept, 1);
    assert(u->n == 2);
    END(4, 2 * (uint64_t)CS + 1, CS);
    /* The carried, unchanged unit retires. */
    landed(3, 0xD);
    r[0] = rec(7, 0, 0xA); r[1] = rec(7, 1, 0xBB); r[2] = rec(7, 2, 0xC); r[3] = rec(7, 3, 0xD);
    n = shape(r, seq, 4, &sent, &ns, &held, &nh);
    assert(n == 4 && ns == 1 && sent[0].hi == 3);
    report_units_published(sent, ns);
    assert(u->n == 1 && u->span[0].lo == 10);
    /* An idle unit with nothing left to publish retires at the next shape. */
    END(2, 10 * (uint64_t)CS, 2 * CS);
    assert(!g_unit_writers && unit_wait_idle(0) == EFS_OK);
    memset(g_put, 0, sizeof(g_put));
    r[0] = rec(7, 5, 0x5);
    n = shape(r, seq, 1, &sent, &ns, &held, &nh);
    assert(n == 1 && u->n == 0);
    /* K201: a dead unit (a chunk of it was given up). No shape carries it, whatever its records say, and a REPORT
     * that framed it before does not retire it. No write joins it while a chunk of it is unpublished: it is refused
     * and publishes first; so is a one-chunk write into it. Another range is not held up. Once nothing is left of
     * it, the write forms its own. */
    memset(g_has_ent, 0, sizeof(g_has_ent));
    assert(BEGIN(5, 0, 2 * CS) == EFS_OK); END(5, 0, 2 * CS);
    landed(0, 0x20); landed(1, 0x21);
    r[0] = rec(7, 0, 0x20); r[1] = rec(7, 1, 0x21);
    n = shape(r, seq, 2, &sent, &ns, &held, &nh);
    assert(n == 2 && ns == 1 && u->n == 1);
    u->span[0].dead = 1; g_unit_dead++; /* what unit_kill does */
    report_units_published(sent, ns); assert(u->n == 1);
    r[0] = rec(7, 0, 0x20); r[1] = rec(7, 1, 0x21);
    n = shape(r, seq, 2, &sent, &ns, &held, &nh);
    assert(n == 0 && ns == 0 && nh == 2 && u->n == 1); free(held); held = NULL; nh = 0;
    assert(BEGIN(5, CS + 5, CS) == EFS_ERR_AGAIN && u->n == 1 && u->span[0].hi == 1 && !g_unit_writers);
    assert(BEGIN(6, 8 * (uint64_t)CS, 2 * CS) == EFS_OK && u->n == 2); END(6, 8 * (uint64_t)CS, 2 * CS);
    assert(BEGIN(5, CS + 5, 10) == EFS_ERR_AGAIN && u->n == 2 && !g_unit_writers);
    assert(BEGIN(5, 20 * (uint64_t)CS, 10) == EFS_OK && !g_unit_writers);
    assert(efs_client_unit_begin(8, 10, 10, &writers[5]) == EFS_OK && !unit_find(8, 0));
    memset(g_put, 0, sizeof(g_put));
    assert(BEGIN(5, CS + 5, 10) == EFS_OK && u->n == 1 && !g_unit_dead && !g_unit_writers);
    assert(BEGIN(5, CS + 5, CS) == EFS_OK && u->n == 2);
    for (uint32_t k = 0; k < u->n; k++) assert(!u->span[k].dead && u->span[k].lo != 0);
    END(5, CS + 5, CS);
    /* K190 piece C: a REPORT carries the units of at most 768 records files, each file whole, in inode order; the other files'
     * records are held, and the next shape carries them. */
    {
        enum { FILES = 500 };
        static struct efs_chunk_rec many[2 * FILES + 6]; static uint64_t manyseq[2 * FILES + 6];
        struct efs_unit_writer w = {0};
        landed(0, 0xA); landed(1, 0xB); landed(10, 0xC); landed(11, 0xD);
        for (uint32_t f = 0; f < FILES; f++) {
            assert(efs_client_unit_begin(100 + f, 0, 2 * CS, &w) == EFS_OK);
            efs_client_unit_end(100 + f, 0, 2 * CS, &w);
            many[2 * f] = rec(100 + f, 0, 0xA); many[2 * f + 1] = rec(100 + f, 1, 0xB);
        }
        /* The first and the 256th file have a second unit: a file counts once, and goes whole. */
        uint32_t nrec = 2 * FILES;
        for (uint32_t f = 0; f < FILES; f += f ? 125 : 255) { /* files 0, 255 and 380 (the last that fits) */
            assert(efs_client_unit_begin(100 + f, 10 * (uint64_t)CS, 2 * CS, &w) == EFS_OK);
            efs_client_unit_end(100 + f, 10 * (uint64_t)CS, 2 * CS, &w);
            many[nrec++] = rec(100 + f, 10, 0xC); many[nrec++] = rec(100 + f, 11, 0xD);
        }
        free(sent); sent = NULL; ns = 0; nh = 0;
        t_shape_capped = 0;
        n = shape(many, manyseq, nrec, &sent, &ns, &held, &nh);
        assert(t_shape_capped == 1); /* the background REPORT asks for the next round */
        assert(ns == 381 + 3 && n == 768 && nh == 2 * (FILES - 381));
        assert(sent[257].ino == 100 + 255 && held[0].ino == 100 + 381 && held[nh - 1].ino == 100 + FILES - 1);
        assert((many[0].publish_flags & EFS_CHUNK_REC_F_UNIT_NEXT) && !(many[1].publish_flags & EFS_CHUNK_REC_F_UNIT_NEXT) ); { int found = 0; for (uint32_t k = 0; k < n; k++) found |= many[k].ino == 100 + 255 && many[k].chunk_index == 11; assert(found); }
        report_units_published(sent, ns);
        free(sent); sent = NULL; ns = 0; free(held); held = NULL; nh = 0;
        for (uint32_t f = 381; f < FILES; f++) { many[2 * (f - 381)] = rec(100 + f, 0, 0xA); many[2 * (f - 381) + 1] = rec(100 + f, 1, 0xB); }
        t_shape_capped = 0;
        n = shape(many, manyseq, 2 * (FILES - 381), &sent, &ns, &held, &nh);
        assert(ns == FILES - 381 && n == 2 * (FILES - 381) && nh == 0 && !t_shape_capped);
        free(sent); sent = NULL; ns = 0;
    }
    /* A first file above the cap goes alone and whole; the next file waits for the following REPORT. */
    {
        enum { BIG = 832 };
        static struct efs_chunk_rec big[BIG + 2]; static uint64_t bigseq[BIG + 2];
        struct efs_unit_writer w = {0};
        free(sent); sent = NULL; ns = 0; free(held); held = NULL; nh = 0;
        for (uint32_t ci = 20; ci < 20 + BIG; ci++) { landed(ci, 0xE); big[ci - 20] = rec(5000, ci, 0xE); }
        landed(0, 0xA); landed(1, 0xB);
        for (uint32_t k = 0; k < BIG / 64; k++) { /* a unit spans at most EFS_PUB_UNIT_MAX chunks: 13 of them */
            uint64_t off = (20 + 64 * (uint64_t)k) * CS;
            assert(efs_client_unit_begin(5000, off, 64 * (uint64_t)CS, &w) == EFS_OK);
            efs_client_unit_end(5000, off, 64 * (uint64_t)CS, &w);
        }
        assert(efs_client_unit_begin(5001, 0, 2 * CS, &w) == EFS_OK);
        efs_client_unit_end(5001, 0, 2 * CS, &w);
        big[BIG] = rec(5001, 0, 0xA); big[BIG + 1] = rec(5001, 1, 0xB);
        t_shape_capped = 0;
        n = shape(big, bigseq, BIG + 2, &sent, &ns, &held, &nh);
        assert(ns == BIG / 64 && sent[0].ino == 5000 && sent[ns - 1].ino == 5000 && n == BIG && nh == 2 && held[0].ino == 5001 && t_shape_capped);
    }
    free(sent); free(held);
    puts("publication units: merge, cap, hold, whole-unit framing, retirement and dead units PASS");
    return 0;
}
'''
assert 'if (rc == EFS_ERR_AGAIN && !sync && t_shape_capped)\n            meta_flush_enqueue_in(0, 10);' in s
# K190 piece C: the unmount drain ends only when nothing is dirty and no REPORT is in flight, waits on the slots and
# gives up after no progress (source check; the mounted proof is tests/test_k190_unmount_hold.py).
m = (root / 'src/client/efs_fuse/main.c').read_text()
assert 'efs_client_drain_wait(&dw, data_left,' in m and 'usleep' not in m.split('efs_stop_phase("draining"')[1][:2500]
assert 'efs_client_shutdown_unstored()' in m and 'efs_wait_scope_enter(&scope, 0);' in m.split('efs_stop_phase("draining"')[1][:600]
assert 'UNMOUNT DATA LOSS: %s (%s)' in m and 'efs_client_shutdown_meta_unstored()' in m and 'unmount_unclean(g_drain_gave_up)' not in m
# The bytes may already have answered EIO to fsync()/close(), so the line must not say they were never reported.
assert ('writes are gone, whether or not fsync() or close() "\n                "already answered an error for them' in m
        and 'never reported' not in m)
assert 'if (!inflight && !g_idirty_n && !g_client.meta_dirty && !failed) {' in s and 'efs_wait_cond(&w, &pub_cv,' in s.split('int efs_client_drain_wait')[1]
assert 'g_shutdown_unstored = rc == EFS_OK ? 0 : report_unstored_locked(&inflight);' in s and 'int left = g_idirty_n > 0 || g_client.meta_dirty;' in s
with tempfile.TemporaryDirectory(prefix='efs-pub-units-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p),
                    str(root / 'src/client/progress.c'), '-o', str(p.with_suffix(''))], check=True)
    run = subprocess.run(wrap() + [str(p.with_suffix(''))], timeout=timeout(10), capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-1500:]
    out = run.stdout
    print(out.strip())
