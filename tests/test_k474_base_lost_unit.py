#!/usr/bin/env python3
"""K474: a chunk with stored bytes, written in small separate pieces before its old data was read, keeps those bytes.

Two ways an entry has no base: the one load inside write() fails (slow or failed member), or this mount holds no row
for the chunk (open() installs chunk 0's row only, so chunk >= 1 of a file it has not read). The 33rd disjoint piece
(DCACHE_NR is 32) then collapses the entry to EFS_CHUNK_BASE_UNCOND, and the flush publishes zeros over the gaps.
32 pieces are the control. The production functions and harness are test_k274_lazy_load.py's.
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

code = ns['program'](ns['write']).split('int main(void) {')[0] + r'''
/* n one-byte writes 2 KiB apart, then one flush. Returns the bytes of the PUT image that are not what a read() of the
 * file must show: the members' 'B' overlaid with the writes. */
static uint32_t pieces(const char *name, uint32_t n, int fail_first, int row_missing) {
    reset();
    load_fails = fail_first;
    no_local = row_missing;
    for (uint32_t k = 0; k < n; k++) {
        put(k * 2048, 1, (uint8_t)('a' + k));
        load_fails = 0;
    }
    no_local = 0; /* the flush pulls the row from the members */
    uint8_t *copy; uint32_t len, end, off, m, bad = 0; uint64_t bg, seq; struct efs_chunk_entry obs; int have = 0;
    assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &m, &obs, &have) == 1);
    for (uint32_t k = 0; k < CS; k++) bad += copy[k] != want[k];
    printf("%-28s %2u pieces: %6u wrong bytes of %u, base %s, %d loads, %d flush reads\n", name, n, bad, CS,
           bg == EFS_CHUNK_BASE_UNCOND ? "UNCOND" : "merged", loads, reads);
    free(copy);
    return bad;
}
/* K274's start: half a chunk (lazy), then a disjoint piece whose load fails, which leaves a plain entry without a base. */
static uint32_t lazy_then(uint32_t n) {
    reset();
    put(0, CS / 2, 1);
    load_fails = 1;
    for (uint32_t k = 0; k + 1 < n; k++) { put(CS / 2 + 100 + k * 1024, 1, (uint8_t)('a' + k)); load_fails = 0; }
    uint8_t *copy; uint32_t len, end, off, m, bad = 0; uint64_t bg, seq; struct efs_chunk_entry obs; int have = 0;
    assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &m, &obs, &have) == 1);
    for (uint32_t k = 0; k < CS; k++) bad += copy[k] != want[k];
    printf("%-28s %2u ranges: %6u wrong bytes of %u, base %s\n", "lazy, then a failed load", n, bad, CS,
           bg == EFS_CHUNK_BASE_UNCOND ? "UNCOND" : "merged");
    free(copy);
    return bad;
}
int main(void) {
    uint32_t bad = 0;
    bad += lazy_then(32);
    bad += lazy_then(33);
    (void)flush; (void)counts;
    bad += pieces("first load fails, control", 32, 1, 0);
    bad += pieces("first load fails", 33, 1, 0);
    bad += pieces("no local row, control", 32, 0, 1);
    bad += pieces("no local row", 33, 0, 1);
    reset();
    puts(bad ? "K474 unit FAIL: stored bytes replaced by zeros" : "K474 unit PASS");
    return bad != 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k474-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = c.with_suffix('')
    subprocess.run(shlex.split('cc') + ns['cflags']() + ['-std=gnu11', '-w', '-pthread', '-I' + str(ns['root'] / 'include'),
                   str(c), str(ns['root'] / 'src/common/common.c'), '-o', str(exe)], check=True)
    sys.exit(subprocess.run(ns['wrap']() + [str(exe)], timeout=120).returncode)
