#!/usr/bin/env python3
"""K490 (red on devel): a lost LAST chunk that is short is rewritten by writing from its start to the old end of file.

The chunk's old bytes cannot be read (fewer than two copies). The file ends OLD bytes into the chunk. A write that
covers [0, OLD) replaces every byte the file had there, so the flush must store it without reading the old chunk.
Today only a write of the whole 128 KiB skips the read, so the flush answers EIO. The controls stay as they are: the
whole chunk is stored; a write that leaves any old byte uncovered is refused with EIO.

The production flush functions are test_k274_skip_flush_read.py's, with the data read failing. The harness passes no
old end to the flush (today's code takes none): a fix that needs it adds it to this harness's stubs.
Run: python3 tests/test_k490_rewrite_short.py"""
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
ns = {'__file__': str(here / 'test_k274_skip_flush_read.py'), '__name__': 'k274'}
exec((here / 'test_k274_skip_flush_read.py').read_text().split('\ndef run(')[0], ns)

code = ns['program'](ns['write']).split('int main(void) {')[0]
read = "reads++; memset(b, 'B', n); row(o); *h = 1; return EFS_OK;"
assert code.count(read) == 1
code = code.replace(read, "(void)b; (void)n; reads++; row(o); *h = 1; return EFS_ERR_IO;")
# the put stub of the whole harness compares against its own image; here only the result is asked
code += r'''
#define OLD 40000 /* the file ends this far into the chunk */
static int arm(const char *name, uint32_t off, uint32_t len, int want_rc, int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    own_zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = calloc(1, CS), .len = CS, .dirty = 1, .have_base = 0, .base_gen = 0,
                              .wend = off + len };
    own_zap(e);
    own_add(e, off, len);
    memset(e->data + off, 'n', len);
    memset(want, 0, CS);
    memset(want + off, 'n', len);
    want_bg = 7; want_obs_gen = 7; reads = 0;
    int rc;
    if (slot) {
        rc = dcache_flush_slot_inner_budgeted(0, 7, 1);
    } else {
        uint8_t *copy = NULL;
        uint32_t n, end, doff, dlen;
        uint64_t bg, seq;
        struct efs_chunk_entry obs;
        int have = 0;
        rc = dcache_steal_dirty_budgeted(7, 0, &copy, &n, &bg, &seq, &end, &doff, &dlen, &obs, &have);
        if (rc == 1) {
            rc = EFS_OK;
            free(copy);
        }
    }
    int ok = rc == want_rc;
    /* A refused entry stays dirty: every later flush of the file meets it, the one truncate runs first included. */
    printf("K490 %-44s %-10s rc %d reads %d dirty %d, want rc %d: %s\n", name, slot ? "slot flush" : "steal", rc, reads,
           e->dirty, want_rc, ok ? "ok" : "FAIL");
    if (want_rc != EFS_OK)
        ok = ok && e->dirty;
    return !ok;
}
int main(void) {
    int bad = 0;
    for (int slot = 0; slot < 2; slot++) {
        bad |= arm("whole chunk (control)", 0, CS, EFS_OK, slot);
        bad |= arm("start to the old end", 0, OLD, EFS_OK, slot);
        bad |= arm("start to past the old end", 0, OLD + 100, EFS_OK, slot);
        bad |= arm("one old byte short at the end (control)", 0, OLD - 1, EFS_ERR_IO, slot);
        bad |= arm("one old byte short at the start (control)", 1, OLD - 1, EFS_ERR_IO, slot);
    }
    printf("K490 rewrite of a short last chunk %s\n", bad ? "FAIL" : "PASS");
    free(g_dcache.e[0].data);
    return bad;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k490-short-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = Path(d) / 't'
    subprocess.run(shlex.split('cc') + ns['cflags']() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-Wno-unused-function', '-Wno-unused-variable', '-pthread', '-I' + str(ns['root'] / 'include'),
                   str(c), str(ns['root'] / 'src/common/common.c'), '-o', str(exe)], check=True)
    sys.exit(subprocess.run(ns['wrap']() + [str(exe)]).returncode)
