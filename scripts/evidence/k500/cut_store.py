#!/usr/bin/env python3
"""After a given-up write() (K217 cut at the lost byte), which bytes does the ordinary flush store? (K500 follow-up.)

The members hold 'B' in every byte of the chunk. A write() is in the cached body, its bytes from the lost byte (600) on
are given up, and the entry is flushed by the real dcache_steal_dirty_budgeted(). Every stored byte must be the old one
('B') or the write()'s: a zero is in neither. Runs on tests/test_k274_lazy_load.py's harness; not part of make test.
usage: cut_store.py [WRITE_C]   (default: this tree's src/client/write.c; a tree without the K474 record works too)"""
from pathlib import Path
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))  # sanitize_env
harness = root / 'tests/test_k274_lazy_load.py'
ns = {'__file__': str(harness)}
argv, sys.argv = sys.argv, sys.argv[:1]
exec(harness.read_text().split('MUTANTS = [')[0], ns)
source = Path(argv[1]).read_text() if len(argv) > 1 else (root / 'src/client/write.c').read_text()
base_program = ns['program']

CASES = r'''
static int check(const char *name, uint32_t off, uint32_t len, int moved, int cached) {
    reset();
    static uint8_t w[CS];
    for (uint32_t k = 0; k < len; k++) w[k] = (uint8_t)('a' + (off + k) % 23);
    if (cached) { /* a body is in the cache already: the whole-chunk write() goes into it (patch_full, no record) */
        assert(dcache_load_and_patch(7, 0, 0, w, 4, CS) == 0);
        assert(off == 0 && len == CS && dcache_patch_full(7, 0, w, CS) == 0);
    } else
        assert(dcache_load_and_patch(7, 0, off, w, len, CS) == 0);
    lost = 600;
    if (moved) server_gen = 9; /* another row (the same bytes) lies on top by the flush */
    uint8_t *copy; uint32_t n, end, doff, dlen; uint64_t bg, seq; struct efs_chunk_entry obs; int have = 0;
    int rc = dcache_steal_dirty_budgeted(7, 0, &copy, &n, &bg, &seq, &end, &doff, &dlen, &obs, &have);
    if (rc != 1) { printf("%s: nothing stored (rc=%d)\n", name, rc); return 0; }
    uint32_t bad = 0, first = 0;
    for (uint32_t k = 0; k < CS; k++) {
        int written = k >= off && k < off + len;
        if (copy[k] != 'B' && !(written && copy[k] == w[k - off])) { if (!bad++) first = k; }
    }
    printf("%s: PUT %s, %u bytes neither old nor written", name, bg == EFS_CHUNK_BASE_UNCOND ? "unconditional" : "compare",
           bad);
    if (bad) printf(", first %u = %u", first, copy[first]);
    printf(" (byte 0=%u 599=%u 600=%u last=%u end=%u bg=%llx)\n", copy[0], copy[599], copy[600], copy[CS - 1], end, (unsigned long long)bg);
    free(copy);
    return bad != 0;
}
int main(void) {
    int bad = 0;
    bad |= check("whole-chunk write() on a new entry", 0, CS, 0, 0);
    bad |= check("whole-chunk write() into a cached body", 0, CS, 0, 1);
    bad |= check("partial write() [550,700)", 550, 150, 0, 0);
    bad |= check("partial write() [550,700), row moved", 550, 150, 1, 0);
    bad |= check("partial write() [100,104), below the lost byte", 100, 4, 0, 0);
    return bad;
}
'''


def program(src):
    text = base_program(src)
    text = text[:text.index('int main(void) {')]
    a = text.index('static void dcache_ensure(void) {}')
    return text[:a] + ns['fn'](src, 'dcache_patch_full') + '\n' + text[a:] + CASES


ns['program'] = program
with tempfile.TemporaryDirectory(prefix='efs-k500cut-') as d:
    rc = ns['run'](source, Path(d), 'cut')
print('K500 cut then store: %s' % ('FAIL' if rc else 'PASS'))
sys.exit(rc != 0)
