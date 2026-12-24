#!/usr/bin/env python3
"""K490: a lost short LAST chunk is rewritten only by a write of the whole chunk.

The chunk's old bytes cannot be read (fewer than two copies). The file ends OLD bytes into the chunk. A write that does
not cover all 128 KiB would store zeros over everything outside it, and neither the published size nor the row shows
that nothing lies there: another client's whole-chunk O_APPEND is in the row, returned by its fsync(), while its end is
still owed to the size (K194). So the flush answers EIO and stores nothing; C3's stored length in the row (1.1) is what
would make the wider case decidable.

The production flush functions are test_k274_skip_flush_read.py's, with the data read failing.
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
covers = '#define dcache_row_if_covers(i, c, o, n, r, h) 0\n' # dcache_own.block's
assert code.count(covers) == 1
code = code.replace(covers, '')
i = code.index('\n}\n', code.index('static int dcache_fetch_merge_base')) + 3
code = code[:i] + ns['fn'](ns['write'], 'dcache_row_if_covers') + '\n' + code[i:]
read = "reads++; memset(b, 'B', n); row(o); *h = 1; return EFS_OK;"
assert code.count(read) == 1
client = 'static struct { int meta_flush_started; } g_client;'
assert code.count(client) == 1
code = code.replace(client, 'static struct { int meta_flush_started; efs_export_id_t export_id; } g_client;')
stub = 'static int efs_client_rpc_getattr(efs_export_id_t x, efs_ino_t i, struct efs_inode *o) { (void)x; (void)i; (void)o; return EFS_ERR_NET; }'
assert code.count(stub) == 1
code = code.replace(stub, '#define OLD 40000 /* the published file ends this far into the chunk */\n'
                    'static uint64_t published = OLD; static int getattr_rc;\n'
                    'static int efs_client_rpc_getattr(efs_export_id_t x, efs_ino_t i, struct efs_inode *o) '
                    '{ (void)x; (void)i; o->size = published; return getattr_rc; }')
code = code.replace(read, "(void)b; (void)n; reads++; row(o); *h = 1; return EFS_ERR_IO;")
pull = 'int efs_client_pull_chunks_range_absent(efs_ino_t i, uint32_t a, uint32_t b, uint8_t *absent) {'
assert code.count(pull) == 1
code = code.replace(pull, pull + ' if (++row_pulls == peer_at_pull) published = OLD + 1;')
code = code.replace('#define OLD 40000', 'static int row_pulls, peer_at_pull;\n#define OLD 40000')
row = 'o->deltas[0].generation = 8; o->deltas[0].off = 4096; o->deltas[0].len = 4096;\n'
assert code.count(row) == 1
code = code.replace(row, row + '    if (peer_image) o->ndelta = 0;\n')
code = code.replace('static uint64_t server_gen = 7;', 'static uint64_t server_gen = 7; static int peer_image, puts_done;')
check = 'static void check_put(const uint8_t *p, uint64_t bg, uint32_t off, uint32_t len, const struct efs_chunk_entry *o) {'
assert code.count(check) == 1
code = code.replace(check, check + ' puts_done++;')
shape = 'o->ndelta == 1 && o->delta_seq == 11 && o->deltas[0].generation == 8'
assert code.count(shape) >= 1
code = code.replace(shape, 'peer_image || (' + shape + ')')
# the put stub of the whole harness compares against its own image; here only the result is asked
code += r'''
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
    want_bg = want_obs_gen = server_gen; reads = 0; puts_done = 0;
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
            puts_done++; /* the image handed to the PUT: zeros past what was written */
            free(copy);
        }
    }
    int ok = rc == want_rc && (want_rc == EFS_OK) == (puts_done != 0);
    /* A refused entry stays dirty: every later flush of the file meets it, the one truncate runs first included. */
    printf("K490 %-44s %-10s rc %d puts %d dirty %d, want rc %d: %s\n", name, slot ? "slot flush" : "steal", rc,
           puts_done, e->dirty, want_rc, ok ? "ok" : "FAIL");
    if (want_rc != EFS_OK)
        ok = ok && e->dirty;
    return !ok;
}
int main(void) {
    int bad = 0;
    for (int slot = 0; slot < 2; slot++) {
        bad |= arm("whole chunk (control)", 0, CS, EFS_OK, slot);
        bad |= arm("start to the old end", 0, OLD, EFS_ERR_IO, slot);
        bad |= arm("start to past the old end", 0, OLD + 100, EFS_ERR_IO, slot);
        bad |= arm("one old byte short at the end", 0, OLD - 1, EFS_ERR_IO, slot);
        /* The other client's whole-chunk append is the row (generation 9); its fsync() returned 0; size still OLD. */
        server_gen = 9; peer_image = 1;
        bad |= arm("peer's whole-chunk append, size not yet raised", 0, OLD, EFS_ERR_IO, slot);
        server_gen = 7; peer_image = 0;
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
