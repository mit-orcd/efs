#!/usr/bin/env python3
"""clientflush piece 5b (K249): what the flush record adds to a fsync()/close() flush with no failure.

With no failure of a set chunk, the call is devel's body (round 1) plus put_win_flush_begin, the capture
(dcache_flush_capture: the inode's windows, each shard's dirty list under its mutex, the windows again), one
put_win_flush_next and put_win_flush_end. This times that addition with the REAL dcache_flush_capture (cut out of
write.c) and the REAL put_window.c, beside the REAL dcache_dirty_cis_of over the same dirty lists: the listing each
pass of round 1 already runs (at least once per call), as the existing cost. The cache is 64 shards of minimal entries.

Rows: few (4 dirty chunks of the file), many (65,536 dirty chunks of the file), few_beside (4 of the file while
65,536 dirty chunks belong to other inodes: the capture walks every shard's whole dirty list).
A source without the record (before: WRITER_TEST_SOURCE/PUT_WINDOW_SOURCE of a3fde9209) times the listing only.
Built as the product: -O3 -march=native. One copy per run; run eight at once for the gate's load (see the page).
Usage: flush_record_cost.py [ROUNDS]   prints one line per row: listing and record, median ns per call
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
write = Path(os.environ.get('WRITER_TEST_SOURCE', root / 'src/client/write.c')).read_text()
put_window = os.environ.get('PUT_WINDOW_SOURCE', str(root / 'src/client/put_window.c'))
rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 15


def function(name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', write, re.M)
    if not m:
        return ''
    return write[m.start():write.index('\n}', m.end()) + 2]


record = function('dcache_flush_capture')
source = r'''
#include "client_internal.h"
#include "put_window.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define DCACHE_SHARDS 64
struct dcache_ent { efs_ino_t ino; uint32_t ci; int dirty; uint8_t *data; struct dcache_ent *dirty_next; };
static struct { pthread_mutex_t shard[DCACHE_SHARDS]; struct dcache_ent *dirty_head[DCACHE_SHARDS]; } g_dcache;
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
uint64_t efs_net_deadline_ms(void) { return 0; }
void efs_buf_pressure_progress(void) {}
void efs_buf_pressure_renew(void) {}
''' + function('cmp_u32') + function('dcache_dirty_cis_of') + record + r'''
static uint8_t body[1];
static struct dcache_ent *ents;
static void fill(uint32_t mine, uint32_t others)
{
    free(ents);
    ents = calloc(mine + others, sizeof(*ents));
    memset(g_dcache.dirty_head, 0, sizeof(g_dcache.dirty_head));
    for (uint32_t i = 0; i < mine + others; i++) {
        struct dcache_ent *e = &ents[i];
        e->ino = i < mine ? 1 : 2 + i % 7;
        e->ci = i < mine ? i : i - mine;
        e->dirty = 1;
        e->data = body;
        uint32_t sh = (uint32_t)((e->ino * 31 + e->ci) % DCACHE_SHARDS);
        e->dirty_next = g_dcache.dirty_head[sh];
        g_dcache.dirty_head[sh] = e;
    }
}
static uint64_t ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec; }
static int cmp64(const void *a, const void *b) { uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b; return x < y ? -1 : x > y; }
static uint64_t median(uint64_t *v, int n) { qsort(v, (size_t)n, sizeof(*v), cmp64); return v[n / 2]; }
int main(int argc, char **argv)
{
    int R = atoi(argv[1]);
    for (int sh = 0; sh < DCACHE_SHARDS; sh++) pthread_mutex_init(&g_dcache.shard[sh], NULL);
    static const struct { const char *name; uint32_t mine, others; } rows[] = {
        {"few", 4, 0}, {"many", 65536, 0}, {"few_beside", 4, 65536}};
    for (unsigned k = 0; k < 3; k++) {
        fill(rows[k].mine, rows[k].others);
        uint32_t reps = rows[k].mine + rows[k].others > 1000 ? 20 : 20000;
        uint64_t *lv = calloc((size_t)R, sizeof(*lv)), *rv = calloc((size_t)R, sizeof(*rv));
        for (int r = 0; r < R; r++) {
            uint64_t t0 = ns();
            for (uint32_t i = 0; i < reps; i++) {
                uint32_t *cis = NULL;
                int n = dcache_dirty_cis_of(1, &cis);
                if (n != (int)rows[k].mine) abort();
                free(cis);
            }
            lv[r] = (ns() - t0) / reps;
#ifdef HAVE_RECORD
            t0 = ns();
            for (uint32_t i = 0; i < reps; i++) {
                struct put_win_flush f;
                uint32_t ci;
                put_win_flush_begin(&f, 1);
                if (dcache_flush_capture(1, &f) != EFS_OK || put_win_flush_next(&f, &ci) != 0) abort();
                put_win_flush_end(&f);
            }
            rv[r] = (ns() - t0) / reps;
#endif
        }
#ifdef HAVE_RECORD
        printf("%s listing_ns=%llu record_ns=%llu\n", rows[k].name, (unsigned long long)median(lv, R), (unsigned long long)median(rv, R));
#else
        printf("%s listing_ns=%llu record_ns=none\n", rows[k].name, (unsigned long long)median(lv, R));
#endif
        free(lv); free(rv);
    }
    (void)argc;
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k249-cost-') as d:
    p = Path(d) / 't.c'
    p.write_text(source)
    exe = str(p.with_suffix(''))
    subprocess.run(['cc', '-O3', '-march=native', '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-pthread',
                    '-Wno-unused-function'] + (['-DHAVE_RECORD'] if record else []) +
                   ['-I' + str(root / 'include'), '-I' + str(root / 'src/client'), put_window,
                    str(root / 'src/client/progress.c'), str(p), '-o', exe], check=True)
    sys.stdout.write(subprocess.run([exe, str(rounds)], check=True, capture_output=True, text=True).stdout)
