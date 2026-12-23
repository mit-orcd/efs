#!/usr/bin/env python3
"""K474: what a flush between a write()'s base read and its fold, or during a flush's PUT, leaves published.

Production write-side functions (test_k274_lazy_load.py's harness) over a `published` chunk that a commit replaces.
commit-in-read: while the outer write() reads the base, another write() of this mount stores, flushes and commits bytes
of the same chunk and the body is dropped; the outer write() folds into the older base it read. lazy-commit-in-read: the
same, the committed bytes being a K274 lazy entry's half chunk. pieces-in-put: more pieces reach a baseless entry
while its flush is publishing. Each with a few pieces (control) and with enough to pass DCACHE_NR.
argv[1]: another write.c."""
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
code = sub(code, 'static uint64_t lost = UINT64_MAX;', 'static uint64_t lost = UINT64_MAX;\n'
           'static uint8_t published[CS];\nstatic void (*in_read)(void);')
code = sub(code, "loads++; if (load_fails) return EFS_ERR_IO; memset(b, 'B', n); return EFS_OK;",
           'loads++; if (load_fails) return EFS_ERR_IO; memcpy(b, published, n);\n'
           '    if (in_read) { void (*f)(void) = in_read; in_read = 0; f(); } return EFS_OK;')
code = sub(code, "reads++; memset(b, 'B', n); row(o);", 'reads++; memcpy(b, published, n); row(o);')
# Production numbers snapshots from one global counter (the K274 stub counts per entry, which skips installs here).
code = sub(code, 'static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }',
           'static uint64_t dcache_seq_next(struct dcache_ent *e) { return e->snap_seq = ++seqn; }')
code += ns['fn'](ns['write'], 'dcache_body_to_rdcache') + r'''
static void write_at(uint32_t off, uint32_t len, uint8_t tag) {
    static uint8_t buf[4][CS]; static int depth; uint8_t *p = buf[depth++];
    memset(p, tag, len);
    memcpy(want + off, p, len);
    assert(dcache_load_and_patch(7, 0, off, p, len, CS) == 0);
    depth--;
}
static uint8_t *snap; static uint32_t snap_len; static uint64_t snap_bg, snap_seq_no;
static void take(void) {
    uint32_t end, off, n; struct efs_chunk_entry obs; int have = 0;
    assert(dcache_steal_dirty_budgeted(7, 0, &snap, &snap_len, &snap_bg, &snap_seq_no, &end, &off, &n, &obs, &have) == 1);
}
static void commit(void) { memcpy(published, snap, CS); server_gen++;
    dcache_install_image(&g_dcache.e[0], snap, snap_len, snap_seq_no); free(snap); }
static void flush_commit(void) { take(); commit(); }
/* After the commit the body leaves for the read cache and the node stays, as in production (D23). */
static void drop(void) { uint8_t *img; uint32_t len;
    assert(dcache_body_to_rdcache(&g_dcache.e[0], &img, &len) == 1); free(img); }
static void other_writer(void) { write_at(100, 50, 'C'); flush_commit(); drop(); }
static void lazy_flushes(void) { flush_commit(); drop(); }
static uint32_t stale_read(uint32_t off, uint32_t len) {
    uint8_t got[CS]; if (efs_dcache_copy(7, 0, off, got, len) != 0) return 0; /* not served from the entry */
    uint32_t bad = 0; for (uint32_t k = 0; k < len; k++) bad += got[k] != want[off + k]; return bad; }
static uint32_t verdict(const char *name, uint32_t pieces) {
    struct dcache_ent *e = &g_dcache.e[0];
    int uncond = e->base_gen == EFS_CHUNK_BASE_UNCOND;
    flush_commit();
    uint32_t bad = 0, zero = 0;
    for (uint32_t k = 0; k < CS; k++) { bad += published[k] != want[k]; zero += published[k] != want[k] && !published[k]; }
    printf("%-22s %2u pieces: %6u wrong bytes (%u zero), entry %s\n", name, pieces, bad, zero, uncond ? "UNCOND" : "merged");
    return bad;
}
static void fresh(void) { reset(); memset(published, 'B', CS); in_read = 0; }
static void more(uint32_t n, uint32_t base) { for (uint32_t k = 0; k < n; k++) write_at(base + k * 1000, 3, (uint8_t)('a' + k % 20)); }
int main(void) {
    uint32_t bad = 0;
    (void)flush; (void)counts; (void)put;
    for (uint32_t i = 0, n; i < 3; i++) {
        n = (uint32_t[]){8, 31, 40}[i]; /* 9, 32 and 41 ranges */
        fresh(); in_read = other_writer; write_at(3000, 3, 'x'); assert(!in_read); more(n, 8000);
        if (i == 0) printf("read() of the other write's 50 bytes before the flush: %u wrong\n", stale_read(100, 50));
        bad += verdict("commit-in-read", n + 1);
        fresh(); write_at(0, CS / 2, 'h'); in_read = lazy_flushes; write_at(CS / 2 + 100, 3, 'x'); assert(!in_read); more(n, CS / 2 + 2000);
        bad += verdict("lazy-commit-in-read", n + 1);
        fresh(); no_local = 1; write_at(3000, 3, 'x'); take(); more(n, 8000);
        { uint8_t *s = snap; uint32_t l = snap_len; uint64_t q = snap_seq_no;
          memcpy(published, s, CS); dcache_install_image(&g_dcache.e[0], s, l, q); free(s); }
        bad += verdict("pieces-in-put", n + 1);
    }
    reset();
    puts(bad ? "K474 race unit FAIL" : "K474 race unit PASS");
    return bad != 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k474r-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = c.with_suffix('')
    subprocess.run(shlex.split('cc') + ns['cflags']() + ['-std=gnu11', '-w', '-pthread', '-I' + str(ns['root'] / 'include'),
                   str(c), str(ns['root'] / 'src/common/common.c'), '-o', str(exe)], check=True)
    sys.exit(subprocess.run(ns['wrap']() + [str(exe)], timeout=120).returncode)
