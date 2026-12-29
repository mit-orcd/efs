/* K548: `efsd --rebuild-kv`. The order is what makes every interruption safe:
 *   marker mdraft/rebuild (the server refuses to start while it exists)
 *   kv.new: an empty engine holding both groups' import marks, synced
 *   applied.0 / applied.2 removed
 *   kv -> kv.damaged, kv.new -> kv
 *   marker removed
 * The marks are durable before kv.new becomes kv: a member keeps its cut log, so without them it would apply that
 * log over an empty store. */
#include "kv_rebuild.h"

#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

/* The unit stops the command after each step. */
#ifndef REBUILD_CUT
#define REBUILD_CUT(step) ((void)0)
#endif

static int exists(const char *p)
{
    struct stat st;
    if (lstat(p, &st) == 0)
        return 1;
    return errno == ENOENT ? 0 : -1;
}

int efs_kv_rebuild_pending(const char *mdraft)
{
    char p[EFS_MAX_PATH];
    snprintf(p, sizeof(p), "%s/rebuild", mdraft);
    return exists(p);
}

static int sync_dir(const char *dir)
{
    int fd = open(dir, O_RDONLY | O_DIRECTORY);
    if (fd < 0)
        return -1;
    int rc = fsync(fd);
    close(fd);
    return rc;
}

/* A flat directory of our own making (kv.new). */
static int remove_engine(const char *dir)
{
    DIR *d = opendir(dir);
    if (!d)
        return errno == ENOENT ? 0 : -1;
    struct dirent *e;
    int rc = 0;
    while (!rc && (e = readdir(d))) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, ".."))
            continue;
        char p[EFS_MAX_PATH];
        snprintf(p, sizeof(p), "%s/%s", dir, e->d_name);
        rc = unlink(p);
    }
    closedir(d);
    return rc ? rc : rmdir(dir);
}

static int new_engine(const char *dir)
{
    struct efs_kv_lsm_cfg cfg;
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_SYNC;
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    if (!kv)
        return EFS_ERR_IO;
    const uint8_t groups[2] = {0, 2};
    uint8_t key[7], one = 1;
    int rc = EFS_OK;
    for (int i = 0; i < 2 && rc == EFS_OK; i++) {
        efs_import_mark_key(groups[i], key);
        rc = efs_kv_put(kv, key, sizeof(key), &one, 1);
    }
    if (rc == EFS_OK)
        rc = efs_kv_lsm_sync_now(kv);
    efs_kv_lsm_close(kv);
    return rc;
}

#define FAIL(rc, ...) do { snprintf(err, errlen, __VA_ARGS__); ret = (rc); goto out; } while (0)

int efs_kv_rebuild(const char *mdraft, char *err, size_t errlen)
{
    char lock[EFS_MAX_PATH], id[EFS_MAX_PATH], mark[EFS_MAX_PATH], kv[EFS_MAX_PATH], fresh[EFS_MAX_PATH],
        old[EFS_MAX_PATH], applied[EFS_MAX_PATH];
    int ret = EFS_OK, lockfd;

    if (strlen(mdraft) >= sizeof(lock) - 32) {
        snprintf(err, errlen, "store path too long");
        return EFS_ERR_INVAL;
    }
    snprintf(lock, sizeof(lock), "%s/owner.lock", mdraft);
    snprintf(id, sizeof(id), "%s/identity.bin", mdraft);
    snprintf(mark, sizeof(mark), "%s/rebuild", mdraft);
    snprintf(kv, sizeof(kv), "%s/kv", mdraft);
    snprintf(fresh, sizeof(fresh), "%s/kv.new", mdraft);
    snprintf(old, sizeof(old), "%s/kv.damaged", mdraft);
    if (exists(id) != 1) {
        snprintf(err, errlen, "%s: no member identity; nothing was changed", mdraft);
        return EFS_ERR_NOT_FOUND;
    }
    /* The lock a running efsd holds on its store (member_store_open). */
    lockfd = open(lock, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (lockfd < 0) {
        snprintf(err, errlen, "%s: %s", lock, strerror(errno));
        return EFS_ERR_IO;
    }
    if (flock(lockfd, LOCK_EX | LOCK_NB) != 0) {
        int busy = errno == EWOULDBLOCK;
        snprintf(err, errlen, busy ? "%s is owned by a running efsd: stop it first; nothing was changed"
                                   : "%s: cannot lock the store", mdraft);
        close(lockfd);
        return busy ? EFS_ERR_BUSY : EFS_ERR_IO;
    }

    int marked = exists(mark), have_kv = exists(kv), have_new = exists(fresh), have_old = exists(old);
    if (marked < 0 || have_kv < 0 || have_new < 0 || have_old < 0)
        FAIL(EFS_ERR_IO, "%s: cannot look into the store", mdraft);
    if (!marked) {
        if (have_old)
            FAIL(EFS_ERR_EXIST, "%s is left from an earlier rebuild: remove it first; nothing was changed", old);
        if (!have_kv)
            FAIL(EFS_ERR_NOT_FOUND, "%s is missing; if it was moved, move it back first; nothing was changed", kv);
        int fd = open(mark, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0 || fsync(fd) != 0 || close(fd) != 0 || sync_dir(mdraft) != 0)
            FAIL(EFS_ERR_IO, "%s: %s", mark, strerror(errno));
        REBUILD_CUT(1);
    }
    if (!have_old) {
        if (remove_engine(fresh) != 0 || new_engine(fresh) != EFS_OK || sync_dir(mdraft) != 0)
            FAIL(EFS_ERR_IO, "%s: cannot make the new engine", fresh);
        REBUILD_CUT(2);
        for (int group = 0; group <= 2; group += 2) {
            snprintf(applied, sizeof(applied), "%s/applied.%d", mdraft, group);
            if (unlink(applied) != 0 && errno != ENOENT)
                FAIL(EFS_ERR_IO, "%s: %s", applied, strerror(errno));
        }
        if (sync_dir(mdraft) != 0)
            FAIL(EFS_ERR_IO, "%s: %s", mdraft, strerror(errno));
        REBUILD_CUT(3);
        if (rename(kv, old) != 0 || sync_dir(mdraft) != 0)
            FAIL(EFS_ERR_IO, "rename %s: %s", kv, strerror(errno));
        REBUILD_CUT(4);
        have_kv = 0;
        have_new = 1;
    }
    if (!have_kv) {
        if (!have_new || rename(fresh, kv) != 0 || sync_dir(mdraft) != 0)
            FAIL(EFS_ERR_IO, "%s: no new engine to put in place", fresh);
    } else if (have_new) {
        FAIL(EFS_ERR_EXIST, "%s holds kv, kv.new and kv.damaged: not a state this command leaves", mdraft);
    }
    REBUILD_CUT(5);
    if (unlink(mark) != 0 || sync_dir(mdraft) != 0)
        FAIL(EFS_ERR_IO, "%s: %s", mark, strerror(errno));
out:
    close(lockfd);
    return ret;
}
