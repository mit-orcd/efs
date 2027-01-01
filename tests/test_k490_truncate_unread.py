#!/usr/bin/env python3
"""K490: ftruncate() on a file with bytes no flush can store (their chunk's old data is unreadable) succeeds.

A 4 KiB write() into a lost chunk is accepted, and every flush of it answers EIO; so did the flush a truncate runs
first. The truncate must succeed: it steps past the unreadable chunk, flushes every other one, and after the cut drops
the unflushed bytes past the new end. Bytes below the new end stay dirty. A refused truncate drops nothing.

The real efs_fuse_truncate_run over the real dcache_flush_ino_pass and dcache_steal_dirty (test_k274_skip_flush_read.py's
harness, two chunks); PUT, the truncate RPC and the read of the old chunk are stubs.
Run: python3 tests/test_k490_truncate_unread.py"""
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import csrc  # noqa: E402

ns = {'__file__': str(here / 'test_k274_skip_flush_read.py'), '__name__': 'k274'}
exec((here / 'test_k274_skip_flush_read.py').read_text().split('\ndef run(')[0], ns)
write, fn = ns['write'], ns['fn']


def sub(s, a, b):
    assert s.count(a) == 1, a
    return s.replace(a, b)


code = ns['program'](write).split('int main(void) {')[0]
code = sub(code, 'static struct { struct dcache_ent e[1]; } g_dcache;', 'static struct { struct dcache_ent e[2]; } g_dcache;')
code = sub(code, '(void)s; (void)i; (void)c; return &g_dcache.e[0]; }', '(void)s; (void)i; return &g_dcache.e[c]; }')
code = sub(code, "(void)i; (void)c; reads++; memset(b, 'B', n); row(o); *h = 1; return EFS_OK;",
           "(void)i; reads++; row(o); *h = 1; if (c == 0 && read_rc != EFS_OK) return read_rc; "
           "memset(b, 'B', n); return EFS_OK;")
code = sub(code, 'static int reads, pulls,', 'static int read_rc; static int reads, pulls,')
# what a truncate adds to write.c, when it is there
new = ''
m = re.search(r'^static __thread int t_truncating;.*$', write, re.M)
if m:
    new = m.group(0) + '\n' + ''.join(fn(write, n) + '\n' for n in ('dcache_truncate_unread_ent', 'dcache_truncate_skips'))
    for n in ('efs_dcache_truncate_scope', 'efs_dcache_truncate_unread'):
        a = re.search(r'^void ' + n + r'\([^;]+?\)\n\{', write, re.M)
        new += write[a.start():write.index('\n}', a.end()) + 2] + '\n'
# the flush a truncate really runs: efs_dcache_flush_ino over the real windows (src/client/put_window.c)
for line in ('put_win_open(efs_ino_t', 'put_win_close(efs_ino_t', 'put_win_failed(efs_ino_t', 'put_win_busy(efs_ino_t'):
    code, n = re.subn(r'^static \w+ ' + re.escape(line) + r'.*$', '', code, flags=re.M)
    assert n == 1, line
code = '#include "put_window.h"\n#include "progress.h"\n' + code
flush = fn(write, 'dcache_landed_seq') + '\n' + fn(write, 'dcache_flush_ci') + '\n'
a = re.search(r'^int efs_dcache_flush_ino\([^;]+?\)\n\{', write, re.M)
flush += write[a.start():write.index('\n}', a.end()) + 2] + '\n'
ns_src = csrc.module('efs_fuse')
i = ns_src.index('static int efs_fuse_truncate_run(')
truncate_run = ns_src[i:ns_src.index('\n}\n', i) + 3]

if 'base_unread;' in write:
    new = '#define HAVE_BASE_UNREAD\n' + new
code = "#include <sys/types.h>\n#include <unistd.h>\n" + code + r'''
struct flush_pipe { int rc; };
static int puts_of[2];
static void flush_pipe_init(struct flush_pipe *p) { p->rc = EFS_OK; }
static int flush_pipe_add(struct flush_pipe *p, efs_ino_t i, uint32_t ci, uint8_t *copy, uint32_t len, uint64_t bg,
                          uint64_t seq, uint32_t end, uint32_t off, uint32_t dlen, const struct efs_chunk_entry *o) {
    (void)p; (void)i; (void)len; (void)bg; (void)seq; (void)end; (void)off; (void)dlen; (void)o;
    puts_of[ci]++; free(copy); g_dcache.e[ci].snapshots--; return EFS_OK;
}
static int flush_pipe_drain(struct flush_pipe *p) { return p->rc; }
#define dcache_prepare_pressure(...) 0 /* foreground flush only */
static int dcache_dirty_cis_of(efs_ino_t i, uint32_t **out) {
    (void)i; int n = 0; *out = malloc(2 * sizeof(**out));
    for (uint32_t c = 0; c < 2; c++) if (g_dcache.e[c].dirty) (*out)[n++] = c;
    return n;
}
static uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
static int efs_client_rpc_past_deadline(void) { return 0; }
void efs_dcache_drop_if_clean(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
#define dcache_steal_dirty dcache_steal_dirty_budgeted
''' + new + fn(write, 'dcache_flush_ino_pass') + r'''
static int dcache_flush_capture(efs_ino_t i, struct put_win_flush *r) {
    (void)i;
    for (uint32_t c = 0; c < 2; c++) if (g_dcache.e[c].dirty) put_win_flush_add(r, c);
    return put_win_flush_captured(r);
}
static int dcache_flush_owned_pass(efs_ino_t i, struct put_win_flush *r, uint64_t q) { (void)i; (void)r; (void)q; assert(0); return -1; }
static int dcache_own_look(efs_ino_t i, uint32_t c, uint64_t a, uint64_t b, int d, uint64_t *w) {
    (void)i; (void)c; (void)a; (void)b; (void)d; (void)w; assert(0); return 0; }
static int dcache_flush_ino_devel(efs_ino_t i) { /* a pass, the windows, a pass: none is open here */
    int rc = dcache_flush_ino_pass(i, 0);
    return rc == EFS_OK ? dcache_flush_ino_pass(i, 0) : rc;
}
uint64_t efs_net_deadline_ms(void) { return 0; }
void efs_buf_pressure_progress(void) {}
#define EFS_METRIC_SCOPE(x) ((void)0)
#define EFS_FLUSH_ROUNDS_MS 200u
''' + flush + r'''
typedef uint64_t fuse_ino_t;
struct fuse_file_info { uint64_t fh; };
struct fuse_ctx { uint32_t uid, gid; };
static int cut_rc, cuts;
static int virt_kind(fuse_ino_t i) { (void)i; return 0; }
static int efs_client_stat_refresh(efs_ino_t i, struct efs_inode *r) { (void)i; (void)r; return EFS_OK; }
static const struct fuse_ctx *ll_ctx(void) { return 0; }
static int check_access(struct efs_inode *r, uint32_t u, uint32_t g, int w) { (void)r; (void)u; (void)g; (void)w; return 0; }
static int fuse_kill_privileges(fuse_ino_t i) { (void)i; return 0; }
static int efs_append_flush_report(const char *c, efs_ino_t i) { (void)c; return efs_dcache_flush_ino(i); }
static int efs_client_truncate(efs_ino_t i, uint64_t n) { (void)i; (void)n; cuts++; return cut_rc; }
static int efs_rc_to_errno(int rc) { return rc == EFS_OK ? 0 : rc == EFS_ERR_BUSY ? -16 : -5; }
''' + truncate_run + r'''
/* One dirty chunk: the application's bytes [0, len) of it, its old data not loaded. */
static void dirty(uint32_t ci, uint32_t len) {
    struct dcache_ent *e = &g_dcache.e[ci];
    free(e->data);
    own_zap(e);
    memset(e, 0, sizeof(*e));
    if (!len)
        return;
    *e = (struct dcache_ent){ .ino = 7, .ci = ci, .data = calloc(1, CS), .len = CS, .dirty = 1, .wend = len };
    own_zap(e);
    own_add(e, 0, len);
    memset(e->data, 'n', len);
}
/* bytes of chunk ci still this mount's own, and unflushed */
static uint32_t kept(uint32_t ci) {
    struct dcache_ent *e = &g_dcache.e[ci];
    uint32_t n = 0;
    while (e->dirty && n < e->wend && e->data[n] == 'n') n++;
    return n;
}
static int bad, was_unread, owned;
static void arm(const char *name, uint32_t len0, uint32_t len1, uint64_t size, int rrc, int trc, int want,
                uint32_t want0, int want_put1) {
    dirty(0, len0); dirty(1, len1);
#ifdef HAVE_BASE_UNREAD
    g_dcache.e[0].base_unread = (uint8_t)was_unread;
#endif
    static struct efs_writer_state ws; ws.has_publication = 1;
    g_dcache.e[0].writer = owned ? &ws : NULL;
    g_dcache.e[0].next = &g_dcache.e[1]; /* steal walks the slot's chain */
    read_rc = rrc; cut_rc = trc; cuts = 0; puts_of[0] = puts_of[1] = 0; no_row = no_local = 0; lost = UINT64_MAX;
    struct fuse_file_info h = {5};
    int rc = efs_fuse_truncate_run(7, (off_t)size, &h);
    int ok = rc == want && kept(0) == want0 && puts_of[1] == want_put1 && !kept(1);
    printf("K490 %-52s truncate rc %d, chunk 0 keeps %u, chunk 1 flushed %d, want %d %u %d: %s\n", name, rc, kept(0),
           puts_of[1], want, want0, want_put1, ok ? "ok" : "FAIL");
    bad |= !ok;
}
int main(void) {
    arm("to 0 after a failed partial write", 4096, 0, 0, EFS_ERR_DECODE, EFS_OK, 0, 0, 0);
    arm("to 0, a readable chunk after the lost one", 4096, CS, 0, EFS_ERR_IO, EFS_OK, 0, 0, 1);
    arm("inside the lost chunk: bytes below the end stay", 4096, 0, 2048, EFS_ERR_DECODE, EFS_OK, 0, 2048, 0);
    arm("past the lost chunk: all its bytes stay", 4096, 0, 2 * (uint64_t)CS, EFS_ERR_DECODE, EFS_OK, 0, 4096, 0);
    arm("refused truncate drops nothing", 4096, 0, 0, EFS_ERR_DECODE, EFS_ERR_BUSY, -EIO, 4096, 0);
    arm("a busy read is not an unreadable chunk", 4096, 0, 0, EFS_ERR_BUSY, EFS_OK, -EIO, 4096, 0);
    arm("readable chunk (control)", 4096, 0, 0, EFS_OK, EFS_OK, 0, 0, 0);
    /* The verdict is the latest failure's: an earlier unreadable one must not let a busy flush pass. */
    was_unread = 1;
    arm("busy after an earlier unreadable read", 4096, 0, 0, EFS_ERR_BUSY, EFS_OK, -EIO, 4096, 0);
    was_unread = 0;
    /* The drop leaves writer-state entries, so the flush must not step past one. */
    owned = was_unread = 1;
    arm("a writer-state entry is not stepped past", 4096, 0, 0, EFS_ERR_DECODE, EFS_OK, -EIO, 4096, 0);
    owned = was_unread = 0;
    printf("K490 truncate over unreadable bytes %s\n", bad ? "FAIL" : "PASS");
    free(g_dcache.e[0].data); free(g_dcache.e[1].data);
    return bad;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k490-trunc-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = Path(d) / 't'
    subprocess.run(shlex.split('cc') + ns['cflags']() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-Wno-unused-function', '-Wno-unused-variable', '-pthread', '-I' + str(ns['root'] / 'include'),
                   str(c), str(ns['root'] / 'src/common/common.c'),
                   '-I' + str(ns['root'] / 'src/client'), str(ns['root'] / 'src/client/put_window.c'),
                   str(ns['root'] / 'src/client/progress.c'), '-o', str(exe)], check=True)
    sys.exit(subprocess.run(ns['wrap']() + [str(exe)]).returncode)
