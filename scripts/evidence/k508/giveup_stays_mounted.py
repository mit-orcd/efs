#!/usr/bin/env python3
"""Does a give-up on a mount that stays up reach K508's state: a cut whole image a later PUT stores with no condition?

Slices efs_client_lost_note()/efs_client_lost_byte() (ops.c), dcache_identity_abandon() (what report-stuck and
report-span-lost call) and dcache_cut_at_lost() (what every PUT of a cached body asks first). The later write() is
modelled as the body patched and dirty; unit_kill() as no unit. usage: giveup_stays_mounted.py [write.c [ops.c]]"""
import re
import shlex
import subprocess
import sys
import tempfile
import os
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
w = Path(sys.argv[1] if len(sys.argv) > 1 else root / 'src/client/write.c').read_text()
o = Path(sys.argv[2] if len(sys.argv) > 2 else root / 'src/client/ops.c').read_text()


def function(s, name):
    m = re.search(r'^(?:static )?[^\n;=]*\b' + name + r'\([^;{]*?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2] + '\n'


source = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t efs_ino_t;
#define CS 131072u
#define EFS_CHUNK_BASE_UNCOND UINT64_MAX
struct epoch_seen { uint64_t pub, lost; };
static struct epoch_seen seen;
static pthread_mutex_t g_epoch_mu[64], mu = PTHREAD_MUTEX_INITIALIZER, g_unit_mu = PTHREAD_MUTEX_INITIALIZER;
static int g_any_lost, g_lost_byte_dropped;
static struct epoch_seen *epoch_seen_get(uint32_t b, efs_ino_t i) { (void)b; (void)i; return &seen; }
static struct epoch_seen *epoch_seen_find(uint32_t b, efs_ino_t i) { (void)b; (void)i; return &seen; }
struct dcache_ent { efs_ino_t ino; uint32_t ci; int dirty, pin_held; uint8_t *data; uint32_t len, wend; uint64_t *own;
    uint64_t base_gen, object_gen, object_seq, committed_object, committed_seq, snap_seq, body_gen, body_base, mutation;
    int snapshots, have_base; void *writer; uint64_t whole_seq; };
static struct dcache_ent ent;
static uint32_t data_chunk_size(void) { return CS; }
static uint32_t dcache_slot(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &mu; }
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t i, uint32_t c) { (void)s; (void)i; (void)c; return &ent; }
static void dcache_pin_release(struct dcache_ent *e) { e->pin_held = 0; }
static void dcache_dirty_unlink(struct dcache_ent *e, uint32_t s) { (void)e; (void)s; }
static void dcache_note_dirty_bytes(int64_t n) { (void)n; }
static int efs_writer_state_owned(void *p) { (void)p; return 0; }
static int dcache_run(const uint64_t *o, uint32_t l, uint32_t p, uint32_t *a, uint32_t *n) { (void)o; (void)l; (void)p; (void)a; (void)n; return 0; }
static void dcache_own_mark(uint64_t *o, uint32_t a, uint32_t n, int v) { (void)o; (void)a; (void)n; (void)v; }
static uint64_t record[1];
static uint64_t *dcache_own_new(uint32_t n) { (void)n; return record; }
static void wb_error_record_lost(efs_ino_t i) { (void)i; }
static int unit_kill(efs_ino_t i, uint32_t c, uint64_t *a, uint64_t *e) { (void)i; (void)c; (void)a; (void)e; return 0; }
static void wb_error_given_up(efs_ino_t i) { (void)i; }
static void dcache_given_up_drop(efs_ino_t i, uint32_t c, uint64_t g, uint64_t s) { (void)i; (void)c; (void)g; (void)s; }
''' + function(o, 'efs_client_lost_byte') + function(o, 'efs_client_lost_note') + function(w, 'dcache_identity_abandon') + \
    function(w, 'dcache_cut_at_lost') + r'''
int main(void) {
    static uint8_t body[CS];
    for (int i = 0; i < 64; i++) pthread_mutex_init(&g_epoch_mu[i], NULL);
    memset(body, 'A', CS); /* chunk 1 written whole, unconditional; the file is published to 600 bytes into it */
    seen.pub = CS + 600;
    ent = (struct dcache_ent){.ino = 7, .ci = 1, .data = body, .len = CS, .wend = CS,
                              .base_gen = EFS_CHUNK_BASE_UNCOND, .object_gen = 9, .object_seq = 4, .snap_seq = 4};
    int noted = dcache_identity_abandon(7, 1, 9, 4);
    printf("given up: noted=%d lost byte=chunk base+%lld\n", noted, (long long)(efs_client_lost_byte(7) - CS));
    ent.data[0] = 'W'; ent.dirty = 1; /* a later write() of one byte, before a REPORT ends the lost byte */
    int goes = dcache_cut_at_lost(&ent, 0);
    uint32_t zeros = 0;
    for (uint32_t i = 0; i < CS; i++) zeros += !ent.data[i];
    int bad = goes && ent.base_gen == EFS_CHUNK_BASE_UNCOND && zeros;
    if (bad)
        printf("REACHED: the next PUT goes out, base UNCOND, %u zero bytes in a chunk nobody wrote zeros into\n", zeros);
    else /* the range record is a stub here; what then goes out is tests/test_k508_cut_unconditional.py */
        printf("not reached: the cut body is no longer a whole unconditional image\n");
    return bad;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k508g-') as d:
    c, exe = Path(d) / 'u.c', Path(d) / 'u'
    c.write_text(source)
    subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=gnu99', '-Wno-unused-function', str(c), '-o', str(exe),
                    '-pthread'], check=True)
    sys.exit(subprocess.run([str(exe)]).returncode)
