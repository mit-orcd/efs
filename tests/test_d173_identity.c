/* D173: check the real identity codec before opening the member store. */
#include "../src/server/member_store.h"
#include "efs/common.h"
#include "efs/checksum.h"
#include "efs/byteorder.h"
#include <assert.h>
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>
#include <stdio.h>
#include <string.h>
#include "test_tmpdir.h"

/* Only the last two interruptions (lock alone, or mdraft alone) may be
 * retried without a root marker. Drive the actual lock and cleanup code. */
static void check_retry(void)
{
    char scratch[EFS_TEST_PATH], root[EFS_TEST_PATH+16], dir[EFS_TEST_PATH+32], err[512], removed[128];
    struct member_store ms;
    efs_test_path(scratch, sizeof(scratch), "d173-retry.XXXXXX");
    assert(efs_test_mkdtemp(scratch));
    snprintf(root, sizeof(root), "%s/store", scratch);
    assert(!mkdir(root, 0700));
    snprintf(dir, sizeof(dir), "%s/mdraft", root);
    assert(member_store_open(&ms, dir, 0, NULL, 0, err, sizeof(err)) == EFS_OK);
    uint64_t token = ms.token;
    member_store_close(&ms);
    int fd = open(root, O_RDONLY | O_DIRECTORY);
    assert(fd >= 0 && !mkdirat(fd, "data", 0700));
    int lock = openat(fd, ".efs-engine-lock", O_CREAT | O_EXCL | O_RDWR, 0600);
    assert(lock >= 0);
    uint8_t marker[128] = "EFSENG01";
    marker[8] = 1;
    marker[16] = marker[32] = 1;
    efs_store_be32(marker+52, 1);
    efs_hash(marker, 96, marker+96);
#define PREPARE() member_store_prepare_mode_change(&ms, dir, EFS_MEMBER_MODE_METADATA, root, \
                                                  removed, sizeof(removed), err, sizeof(err))
    assert(PREPARE() == EFS_ERR_UNSUPPORTED && !removed[0] && strstr(err, ".efs-engine"));
    int file = openat(fd, ".efs-engine", O_CREAT | O_EXCL | O_WRONLY, 0600);
    assert(file >= 0 && write(file, marker, sizeof(marker)) == sizeof(marker) && !close(file));
    assert(!flock(lock, LOCK_EX | LOCK_NB));
    assert(PREPARE() == EFS_ERR_BUSY && !removed[0]);
    assert(!close(lock) && !renameat(fd, ".efs-engine-lock", fd, "../saved-lock"));
    assert(PREPARE() == EFS_ERR_UNSUPPORTED && !removed[0] && strstr(err, ".efs-engine-lock"));
    assert(!faccessat(fd, "data", F_OK, 0) && !faccessat(fd, ".efs-engine", F_OK, 0));
    assert(!renameat(fd, "../saved-lock", fd, ".efs-engine-lock"));
    assert(PREPARE() == EFS_OK && strstr(removed, "data/") && strstr(removed, ".efs-engine"));
    member_store_close(&ms);
    lock = openat(fd, ".efs-engine-lock", O_CREAT | O_EXCL | O_RDWR, 0600);
    assert(lock >= 0 && !close(lock));
    assert(PREPARE() == EFS_OK && !strcmp(removed, " .efs-engine-lock"));
    member_store_close(&ms);
    assert(PREPARE() == EFS_OK && !removed[0]);
    assert(member_store_finish_mode_change(&ms, EFS_MEMBER_MODE_METADATA, err, sizeof(err)) == EFS_OK);
    assert(ms.token == token && ms.mode == EFS_MEMBER_MODE_METADATA);
    member_store_close(&ms);
    assert(!close(fd));
#undef PREPARE
}

static void check_stores(void)
{
    char scratch[EFS_TEST_PATH], root[EFS_TEST_PATH + 16], dir[EFS_TEST_PATH + 32];
    char path[EFS_TEST_PATH + 64], err[512];
    struct member_store ms;
    int change;
    efs_test_path(scratch, sizeof(scratch), "d173-identity.XXXXXX");
    assert(efs_test_mkdtemp(scratch));
    snprintf(root, sizeof(root), "%s/store", scratch);
    snprintf(dir, sizeof(dir), "%s/mdraft", root);
    assert(!mkdir(root, 0700));
    assert(member_store_open_mode(&ms, dir, EFS_MEMBER_MODE_METADATA, 0, 0, NULL, 0,
                                  err, sizeof(err)) == EFS_OK);
    assert(ms.created && ms.state == EFS_MEMBER_JOINING);
    uint64_t token = ms.token;
    member_store_close(&ms);
    assert(member_store_metadata_root_check(root) == EFS_OK);

    /* The wrapper owns log/, beside mdraft. No other control-root entries
     * or symbolic links qualify as its directory. */
    snprintf(path, sizeof(path), "%s/log", root);
    assert(!mkdir(path, 0700));
    assert(member_store_metadata_root_check(root) == EFS_OK);

    /* A preflight cannot change the token or mode. Only an explicit join retry may switch. */
    assert(member_store_identity_check(dir, EFS_MEMBER_MODE_FULL, 0, &change, err, sizeof(err))
           == EFS_ERR_UNSUPPORTED && !change && strstr(err, "mode mismatch"));
    assert(member_store_identity_check(dir, EFS_MEMBER_MODE_FULL, 1, &change, err, sizeof(err))
           == EFS_OK && change);
    assert(member_store_open(&ms, dir, 0, NULL, 0, err, sizeof(err)) == EFS_ERR_UNSUPPORTED);
    assert(member_store_open_mode(&ms, dir, EFS_MEMBER_MODE_METADATA, 0, 0, NULL, 0,
                                  err, sizeof(err)) == EFS_OK && ms.token == token);
    member_store_close(&ms);
    assert(member_store_open_mode(&ms, dir, EFS_MEMBER_MODE_FULL, 0, 1, NULL, 0,
                                  err, sizeof(err)) == EFS_OK && ms.token == token);
    member_store_close(&ms);
    assert(member_store_open(&ms, dir, 0, NULL, 0, err, sizeof(err)) == EFS_OK &&
           ms.token == token && ms.mode == EFS_MEMBER_MODE_FULL && !ms.created);
    member_store_close(&ms);

    /* A mismatched version with a valid checksum must not cause an upgrade or a new boot. */
    uint8_t before[EFS_IDENTITY_FILE_LEN], after[EFS_IDENTITY_FILE_LEN];
    snprintf(path, sizeof(path), "%s/identity.bin", dir);
    FILE *f = fopen(path, "r+b");
    assert(f && fread(before, 1, sizeof(before), f) == sizeof(before));
    efs_store_be32(before + 8, 18);
    efs_hash(before, sizeof(before) - 32, before + sizeof(before) - 32);
    assert(!fseek(f, 0, SEEK_SET) && fwrite(before, 1, sizeof(before), f) == sizeof(before) && !fclose(f));
    struct stat was, now;
    char boot[sizeof(path)];
    snprintf(boot, sizeof(boot), "%s/boot.bin", dir);
    assert(!stat(boot, &was));
    assert(member_store_open(&ms, dir, 0, NULL, 0, err, sizeof(err)) == EFS_ERR_UNSUPPORTED);
    assert(strstr(err, "another version (18, this build reads 19)"));
    assert(!stat(boot, &now) && now.st_ino == was.st_ino && now.st_mtime == was.st_mtime);
    f = fopen(path, "rb");
    assert(f && fread(after, 1, sizeof(after), f) == sizeof(after) && fgetc(f) == EOF && !fclose(f));
    assert(!memcmp(before, after, sizeof(before)));

    snprintf(path, sizeof(path), "%s/data", root);
    assert(!mkdir(path, 0700));
    assert(member_store_metadata_root_check(root) == EFS_ERR_UNSUPPORTED);
    snprintf(dir, sizeof(dir), "%s/founded", scratch);
    assert(member_store_open_mode(&ms, dir, EFS_MEMBER_MODE_METADATA, 1, 0, "127.0.0.1", 18600,
                                  err, sizeof(err)) == EFS_OK);
    member_store_close(&ms);
    assert(member_store_open_mode(&ms, dir, EFS_MEMBER_MODE_FULL, 0, 1, NULL, 0,
                                  err, sizeof(err)) == EFS_ERR_UNSUPPORTED && strstr(err, "mode mismatch"));
}

int main(void)
{
    uint8_t encoded[EFS_IDENTITY_FILE_LEN];
    struct member_store seed = {
        .state = EFS_MEMBER_SEED, .member_id = 1, .token = 8,
        .cluster = 9, .addr = "127.0.0.1", .port = 18600
    };
    struct member_store decoded = {0};
    char error[512];

    assert(member_store_identity_encode(&seed, encoded) == EFS_OK);
    uint32_t version = efs_load_be32(encoded + 8);
    if (version != 19) {
        fprintf(stderr, "D173: expected full identity version 19, got %u\n", version);
        return 1;
    }
    for (uint32_t mode = 0; mode <= 1; mode++) {
        seed.mode = mode;
        assert(member_store_identity_encode(&seed, encoded) == EFS_OK);
        assert(efs_load_be32(encoded + 108) == mode);
        assert(efs_load_be32(encoded + 8) == (mode ? 18u : 19u));
        assert(member_store_identity_decode(encoded, sizeof(encoded), &decoded, error, sizeof(error)) == EFS_OK);
        assert(decoded.mode == mode && decoded.token == seed.token);
    }
    seed.mode = 2;
    assert(member_store_identity_encode(&seed, encoded) == EFS_ERR_INVAL);
    seed.mode = EFS_MEMBER_MODE_FULL;
    assert(member_store_identity_encode(&seed, encoded) == EFS_OK);
    efs_store_be32(encoded + 108, 2);
    efs_hash(encoded, sizeof(encoded) - 32, encoded + sizeof(encoded) - 32);
    assert(member_store_identity_decode(encoded, sizeof(encoded), &decoded, error, sizeof(error))
           == EFS_ERR_UNSUPPORTED && decoded.mode == EFS_MEMBER_MODE_METADATA);
    efs_store_be32(encoded + 108, 0);
    efs_store_be32(encoded + 8, 18);
    efs_hash(encoded, sizeof(encoded) - 32, encoded + sizeof(encoded) - 32);
    assert(member_store_identity_decode(encoded, sizeof(encoded), &decoded, error, sizeof(error))
           == EFS_ERR_UNSUPPORTED);
    assert(strstr(error, "another version (18, this build reads 19)"));
    check_stores();
    check_retry();
    puts("PASS D173 full 19, metadata 18, mode, explicit retry, seed and version refusal");
    return 0;
}
