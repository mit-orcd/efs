#!/usr/bin/env python3
"""K508 seat B: a whole image cut at the lost byte is never stored unconditionally, and never with zeros over bytes
the store holds.

The members hold 'B' in every byte. The mount's whole-chunk write() is cached, its bytes from 600 on are given up, and
the real dcache_steal_dirty_budgeted() takes the entry. The PUT must compare against the fetched base and hold the
write() below 600 and 'B' from there; where the base cannot be fetched nothing goes out and the chunk stays unsaved.
No put-back and no stop mark is involved. Runs on tests/test_k274_lazy_load.py's harness.
usage: test_k508_cut_unconditional.py [WRITE_C]"""
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
harness = root / 'tests/test_k274_lazy_load.py'
ns = {'__file__': str(harness)}
argv, sys.argv = sys.argv, sys.argv[:1]
exec(harness.read_text().split('MUTANTS = [')[0], ns)
source = Path(argv[1]).read_text() if len(argv) > 1 else (root / 'src/client/write.c').read_text()
base_program = ns['program']

CASES = r'''
static uint8_t w[CS];
static int take(uint8_t **copy, uint64_t *bg) {
    uint32_t n, end, doff, dlen; uint64_t seq; struct efs_chunk_entry obs; int have = 0;
    return dcache_steal_dirty_budgeted(7, 0, copy, &n, bg, &seq, &end, &doff, &dlen, &obs, &have);
}
static void whole(int cached) {
    reset();
    for (uint32_t k = 0; k < CS; k++) w[k] = (uint8_t)('a' + k % 23);
    if (cached) {
        assert(dcache_load_and_patch(7, 0, 0, w, 4, CS) == 0);
        assert(dcache_patch_full(7, 0, w, CS) == 0);
    } else
        assert(dcache_load_and_patch(7, 0, 0, w, CS, CS) == 0);
}
static int check(const char *name, int cached, uint32_t cut) {
    whole(cached);
    if (cut < CS) lost = cut;
    uint8_t *copy; uint64_t bg;
    if (take(&copy, &bg) != 1) { printf("FAIL %s: nothing stored\n", name); return 1; }
    uint32_t bad = 0;
    for (uint32_t k = 0; k < CS; k++) bad += copy[k] != (k < cut ? w[k] : 'B');
    /* only the cached body is a whole image (patch_full); untouched by the cut it is stored as before */
    int uncond = bg == EFS_CHUNK_BASE_UNCOND, ok = !bad && uncond == (cached && cut == CS);
    printf("%s %s: PUT %s, %u wrong bytes\n", ok ? "ok  " : "FAIL", name, uncond ? "unconditional" : "compare", bad);
    free(copy);
    return !ok;
}
static int refused(const char *name) {
    whole(1);
    lost = 600; load_fails = fetch_fails = 1;
    uint8_t *copy = NULL; uint64_t bg;
    int rc = take(&copy, &bg), ok = rc < 0 && g_dcache.e[0].dirty;
    printf("%s %s: rc=%d dirty=%d\n", ok ? "ok  " : "FAIL", name, rc, g_dcache.e[0].dirty);
    return !ok;
}
/* A small write() into a whole image, then the cut. Uncommitted, the whole write() is this mount's below the cut;
 * committed (whole_seq 0, as dcache_note_committed leaves it) only the small one is, the rest is the store's. */
static int patched(const char *name, int committed) {
    whole(1);
    struct dcache_ent *e = &g_dcache.e[0];
    assert(e->base_gen == EFS_CHUNK_BASE_UNCOND && e->whole_seq);
    if (committed) e->whole_seq = 0;
    static const uint8_t p[4] = {1, 2, 3, 4};
    assert(dcache_load_and_patch(7, 0, 100, p, 4, CS) == 0);
    e->dirty = 1;
    lost = 600;
    uint8_t *copy; uint64_t bg;
    if (take(&copy, &bg) != 1) { printf("FAIL %s: nothing stored\n", name); return 1; }
    uint32_t bad = 0;
    for (uint32_t k = 0; k < CS; k++) {
        uint8_t want_k = k >= 100 && k < 104 ? p[k - 100] : (!committed && k < 600) ? w[k] : 'B';
        bad += copy[k] != want_k;
    }
    int ok = !bad && bg != EFS_CHUNK_BASE_UNCOND;
    printf("%s %s: PUT %s, %u wrong bytes\n", ok ? "ok  " : "FAIL", name, bg == EFS_CHUNK_BASE_UNCOND ? "unconditional" : "compare", bad);
    free(copy);
    return !ok;
}
/* A's put-back in place: the upload fails, dcache_flush_keep() marks the chunk unsaved again, and only then is the byte
 * given up. The next take must still compare and write no zeros. */
static int put_back(const char *name) {
    whole(1);
    uint8_t *copy; uint64_t bg;
    assert(take(&copy, &bg) == 1 && !g_dcache.e[0].dirty);
    dcache_flush_keep(7, 0, copy, CS, 0, g_dcache.e[0].snap_seq);
    free(copy);
    assert(g_dcache.e[0].dirty);
    lost = 600;
    if (take(&copy, &bg) != 1) { printf("FAIL %s: nothing stored\n", name); return 1; }
    uint32_t bad = 0;
    for (uint32_t k = 0; k < CS; k++) bad += copy[k] != (k < 600 ? w[k] : 'B');
    int ok = !bad && bg != EFS_CHUNK_BASE_UNCOND;
    printf("%s %s: PUT %s, %u wrong bytes\n", ok ? "ok  " : "FAIL", name, bg == EFS_CHUNK_BASE_UNCOND ? "unconditional" : "compare", bad);
    free(copy);
    return !ok;
}
/* The branch B leaves as it was: a conditional base and no range record. It never goes out unconditional; with no
 * record nothing of the body is laid over the fetched base, so the stored bytes go out. */
static int conditional_no_record(const char *name) {
    whole(1);
    struct dcache_ent *e = &g_dcache.e[0];
    dcache_own_drop(e); /* a whole image has none already */
    e->base_gen = 77; e->whole_seq = 0; e->dirty = 1;
    fetch_fails = 0;
    lost = 600;
    uint8_t *copy; uint64_t bg;
    int rc = take(&copy, &bg);
    if (rc != 1) { printf("FAIL %s: nothing stored, rc=%d dirty=%d data=%d wend=%u\n", name, rc, e->dirty, !!e->data, e->wend); return 1; }
    uint32_t bad = 0;
    for (uint32_t k = 0; k < CS; k++) bad += copy[k] != 'B';
    int ok = !bad && bg != EFS_CHUNK_BASE_UNCOND;
    printf("%s %s: PUT %s, %u bytes not the stored ones\n", ok ? "ok  " : "FAIL", name, bg == EFS_CHUNK_BASE_UNCOND ? "unconditional" : "compare", bad);
    free(copy);
    return !ok;
}
/* The other order: the other mount's write() and fsync() land after this mount fetched its base and before it stores.
 * The store carries the fetched generation as its condition, and the member (the PUT stub) refuses it. */
static int late_peer(const char *name) {
    whole(1);
    struct dcache_ent *e = &g_dcache.e[0];
    dcache_own_drop(e);
    e->base_gen = 77; e->whole_seq = 0; e->dirty = 1;
    fetch_fails = 0; late_write = 1; sent_n = 0;
    lost = 600;
    uint8_t *copy; uint64_t bg;
    if (take(&copy, &bg) != 1) { printf("FAIL %s: nothing to store\n", name); return 1; }
    late_write = 0;
    int rc = dcache_put_now(7, 0, copy, CS, bg, 1, 600, 0, 0, NULL);
    int ok = bg == 7 && server_gen == 8 && rc == EFS_ERR_STALE && !sent_n;
    printf("%s %s: condition %llu, stored row %llu, PUT rc=%d, stored=%d\n", ok ? "ok  " : "FAIL", name,
           (unsigned long long)bg, (unsigned long long)server_gen, rc, sent_n);
    free(copy);
    return !ok;
}
static int no_record(const char *name) {
    whole(1);
    lost = 600; own_refused = 1;
    uint8_t *copy = NULL; uint64_t bg; wb_lost = noted = 0;
    int rc = take(&copy, &bg), ok = rc == 0 && !g_dcache.e[0].dirty && wb_lost == 1 && noted == 1;
    own_refused = 0;
    printf("%s %s: rc=%d dirty=%d EIO recorded=%d\n", ok ? "ok  " : "FAIL", name, rc, g_dcache.e[0].dirty, wb_lost);
    return !ok;
}
int main(void) {
    int bad = 0;
    bad |= check("whole-chunk write() into a cached body, nothing given up: unconditional, the write() only", 1, CS);
    bad |= check("whole-chunk write() on a new entry, nothing given up", 0, CS);
    bad |= check("whole-chunk write() on a new entry, cut at 600", 0, 600);
    bad |= check("whole-chunk write() into a cached body, cut at 600", 1, 600);
    bad |= patched("whole write() uncommitted, patched, cut at 600", 0);
    bad |= patched("whole write() committed, patched, cut at 600: only the patch is this mount's", 1);
    bad |= put_back("failed upload put back, then cut at 600");
    bad |= refused("cut, base cannot be fetched: nothing goes out, still unsaved");
    bad |= conditional_no_record("cut, conditional base and no record: compare, stored bytes");
    bad |= late_peer("cut, conditional base and no record, the other fsync() after the base read: refused");
    bad |= no_record("cut, no memory for the range record: nothing goes out, EIO recorded");
    return bad;
}
'''


def program(src):
    text = base_program(src)
    text = text[:text.index('int main(void) {')]
    stubs = 'static int fetch_fails, late_write;\n'
    a = text.index('uint64_t efs_client_lost_byte(')
    text = text[:a] + stubs + text[a:]
    old = "(void)i; (void)c; reads++; memset(b, 'B', n);"
    assert text.count(old) == 1
    text = text.replace(old, "(void)i; (void)c; reads++; if (fetch_fails) return EFS_ERR_IO; memset(b, 'B', n);")
    old = "row(o); *h = 1; return EFS_OK;"
    assert text.count(old) == 1
    text = text.replace(old, "row(o); *h = 1; if (late_write) server_gen++; return EFS_OK;")
    old = "memcpy(sent, p, CS); sent_bg = bg; sent_n++; return EFS_OK;"
    assert text.count(old) == 1
    text = text.replace(old, "if (bg != EFS_CHUNK_BASE_UNCOND && bg != server_gen) return EFS_ERR_STALE;\n    " + old)
    a = text.index('static void dcache_ensure(void) {}')
    return text[:a] + ns['fn'](src, 'dcache_patch_full') + '\n' + ns['fn'](src, 'dcache_flush_keep') + '\n' + text[a:] + CASES


ns['program'] = program
with tempfile.TemporaryDirectory(prefix='efs-k508cut-') as d:
    rc = ns['run'](source, Path(d), 'cut')
print('K508 cut unconditional: %s' % ('FAIL' if rc else 'PASS'))
sys.exit(rc != 0)
