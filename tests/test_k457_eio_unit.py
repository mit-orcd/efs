#!/usr/bin/env python3
"""K457 cell a: a store root that answers the fragment lookup with EIO is 'unreadable', not 'absent'.
src/server/writer.c is compiled whole with server_find_fragment_root cut from src/server/store.c; access() and the
fragment write are stubs. Four roots; the bad one is the least loaded, so placement "by load" would choose it.
  A  the bad root: the write lands on a healthy root and returns OK; one log line names the root and the errno, and a
     second PUT within the interval adds none.
  B  every root answers EIO: the PUT fails with the I/O error.
  C  healthy roots, the fragment on root 2: written there again (guard).
  D  root 1 bad, the fragment on root 2: found and written there.
  E  access() calls per PUT on healthy roots: 4 for a new fragment, 3 for one on root 2, as before the fix.
Both submit paths (the writer pool's and the inline one) are driven.
Run: python3 tests/test_k457_eio_unit.py"""
import os, subprocess, sys, tempfile

from sanitize_env import cflags, wrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
store = open(os.path.join(ROOT, "src", "server", "store.c")).read()
a = store.find("/* K457: only ENOENT says a root")   # absent on a build without the fix: the cells are red there
if a < 0:
    a = store.index("int server_find_fragment_root(struct efsd_server *s")
FIND = store[a:store.index("\n}\n", store.index("int server_find_fragment_root(struct efsd_server *s", a)) + 3]

C = r'''#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include "@SRC@/writer.c"
__thread uint64_t efs_tls_chunk_gen, efs_tls_retire_mark;
int efsd_pthread_create(pthread_t *t, void *(*f)(void *), void *a) { return pthread_create(t, NULL, f, a); }
uint64_t efs_iostats_now_us(void) { return 0; }
uint64_t efs_iostats_measure_us(void) { return 0; }
void efs_iostats_add(int c, uint64_t b, uint64_t u, int e) { (void)c; (void)b; (void)u; (void)e; }
void efs_hash_zero_fragment_len(size_t l, uint8_t o[EFS_SUM_SIZE]) { (void)l; memset(o, 0, EFS_SUM_SIZE); }
static char lines[64][512]; static int nlines;
void efs_telemetry_log(int level, const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); (void)level;
    if (nlines < 64) vsnprintf(lines[nlines++], sizeof lines[0], fmt, ap);
    va_end(ap);
}
static unsigned bad_mask, have_mask; static int wrote_root, access_calls;
static int k_access(const char *p, int m) {
    unsigned r = 0; (void)m; access_calls++;
    sscanf(p, "/k457/r%u/", &r);
    if (bad_mask >> r & 1) { errno = EIO; return -1; }
    if (have_mask >> r & 1) return 0;
    errno = ENOENT; return -1;
}
static void fragment_path_at(struct efsd_server *s, uint32_t ri, struct efs_export *ex, efs_ino_t ino,
                             uint32_t ci, uint32_t fi, char *path, size_t n)
{ (void)ex; (void)ino; (void)ci; (void)fi; snprintf(path, n, "%s/frag", s->storage_paths[ri]); }
#define access k_access
static int up_lookup(struct efsd_server *s, struct efs_export *ex, efs_ino_t ino,
                     uint32_t ci, uint32_t fi, int *result)
{ (void)s; (void)ex; (void)ino; (void)ci; (void)fi; (void)result; return 0; }
static void up_recovered(struct efsd_server *s) { (void)s; }

@FIND@
#undef access
static int put(void) {
    wrote_root = efs_tls_write_root;
    return bad_mask >> wrote_root & 1 ? EFS_ERR_IO : EFS_OK;
}
int server_write_fragment_with_sum_sync(struct efsd_server *s, struct efs_export *e, efs_ino_t i, uint32_t c, uint32_t f,
                                        const uint8_t *d, uint32_t l, const uint8_t k[EFS_SUM_SIZE])
{ (void)s; (void)e; (void)i; (void)c; (void)f; (void)d; (void)l; (void)k; return put(); }
int server_write_fragment_sync(struct efsd_server *s, struct efs_export *e, efs_ino_t i, uint32_t c, uint32_t f,
                               const uint8_t *d, uint32_t l)
{ (void)s; (void)e; (void)i; (void)c; (void)f; (void)d; (void)l; return put(); }

static struct efsd_server srv; static int fails;
static void check(int ok, const char *what) { printf("%s %s\n", ok ? "ok  " : "FAIL", what); fails += !ok; }
static int one_put(int pool, unsigned bad, unsigned have) {
    struct writer_job job; static uint8_t data[16];
    memset(&job, 0, sizeof job);
    job.s = &srv; job.op = WRITER_OP_FRAGMENT_WITH_SUM; job.data = data; job.data_len = sizeof data;
    job.ino = 9; job.chunk_index = 1;
    memset(&g_pool, 0, sizeof g_pool);
    g_pool.npaths = 4; g_pool.nwriters = pool;           /* pool=1, not running: the submit path picks, then runs */
    for (unsigned i = 0; i < 4; i++)
        g_pool.assigned_bytes[i] = bad >> i & 1 ? 0 : 1ull << 30;   /* the bad roots are the least loaded */
    bad_mask = bad; have_mask = have; wrote_root = -1;
    efs_tls_write_root = -1;
    return submit_and_wait(&job);
}
static int lines_naming(const char *root) {
    int n = 0;
    for (int i = 0; i < nlines; i++)
        n += strstr(lines[i], root) && (strstr(lines[i], "Input/output") || strstr(lines[i], "errno=5"));
    return n;
}
int main(void) {
    srv.storage_path_count = 4;
    for (int i = 0; i < 4; i++) snprintf(srv.storage_paths[i], sizeof srv.storage_paths[i], "/k457/r%d", i);
    for (int pool = 1; pool >= 0; pool--) {
        const char *how = pool ? "pool" : "inline";
        char m[160];
        int rc = one_put(pool, 1u << 1, 1u << 1);         /* A: the root that holds the fragment answers EIO */
        snprintf(m, sizeof m, "A %s: EIO root holding the fragment: PUT OK on a healthy root (rc=%d root=%d)", how, rc, wrote_root);
        check(rc == EFS_OK && wrote_root >= 0 && wrote_root != 1, m);
        rc = one_put(pool, 1u << 1, 1u << 1);
        snprintf(m, sizeof m, "A %s: one line names root r1 and the errno, none for the second PUT (%d)", how, lines_naming("/k457/r1"));
        check(lines_naming("/k457/r1") == 1, m);
        rc = one_put(pool, 0xfu, 0);                      /* B */
        snprintf(m, sizeof m, "B %s: every root answers EIO: the PUT fails EIO (rc=%d)", how, rc);
        check(rc == EFS_ERR_IO, m);
        rc = one_put(pool, 0, 1u << 2);                   /* C */
        snprintf(m, sizeof m, "C %s: healthy, fragment on r2: written there (rc=%d root=%d)", how, rc, wrote_root);
        check(rc == EFS_OK && wrote_root == 2, m);
        rc = one_put(pool, 1u << 1, 1u << 2);             /* D */
        snprintf(m, sizeof m, "D %s: r1 bad, fragment on r2: found and written there (rc=%d root=%d)", how, rc, wrote_root);
        check(rc == EFS_OK && wrote_root == 2, m);
        access_calls = 0; one_put(pool, 0, 0);            /* E: the healthy path probes no more than before */
        int fresh = access_calls;
        access_calls = 0; one_put(pool, 0, 1u << 2);
        snprintf(m, sizeof m, "E %s: access() per PUT, healthy: new fragment %d (4 roots), on r2 %d", how, fresh, access_calls);
        check(fresh == 4 && access_calls == 3, m);
    }
    printf("%s\n", fails ? "FAIL k457 unit" : "PASS k457 unit");
    return fails ? 1 : 0;
}
'''


def main():
    if sys.platform == "darwin":
        print("NOTRUN: Linux only (writer.c uses pthread_condattr_setclock)"); return 77
    body = C.replace("@SRC@", os.path.join(ROOT, "src", "server")).replace("@FIND@", FIND)
    with tempfile.TemporaryDirectory(prefix="k457-") as d:
        c, exe = os.path.join(d, "u.c"), os.path.join(d, "u")
        with open(c, "w") as f:
            f.write(body)
        r = subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-w", "-D_GNU_SOURCE",
                            "-I" + os.path.join(ROOT, "include"), "-I" + os.path.join(ROOT, "src", "server")] + cflags() +
                           ["-o", exe, c, os.path.join(ROOT, "src", "common", "metrics.c"), "-lpthread"],
                           capture_output=True, text=True)
        if r.returncode:
            print(r.stderr[:3000]); print("FAIL build"); return 1
        return subprocess.call(wrap() + [exe])


if __name__ == "__main__":
    sys.exit(main())
