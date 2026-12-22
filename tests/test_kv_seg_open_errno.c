/* K353: kv_seg_open reports why an open(2) failed. Only ENOENT is "not found";
 * EMFILE (process out of descriptors) must not look like a missing segment. */
#include "../src/kv/kv_lsm_internal.h"
#include "test_tmpdir.h"
#include <stdarg.h>
#include <sys/stat.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <unistd.h>

static int inject_errno; /* nonzero: the next read-only open() fails with it */
static int fault_open(const char *path, int flags, ...)
{
    if (inject_errno && flags == O_RDONLY) {
        errno = inject_errno;
        inject_errno = 0;
        return -1;
    }
    mode_t m = 0;
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        m = (mode_t)va_arg(ap, int);
        va_end(ap);
    }
    return open(path, flags, m);
}
#define open fault_open
#include "../src/kv/kv_seg.c"
#undef open

/* Runs n opens that fail with e and returns how many "kv-seg:" lines they printed on stderr. */
static int log_lines(const char *path, int e, int n)
{
    char tmp[EFS_TEST_PATH], buf[8192] = "";
    struct kv_seg *x = NULL;
    int lf, saved, cnt = 0;
    FILE *f;

    efs_test_path(tmp, sizeof(tmp), "efs-seg-log-XXXXXX");
    lf = efs_test_mkstemp(tmp);
    assert(lf >= 0);
    fflush(stderr);
    saved = dup(2);
    dup2(lf, 2);
    while (n--) {
        inject_errno = e;
        (void)kv_seg_open(path, &x);
    }
    fflush(stderr);
    dup2(saved, 2);
    close(saved);
    close(lf);
    f = fopen(tmp, "r");
    buf[fread(buf, 1, sizeof(buf) - 1, f)] = 0;
    fclose(f);
    unlink(tmp);
    for (const char *p = buf; (p = strstr(p, "kv-seg:")); p++)
        cnt++;
    return cnt;
}

int main(void)
{
    char path[EFS_TEST_PATH], miss[EFS_TEST_PATH + 8];
    uint8_t k[2] = {1, 2}, v[3] = {3, 4, 5};
    struct kv_seg_w *w = NULL;
    struct kv_seg *s = NULL;
    struct rlimit old, lim;
    int fillers[64], nf = 0, rc;

    efs_test_path(path, sizeof(path), "efs-seg-errno-XXXXXX");
    int fd = efs_test_mkstemp(path);
    assert(fd >= 0);
    close(fd);
    unlink(path);
    assert(!kv_seg_w_open(path, &w));
    assert(!kv_seg_w_add(w, KV_OP_PUT, k, sizeof(k), v, sizeof(v)));
    assert(!kv_seg_w_finish(w));

    snprintf(miss, sizeof(miss), "%s.none", path);
    assert(kv_seg_open(miss, &s) == EFS_ERR_NOT_FOUND); /* ENOENT stays absent */

    assert(!getrlimit(RLIMIT_NOFILE, &old));
    lim = old;
    lim.rlim_cur = 40;
    assert(!setrlimit(RLIMIT_NOFILE, &lim));
    while (nf < 64 && (fillers[nf] = open("/dev/null", O_RDONLY)) >= 0)
        nf++;
    assert(nf < 64 && errno == EMFILE);
    rc = kv_seg_open(path, &s);          /* the segment exists and is valid */
    printf("kv_seg_open under EMFILE rc=%d\n", rc);
    while (nf > 0)
        close(fillers[--nf]);
    assert(!setrlimit(RLIMIT_NOFILE, &old));
    assert(rc != EFS_ERR_NOT_FOUND && rc != EFS_OK && !s);
    assert(rc == EFS_ERR_BUSY);
    /* Injected errnos (no system-wide exhaustion): each keeps its own code, never NOT_FOUND. */
    inject_errno = EMFILE;
    assert(kv_seg_open(path, &s) == EFS_ERR_BUSY && !s);
    inject_errno = ENFILE;
    assert(kv_seg_open(path, &s) == EFS_ERR_NOMEM && !s);
    inject_errno = EACCES;
    assert(kv_seg_open(path, &s) == EFS_ERR_IO && !s);
    inject_errno = ENOENT;
    assert(kv_seg_open(path, &s) == EFS_ERR_NOT_FOUND && !s);
    /* One line per state change: repeated EMFILE prints once, a success re-arms it. */
    assert(log_lines(path, EMFILE, 5) == 1);
    assert(!kv_seg_open(path, &s));      /* descriptors back: opens fine */
    kv_seg_close(s);
    assert(log_lines(path, EMFILE, 5) == 1);
    assert(!kv_seg_open(path, &s));
    kv_seg_close(s);
    unlink(path);
    puts("kv_seg_open errno mapping PASS");
    return 0;
}
