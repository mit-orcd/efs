/* K353: kv_seg_open reports why an open(2) failed. Only ENOENT is "not found";
 * EMFILE (process out of descriptors) must not look like a missing segment. */
#include "../src/kv/kv_lsm_internal.h"
#include "test_tmpdir.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <unistd.h>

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
    assert(!kv_seg_open(path, &s));      /* descriptors back: opens fine */
    kv_seg_close(s);
    unlink(path);
    puts("kv_seg_open errno mapping PASS");
    return 0;
}
