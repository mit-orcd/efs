#!/usr/bin/env python3
"""K474: a refused allocation of the own-byte record. The piece is refused with -ENOMEM before anything changes: no
entry appears, a cached body keeps its bytes and stays as clean or dirty as it was, and the write path never hands the
piece to write-back (which would report it written). The flush, snapshot and replay copies are on the stack: nothing
there can be refused. Production write-side functions (test_k274_lazy_load.py's harness)."""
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
static uint8_t before[CS];
/* the entry after a whole-chunk write: a body, no record */
static struct dcache_ent *whole(int dirty) {
    struct dcache_ent *e = &g_dcache.e[0];
    reset();
    uint8_t *chunk = malloc(CS); memset(chunk, 'W', CS);
    struct dcache_init in = { 1, 0, 1, 0, 0, 0, NULL };
    assert(dcache_store_owned_locked(7, 0, chunk, CS, &in) == 0 && !e->own);
    e->dirty = dirty;
    memcpy(before, e->data, CS);
    return e;
}
int main(void) {
    struct dcache_ent *e = &g_dcache.e[0];
    (void)flush; (void)counts; (void)put; (void)nruns; (void)run0;
    memset(src, 'x', CS);
    own_refused = 1;
    /* a first piece: no entry afterwards */
    reset();
    assert(dcache_load_and_patch(7, 0, 100, src, 3, CS) == -ENOMEM);
    assert(!e->data && !e->own && !e->ino);
    /* into a cached body, clean and dirty: not a byte, not the state */
    for (int dirty = 0; dirty < 2; dirty++) {
        e = whole(dirty);
        uint64_t mutation = e->mutation;
        assert(dcache_patch(7, 0, 100, src, 3) == -ENOMEM);
        assert(dcache_load_and_patch(7, 0, 100, src, 3, CS) == -ENOMEM);
        assert(!memcmp(e->data, before, CS) && e->dirty == dirty && !e->own && e->mutation == mutation);
        uint8_t *chunk = malloc(CS); memset(chunk, 0, CS);
        uint64_t *none = NULL; /* the caller's record could not be had */
        struct dcache_init in = { 1, 7, 0, 100, 3, 0, &none };
        assert(dcache_merge_owned(7, 0, 100, src, 3, chunk, CS, &in) == -ENOMEM);
        /* a store that would replace the body */
        assert(dcache_store_owned_locked(7, 0, chunk, CS, &in) == -ENOMEM);
        assert(!memcmp(e->data, before, CS) && e->dirty == dirty && !e->own && e->mutation == mutation);
        free(chunk);
    }
    /* an entry that holds its record needs no other: a piece the lazy entry refuses to defer is still taken */
    own_refused = 0;
    reset(); put(0, CS / 2, 1);
    assert(IS_LAZY(e) && e->own);
    own_refused = 1;
    assert(dcache_load_and_patch(7, 0, CS - 3, src, 3, CS) == 0 && !memcmp(e->data + CS - 3, src, 3));
    /* a whole-chunk write needs no record: never refused for one */
    reset(); (void)whole(1);
    own_refused = 0;
    reset();
    /* an entry longer than the record covers (256 KiB): no record, refused, nothing changes and nothing is marked */
    reset();
    e->data = malloc(2 * CS); memset(e->data, 'Q', 2 * CS); e->ino = 7; e->len = 2 * CS; e->have_base = 1;
    assert(dcache_patch(7, 0, CS + CS / 2, src, 10) == -ENOMEM);
    assert(!e->own && !e->dirty && e->data[CS + CS / 2] == 'Q');
    reset();
    puts("K474 nomem unit PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k474n-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = Path(d) / 't'
    subprocess.run(shlex.split('cc') + ns['cflags']() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                   '-pthread', '-I' + str(ns['root'] / 'include'), str(c), str(ns['root'] / 'src/common/common.c'),
                   '-o', str(exe)], check=True)
    subprocess.run(ns['wrap']() + [str(exe)], check=True)
# the FUSE write path: both places that fall back to write-back leave -ENOMEM alone
fuse = (ns['root'] / 'src/client/efs_fuse/write.c').read_text()
assert fuse.count('patch_rc == -ENOMEM') == 2, 'efs_fuse/write.c'
