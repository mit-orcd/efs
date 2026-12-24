#!/usr/bin/env python3
"""K508 unit: after the unmount's discard a failed upload is not put back as unsaved, and the whole part is named.

Put back, the body was cut at the lost byte and stored as a whole image with no condition: zeros over bytes another
mount had fsync()ed (scripts/evidence/k508/UNMOUNT.md). Slices efs_dcache_discard_dirty() and dcache_flush_keep() from
write.c (K508_WRITE_SOURCE) and runs them; the slot flush's own put-backs are pinned in the source."""
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
import sanitize_env

w = Path(os.environ.get('K508_WRITE_SOURCE', root / 'src/client/write.c')).read_text()


def function(name):
    m = re.search(r'^(?:static )?[^\n;=]*\b' + name + r'\([^;{]*?\)\n\{', w, re.M)
    return '' if not m else w[m.start():w.index('\n}', m.end()) + 2] + '\n'


decl = ''.join(m + '\n' for m in re.findall(r'^static const char \*g_stop_discarded[^\n]*;', w, re.M))
source = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint64_t efs_ino_t;
struct dcache_ent { efs_ino_t ino; uint32_t ci; int dirty, have_base; uint8_t *data; uint32_t len, wend, stored_end;
    uint64_t object_gen, committed_object, committed_seq; uint8_t stop_told; int snapshots; void *writer; struct dcache_ent *next; };
#define DCACHE_SLOTS 1
#define CS 131072u
static struct { struct dcache_ent e[DCACHE_SLOTS]; } g_dcache;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER, g_unit_mu = PTHREAD_MUTEX_INITIALIZER;
static long dirty_bytes; static uint64_t noted = UINT64_MAX;
#define DTRACE(...) ((void)0)
static void dcache_ensure(void) {}
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &mu; }
static uint32_t dcache_slot(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; return 0; }
static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t ino, uint32_t ci) {
    struct dcache_ent *e = &g_dcache.e[s]; return e->data && e->ino == ino && e->ci == ci ? e : NULL; }
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t ino, uint32_t ci) {
    struct dcache_ent *e = &g_dcache.e[s]; return e->ino == ino && e->ci == ci ? e : NULL; }
static uint32_t data_chunk_size(void) { return CS; }
static void dcache_set_dirty(struct dcache_ent *e, uint32_t s) { (void)s; e->dirty = 1; }
static void dcache_dirty_unlink(struct dcache_ent *e, uint32_t s) { (void)e; (void)s; }
static void dcache_pin_release(struct dcache_ent *e) { (void)e; }
static void dcache_note_dirty_bytes(int64_t n) { dirty_bytes += n; }
static void dcache_log_discard(const struct dcache_ent *e, const char *cause) {
    fprintf(stderr, "force-discard ino=%llu ci=%u own-ranges cause=%s\n", (unsigned long long)e->ino, e->ci, cause); }
static void dcache_own_drop(struct dcache_ent *e) { (void)e; }
static int efs_writer_state_owned(void *w) { (void)w; return 0; }
static void efs_buf_free(void *p, size_t n) { (void)n; free(p); }
static int efs_client_lost_note(efs_ino_t ino, uint64_t at, uint64_t end) { (void)ino; (void)end; if (at < noted) noted = at; return 1; }
static int unit_kill(efs_ino_t ino, uint32_t ci, uint64_t *at, uint64_t *end) { (void)ino; (void)ci; (void)at; (void)end; return 0; }
static void put_win_failed(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; }
static void dcache_install_image(struct dcache_ent *e, uint8_t *img, uint32_t len, uint64_t seq) { (void)e; (void)img; (void)len; (void)seq; }
''' + decl + function('dcache_give_up_at_stop') + function('dcache_stop_refuses') + function('efs_dcache_discard_dirty') + \
    function('dcache_flush_keep') + r'''
static struct dcache_ent *entry(int dirty) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    memset(e, 0, sizeof(*e));
    e->ino = 7; e->ci = 1; e->data = calloc(1, CS); e->len = e->wend = CS; e->snapshots = 1; e->dirty = dirty;
    dirty_bytes = dirty ? CS : 0; noted = UINT64_MAX;
    return e;
}
int main(int argc, char **argv) {
    (void)argc;
    uint8_t *copy = calloc(1, CS);
    struct dcache_ent *e;
    if (argv[1][0] == 'c') { /* control, before any discard: a failed upload is put back and retried */
        e = entry(0);
        dcache_flush_keep(7, 1, copy, CS, 0, 5);
        assert(e->dirty && e->data);
    } else if (argv[1][0] == 'n') { /* a newer body over the upload that is out: discarded, then the upload fails */
        e = entry(1);
        efs_dcache_discard_dirty("unmount-enospc");
        assert(!e->dirty && noted == CS);
        dcache_flush_keep(7, 1, copy, CS, 0, 5);
        assert(!e->dirty && !e->data); /* nothing left that a flush or a replay could send */
    } else { /* no newer body: the discard finds nothing dirty, then the upload fails */
        e = entry(0);
        efs_dcache_discard_dirty("unmount-enospc");
        dcache_flush_keep(7, 1, copy, CS, 0, 5);
        assert(!e->dirty && !e->data && noted == CS && dirty_bytes == 0);
    }
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k508-') as d:
    c, exe = Path(d) / 'u.c', Path(d) / 'u'
    c.write_text(source)
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run([*cc, '-std=gnu99', '-g', '-Wall', '-Wno-unused-function', '-Wno-unused-variable', *sanitize_env.cflags(),
                    str(c), '-o', str(exe), '-pthread'], check=True)
    bad = 0
    for case, what in (('c', 'control: before a discard a failed upload is put back'),
                       ('n', 'newer body discarded: the failed upload is not put back'),
                       ('o', 'nothing dirty at the discard: the failed upload is not put back')):
        r = subprocess.run([str(exe), case], capture_output=True, text=True)
        named = case == 'c' or re.search(r'force-discard ino=7 ci=1 off=0 len=131072 ', r.stderr)
        ok = r.returncode == 0 and bool(named)
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {what}" + ('' if ok else f' (rc={r.returncode}, whole part named: {bool(named)})'))

# (put-backs, tests of the mark) per function: a new dcache_set_dirty() there needs its own look
for name, want in (('dcache_flush_slot_inner_budgeted', (5, 4)), ('dcache_steal_dirty_budgeted', (3, 3)),
                   ('dcache_flush_keep', (1, 1))):
    body = function(name)
    got = (len(re.findall(r'dcache_set_dirty\(', body)), len(re.findall(r'dcache_stop_refuses\(', body)))
    bad += got != want
    print(f"{'ok  ' if got == want else 'FAIL'} {name}: (put-backs, mark tests) = {got}, want {want}")
print('K508 discard put-back: %s' % ('FAIL' if bad else 'PASS'))
sys.exit(bad != 0)
