#!/usr/bin/env python3
"""K527 red-before: two uploads of one part, the first stored, the second refused: the replay lays the first one's bytes
over what another mount stored in between. Harness and sliced src/client/write.c of tests/test_k501_after_answer.py
(the PUT and the row are modelled there); the upload count goes down through the real dcache_snapshot_done_locked()."""
from pathlib import Path
import subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
root = Path(__file__).resolve().parents[1]
base = root / 'tests/test_k501_after_answer.py'
text = base.read_text()
ns = {'__file__': str(base)}
exec(text[:text.index('from sanitize_env import')], ns)
code = ns['code'][:ns['code'].index('\nint main(void) {\n    int hole')]
stub = 'static int dcache_snapshot_done_locked(struct dcache_ent *e) { e->snapshots--; return 0; }'
assert stub in code
code = code.replace(stub, ns['ns']['fn'](ns['write'], 'dcache_snapshot_done_locked'))
code += '\n' + r'''
/* what dcache_put_now() records for the object, then its caller's count going down */
static uint64_t put_over(uint64_t gen) {
    struct dcache_ent *e = &g_dcache.e[0];
    uint64_t seq = e->snap_seq;
    e->object_gen = gen; e->object_seq = seq;
    (void)dcache_snapshot_done_locked(e);
    return seq;
}
/* A: w0, uploaded, its record sent; w1 far away, uploaded. first: the first record is answered stored (1) or not
 * stored at all (0). b: the other mount then stores 'B' at w0. The second record is refused and the replay runs.
 * 1: the row is wrong. */
static int later(int first, int b) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    memset(row_img, 'a', CS); have_row = 1;
    part_write(W0, 'w');
    flush_part(0);
    uint32_t a_off = put_off, a_len = put_len;
    static uint8_t a_img[CS];
    memcpy(a_img, sent, CS);
    uint64_t a_seq = put_over(101);
    struct efs_chunk_rec r = { .ino = 7, .chunk_index = 0, .chunk_generation = 101, .base_gen = 3 };
    dcache_cycle_sent(&r, a_seq);
    part_write(100000, 'w');
    flush_part(0);
    (void)put_over(102);
    if (first) {
        if (a_len) memcpy(row_img + a_off, a_img + a_off, a_len);
        else memcpy(row_img, a_img, CS);
        (void)dcache_note_committed(7, 0, 3, 101, a_seq);
    }
    if (b) memcpy(row_img + W0, "BBBB", 4);
    reads = pulls = no_row = no_local = 0; pulls = 1; lost = UINT64_MAX; server_gen = 7; cas = 1;
    memset(sent, 0, CS); put_off = put_len = 0;
    int rc = e->data ? dcache_replay_stale_ex_budgeted(7, 0, 0) : EFS_OK;
    cas = 0; have_row = 0;
    if (rc == EFS_OK && (put_len || sent[W0] || sent[100000])) stored_on_row();
    /* B wrote after A's first upload was stored: B's bytes stay. Otherwise A's accepted bytes are on the row. */
    int ok = rc == EFS_OK && row_img[W0] == (b && first ? 'B' : 'w') && RUN(row_img, 100000);
    printf("first %s, B %s, second refused: replay rc=%d, row w0='%c' w1='%c' %s\n", first ? "stored" : "not stored",
           b ? "wrote at w0" : "did not write", rc, row_img[W0], row_img[100000], ok ? "ok" : "WRONG");
    return !ok;
}
int main(void) {
    int control = later(1, 0) | later(0, 0);
    int red = later(1, 1);
    printf("controls %s; B's bytes after a refused later upload %s\n", control ? "RED" : "green",
           red ? "RED: replaced by A's older ones (K527)" : "green");
    free(g_dcache.e[0].data);
    return control || red;
}
'''
from sanitize_env import cflags, wrap
with tempfile.TemporaryDirectory(prefix='efs-k527-') as d:
    c = Path(d) / 't.c'; c.write_text(code)
    b = subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', *cflags(), '-pthread', '-I' + str(root / 'include'),
                        str(c), str(root / 'src/common/common.c'), '-o', str(c.with_suffix(''))],
                       capture_output=True, text=True)
    if b.returncode:
        sys.exit('build failed:\n' + b.stderr[-4000:])
    p = subprocess.run(wrap() + [str(c.with_suffix(''))], capture_output=True, text=True, timeout=30)
    print(p.stdout, end='')
    if p.returncode:
        sys.exit(f'K527 refused later upload: FAIL (rc {p.returncode}) {p.stderr[-1500:]}')
print('K527 refused later upload: the other mount\'s bytes stay PASS')
