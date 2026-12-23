#!/usr/bin/env python3
"""K474: random small writes into one chunk against a plain byte array.

Production write-side functions (test_k274_lazy_load.py's harness). Each round starts from committed bytes and runs a
random mix: pieces of 1 to 4,096 bytes (some with the base read failing or with no row, so that the entry has no base),
a flush's snapshot, its commit (with or without the body leaving for the read cache), and truncates down (flush, cut the
committed bytes and the model, drop the entry) and up (flush, drop the entry; the bytes past the old size are zeros).
Between any two steps a snapshot may be taken, or the one in flight committed. After every step, the committed bytes overlaid with what the entry owns
must be the model; after the last flush the committed bytes must be. Fixed seeds. argv[1]: another write.c."""
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
ns = {'__file__': str(here / 'test_k274_lazy_load.py'), '__name__': 'k274'}
sys.path.insert(0, str(here))
exec((here / 'test_k274_lazy_load.py').read_text().split('\ndef run(')[0], ns)


def sub(code, a, b, n=1):
    assert code.count(a) == n, a
    return code.replace(a, b)


code = ns['program'](ns['write']).split('int main(void) {')[0]
code = sub(code, 'static uint64_t lost = UINT64_MAX;', 'static uint64_t lost = UINT64_MAX;\nstatic uint8_t published[CS];')
code = sub(code, "loads++; if (load_fails) return EFS_ERR_IO; memset(b, 'B', n); return EFS_OK;",
           'loads++; if (load_fails) return EFS_ERR_IO; memcpy(b, published, n); return EFS_OK;')
code = sub(code, "reads++; memset(b, 'B', n); row(o);", 'reads++; memcpy(b, published, n); row(o);')
code = sub(code, 'static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }',
           'static uint64_t dcache_seq_next(struct dcache_ent *e) { return e->snap_seq = ++seqn; }')
COUNTED = 'dcache_run(' in ns['write']
if COUNTED:  # the real dirty-byte counter and dirty list, and counted record allocations
    code = sub(code, 'static struct { struct dcache_ent e[1]; void *chain_slots; } g_dcache;',
               '#define DCACHE_SHARDS 1\nstatic struct { struct dcache_ent e[1]; void *chain_slots; struct dcache_ent *dirty_head[1];\n'
               '                uint64_t dirty_bytes, pressure_slots[1][1]; } g_dcache;')
    code = sub(code, 'static void dcache_note_dirty_bytes(int64_t n) { (void)n; }\n', '')
    code = sub(code, 'static void dcache_set_dirty(struct dcache_ent *e, uint32_t s) { (void)s; e->dirty = 1; }\n',
               'static void dcache_index_set(uint64_t p[1][1], uint32_t s);\n' + ''.join(ns['fn'](ns['write'], n) + '\n'
                   for n in ('dcache_note_dirty_bytes', 'dcache_dirty_link', 'dcache_dirty_unlink', 'dcache_set_dirty')))
    code = sub(code, 'static void dcache_dirty_unlink(struct dcache_ent *e, uint32_t s) { (void)s; (void)e; }\n', '')
    code = sub(code, 'static void dcache_index_set(void *x, uint32_t s) { (void)x; (void)s; }',
               'static void dcache_index_set(uint64_t p[1][1], uint32_t s) { (void)p; (void)s; }')
    code = sub(code, 'void *efs_buf_record_alloc(uint32_t n) { return own_refused ? NULL : calloc(1, n); }\n'
               'void efs_buf_record_free(void *p, uint32_t n) { (void)n; free(p); }',
               'static int records;\n'
               'void *efs_buf_record_alloc(uint32_t n) { if (own_refused) return NULL; records++; return calloc(1, n); }\n'
               'void efs_buf_record_free(void *p, uint32_t n) { (void)n; if (p) records--; free(p); }')
code += ns['fn'](ns['write'], 'dcache_body_to_rdcache') + r'''
/* The dirty bytes are the dirty entry's body and record; one record is allocated while an entry holds one. */
static void counted(void) {
#ifdef HAVE_OWN
    struct dcache_ent *e = &g_dcache.e[0];
    assert(g_dcache.dirty_bytes == (e->dirty ? e->len + (e->own ? (uint64_t)DCACHE_OWN_BYTES : 0) : 0));
    assert(records == (e->own != NULL));
#endif
}
static void discard(void) {
    struct dcache_ent *e = &g_dcache.e[0];
#ifdef HAVE_OWN
    if (e->dirty) { e->dirty = 0; dcache_note_dirty_bytes(-(int64_t)e->len); dcache_dirty_unlink(e, 0); }
    dcache_own_drop(e);
    assert(!records && !g_dcache.dirty_bytes);
#endif
    free(e->data); memset(e, 0, sizeof(*e));
}
static uint8_t *snap; static uint32_t snap_len; static uint64_t snap_seq_no;
static uint32_t rnd_state;
static uint32_t rnd(uint32_t n) { rnd_state ^= rnd_state << 13; rnd_state ^= rnd_state >> 17; rnd_state ^= rnd_state << 5;
                                  return rnd_state % n; }
static void take(void) {
    uint32_t end, off, n; uint64_t bg; struct efs_chunk_entry obs; int have = 0;
    if (snap || !g_dcache.e[0].dirty) return;
    int rc = dcache_steal_dirty_budgeted(7, 0, &snap, &snap_len, &bg, &snap_seq_no, &end, &off, &n, &obs, &have);
    assert(rc == 1);
}
static void commit(void) {
    if (!snap) return;
    memcpy(published, snap, CS); server_gen++;
    dcache_install_image(&g_dcache.e[0], snap, snap_len, snap_seq_no);
    free(snap); snap = NULL;
    uint8_t *img; uint32_t len;
    if (rnd(2) && dcache_body_to_rdcache(&g_dcache.e[0], &img, &len)) free(img);
}
static void flush_all(void) { commit(); take(); commit(); }
static int check(const char *step, uint32_t seed, int final) {
    static uint8_t got[CS];
    counted();
    memcpy(got, published, CS);
    if (!final) (void)efs_dcache_overlay(7, 0, got, CS);
    if (!memcmp(got, want, CS)) return 0;
    uint32_t k = 0, bad = 0; while (got[k] == want[k]) k++;
    for (uint32_t i = k; i < CS; i++) bad += got[i] != want[i];
    fprintf(stderr, "seed %u after %s: %u wrong bytes, first at %u\n", seed, step, bad, k);
    return 1;
}
static uint32_t downs_ups[2];
static int round_of(uint32_t seed) {
    discard(); reset(); free(snap); snap = NULL;
    rnd_state = seed * 2654435761u | 1;
    for (uint32_t k = 0; k < CS; k++) published[k] = want[k] = (uint8_t)('A' + k % 23);
    uint32_t steps = 1 + rnd(160), small = rnd(3); /* a round of tiny pieces passes 32 separate ones */
    uint32_t size = CS, often = rnd(2); /* half the rounds also commit between steps; the others keep long stretches */
    for (uint32_t s = 0; s < steps; s++) {
        uint32_t what = rnd(100);
        if (what < 88) {
            static uint8_t piece[4096];
            uint32_t len = small ? 1 + rnd(16) : 1 + rnd(4096), off = rnd(CS - len + 1);
            for (uint32_t k = 0; k < len; k++) piece[k] = (uint8_t)rnd(256);
            no_local = rnd(8) == 0; load_fails = rnd(8) == 0;
            memcpy(want + off, piece, len);
            if (off + len > size) size = off + len;
            assert(dcache_load_and_patch(7, 0, off, piece, len, CS) == 0);
            no_local = load_fails = 0;
            if (check("a write", seed, 0)) return 1;
        } else if (what < 92) {
            take();
            if (check("a snapshot", seed, 0)) return 1;
        } else if (what < 98) {
            commit();
            if (check("a commit", seed, 0)) return 1;
        } else {
            flush_all();
            if (check("a flush before a truncate", seed, 1)) return 1;
            if (size < CS && rnd(2)) {
                size += 1 + rnd(CS - size); downs_ups[1]++;
            } else {
                size = rnd(size + 1); downs_ups[0]++;
                memset(published + size, 0, CS - size); memset(want + size, 0, CS - size);
            }
            server_gen++;
            discard();
        }
        if (often && rnd(5) == 0) {
            if (snap) commit(); else take();
            if (check("a commit between two steps", seed, 0)) return 1;
        }
    }
    flush_all();
    return check("the last flush", seed, 1);
}
int main(void) {
    uint32_t bad = 0, rounds = 4000;
    (void)flush; (void)counts; (void)put;
    for (uint32_t seed = 1; seed <= rounds; seed++) bad += round_of(seed) != 0;
    printf("truncates down %u, up %u\n", downs_ups[0], downs_ups[1]);
    printf("K474 model unit: %u of %u rounds wrong\nK474 model unit %s\n", bad, rounds, bad ? "FAIL" : "PASS");
    return bad != 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k474m-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = Path(d) / 't'
    subprocess.run(shlex.split('cc') + ns['cflags']() + ['-O1', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                   '-pthread', '-I' + str(ns['root'] / 'include'), str(c), str(ns['root'] / 'src/common/common.c'),
                   '-o', str(exe)], check=True)
    r = subprocess.run(ns['wrap']() + [str(exe)], capture_output=True, text=True)
    print(r.stderr[:600], end='')
    print(r.stdout, end='')
    sys.exit(r.returncode != 0)
