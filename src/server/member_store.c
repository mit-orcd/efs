/* Store ownership, the durable boot counter and the persisted member
 * identity with the committed membership. See member_store.h. */
#include "member_store.h"
#include "efs/protocol.h"
#include "efs/checksum.h"
#include "efs/common.h"
#include "efs/kv_lsm.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

static const uint8_t boot_magic[8] = {'E', 'F', 'S', 'B', 'O', 'O', 'T', 0};
static const uint8_t ident_magic[8] = {'E', 'F', 'S', 'I', 'D', 'N', 'T', 0};
#define BOOT_VERSION 1u
/* 4: the store's pending receipts have a row beside them (K218, KV key kind 65); a version 3 store may hold records
 * without one. */
/* 5: a lock record's value is the type and the number of the request that granted it (K226); a version 4 store holds
 * one-byte lock values. */
/* 15: the fence history carries complete_from (format 3) and a publication pin the staged reach (K208). */
/* 16: fragment checksums are 8 bytes in rows, raft log, tickets and fragment records (K363). */
/* 19: directory stamps are under key kind 70 (D265). 16, what 1.0.0 to 1.0.4 wrote, is refused: no take-over. */
#define IDENT_VERSION 19u
#define IDENT_METADATA_VERSION 18u /* D173, mode stored in the reserved word */
#define IDENT_MODE_AT 108u
#define IDENT_SUM_AT (EFS_IDENTITY_FILE_LEN - 32u)

static void ms_err(char *err, size_t errlen, const char *fmt, ...)
{
    if (!err || !errlen)
        return;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(err, errlen, fmt, ap);
    va_end(ap);
}


static void put64(uint8_t *p, uint64_t v)
{
    efs_store_be32(p, (uint32_t)(v >> 32));
    efs_store_be32(p + 4, (uint32_t)v);
}

static uint64_t get64(const uint8_t *p)
{
    return (uint64_t)efs_load_be32(p) << 32 | efs_load_be32(p + 4);
}
static uint64_t check64(const uint8_t *p, size_t n)
{
    uint8_t d[EFS_HASH_SIZE];
    efs_hash(p, n, d);
    return get64(d);
}

void member_store_boot_encode(uint64_t counter, uint8_t out[EFS_BOOT_FILE_LEN])
{
    memset(out, 0, EFS_BOOT_FILE_LEN);
    memcpy(out, boot_magic, 8);
    efs_store_be32(out + 8, BOOT_VERSION);
    put64(out + 16, counter);
    put64(out + 24, check64(out, 24));
}

int member_store_boot_decode(const uint8_t *in, size_t len, uint64_t *counter)
{
    if (!in || !counter || len != EFS_BOOT_FILE_LEN)
        return EFS_ERR_DECODE;
    if (memcmp(in, boot_magic, 8) || efs_load_be32(in + 8) != BOOT_VERSION || efs_load_be32(in + 12))
        return EFS_ERR_UNSUPPORTED;
    if (get64(in + 24) != check64(in, 24))
        return EFS_ERR_CHECKSUM;
    *counter = get64(in + 16);
    return EFS_OK;
}

const char *member_store_state_name(uint32_t state)
{
    return state == EFS_MEMBER_JOINING ? "joining" : state == EFS_MEMBER_FORMED ? "formed"
           : state == EFS_MEMBER_SEED ? "seed" : state == EFS_MEMBER_PROMISED ? "promised"
           : "invalid";
}

/* [magic:8][version:4][member:4][state:4][reclen:4][token:8]
 * [cluster:8][port:2][alen:1][addr:63][pad:2][mode:4][record:MAX][sum:32]. */
#define IDENT_REC_AT EFS_IDENTITY_REC_AT
int member_store_identity_encode(const struct member_store *ms, uint8_t out[EFS_IDENTITY_FILE_LEN])
{
    size_t rlen = 0, alen = strlen(ms->addr);
    if (ms->mode > EFS_MEMBER_MODE_METADATA)
        return EFS_ERR_INVAL;
    memset(out, 0, EFS_IDENTITY_FILE_LEN);
    efs_store_be32(out + IDENT_MODE_AT, ms->mode);
    memcpy(out, ident_magic, 8);
    efs_store_be32(out + 8, ms->mode == EFS_MEMBER_MODE_METADATA ? IDENT_METADATA_VERSION : IDENT_VERSION);
    efs_store_be32(out + 12, ms->member_id);
    efs_store_be32(out + 16, ms->state);
    put64(out + 24, ms->token);
    put64(out + 32, ms->cluster);
    out[40] = (uint8_t)(ms->port >> 8);
    out[41] = (uint8_t)ms->port;
    if (alen > EFS_MEMBER_ADDR_MAX)
        return EFS_ERR_INVAL;
    out[42] = (uint8_t)alen;
    memcpy(out + 43, ms->addr, alen);
    if ((ms->state == EFS_MEMBER_FORMED || ms->state == EFS_MEMBER_PROMISED) &&
        efs_membership_encode(&ms->members, out + IDENT_REC_AT, EFS_MEMBERSHIP_MAX_LEN,
                              &rlen) != EFS_OK)
        return EFS_ERR_INVAL;
    efs_store_be32(out + 20, (uint32_t)rlen);
    efs_hash(out, IDENT_SUM_AT, out + IDENT_SUM_AT);
    return EFS_OK;
}

int member_store_identity_decode(const uint8_t *buf, size_t got,
                                  struct member_store *ms, char *err, size_t errlen)
{
    uint8_t sum[EFS_HASH_SIZE];
    if (buf && got == EFS_IDENTITY_FILE_LEN)
        efs_hash(buf, IDENT_SUM_AT, sum);
    /* A full store has the release layout. Only metadata stores carry the mode word. */
    uint32_t expected = buf && got == EFS_IDENTITY_FILE_LEN &&
                        efs_load_be32(buf + IDENT_MODE_AT) == EFS_MEMBER_MODE_METADATA ?
                        IDENT_METADATA_VERSION : IDENT_VERSION;
    /* Its own line: the one an operator meets starting this build on an older build's store. */
    if (buf && ms && got == EFS_IDENTITY_FILE_LEN && !memcmp(buf, ident_magic, 8) &&
        !memcmp(sum, buf + IDENT_SUM_AT, EFS_HASH_SIZE) && efs_load_be32(buf + 8) != expected) {
        ms_err(err, errlen, "store %s: identity.bin is of another version (%u, this build reads %u): another build "
               "wrote this store; format a new cluster", ms->dir, efs_load_be32(buf + 8), expected);
        return EFS_ERR_UNSUPPORTED;
    }
    if (!buf || !ms || got != EFS_IDENTITY_FILE_LEN || memcmp(buf, ident_magic, 8) ||
        efs_load_be32(buf + 8) != expected || memcmp(sum, buf + IDENT_SUM_AT, EFS_HASH_SIZE) ||
        efs_load_be32(buf + 16) > EFS_MEMBER_PROMISED || efs_load_be32(buf + 20) > EFS_MEMBERSHIP_MAX_LEN ||
        efs_load_be32(buf + IDENT_MODE_AT) > EFS_MEMBER_MODE_METADATA || buf[42] > EFS_MEMBER_ADDR_MAX) {
        ms_err(err, errlen, "store %s: identity.bin is unreadable, short, corrupt or of "
               "another version", "record");
        return EFS_ERR_UNSUPPORTED;
    }
    struct member_store decoded = *ms;
    struct member_store *out = ms;
    ms = &decoded;
    ms->member_id = efs_load_be32(buf + 12);
    ms->state = efs_load_be32(buf + 16);
    ms->mode = efs_load_be32(buf + IDENT_MODE_AT);
    ms->token = get64(buf + 24);
    ms->cluster = get64(buf + 32);
    ms->port = (uint16_t)(buf[40] << 8 | buf[41]);
    memcpy(ms->addr, buf + 43, buf[42]);
    ms->addr[buf[42]] = '\0';
    for (unsigned i = 0; i < buf[42]; i++)
        if (buf[43+i] <= 0x20 || buf[43+i] >= 0x7f) {
            ms_err(err, errlen, "identity.bin: invalid endpoint");
            return EFS_ERR_UNSUPPORTED;
        }
    uint32_t rlen = efs_load_be32(buf + 20);
    const struct efs_member *self = NULL;
    int has_rec = ms->state == EFS_MEMBER_FORMED || ms->state == EFS_MEMBER_PROMISED;
    if (rlen && efs_membership_decode(buf + IDENT_REC_AT, rlen, &ms->members) == EFS_OK)
        self = efs_membership_find(&ms->members, ms->member_id);
    int ok = ms->token && has_rec == (rlen != 0);
    if (ms->state == EFS_MEMBER_JOINING)
        ok = ok && !ms->member_id && !ms->cluster && !ms->port && !ms->addr[0];
    else if (ms->state == EFS_MEMBER_SEED)
        ok = ok && ms->member_id == 1 && ms->cluster && ms->port && ms->addr[0];
    else
        ok = ok && self && self->token == ms->token && self->port == ms->port &&
             !strcmp(self->addr, ms->addr) && ms->members.cluster == ms->cluster &&
             (ms->state == EFS_MEMBER_FORMED || ms->members.count == ms->members.formed);
    if (!ok) {
        ms_err(err, errlen, "store %s: identity.bin state %s disagrees with its node id, "
               "endpoint or membership record", "record", member_store_state_name(ms->state));
        return EFS_ERR_UNSUPPORTED;
    }
    *out = decoded;
    return EFS_OK;
}

/* Read a whole small file; EFS_ERR_NOT_FOUND when absent. */
static int read_small(const char *path, uint8_t *buf, size_t cap, size_t *got)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return errno == ENOENT ? EFS_ERR_NOT_FOUND : EFS_ERR_IO;
    size_t n = 0;
    for (;;) {
        ssize_t r = read(fd, buf + n, cap - n);
        if (r < 0 && errno == EINTR)
            continue;
        if (r < 0) {
            close(fd);
            return EFS_ERR_IO;
        }
        if (r == 0)
            break;
        n += (size_t)r;
        if (n == cap) {
            uint8_t extra;
            r = read(fd, &extra, 1);
            if (r != 0) {
                close(fd);
                *got = cap + 1; /* too long */
                return EFS_OK;
            }
            break;
        }
    }
    close(fd);
    *got = n;
    return EFS_OK;
}

static int write_replace(const char *dir, const char *name, const uint8_t *buf, size_t len)
{
    char tmp[4200], path[4200];
    snprintf(tmp, sizeof(tmp), "%s/.%s.tmp", dir, name);
    snprintf(path, sizeof(path), "%s/%s", dir, name);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0644);
    if (fd < 0)
        return EFS_ERR_IO;
    size_t off = 0;
    while (off < len) {
        ssize_t w = write(fd, buf + off, len - off);
        if (w < 0 && errno == EINTR)
            continue;
        if (w <= 0) {
            close(fd);
            unlink(tmp);
            return EFS_ERR_IO;
        }
        off += (size_t)w;
    }
    if (fsync(fd) != 0) {
        close(fd);
        unlink(tmp);
        return EFS_ERR_IO;
    }
    close(fd);
    if (rename(tmp, path) != 0) {
        unlink(tmp);
        return EFS_ERR_IO;
    }
    int dfd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dfd < 0)
        return EFS_ERR_IO;
    int rc = fsync(dfd) == 0 ? EFS_OK : EFS_ERR_IO;
    close(dfd);
    return rc;
}

/* 64 random bits from the kernel, never 0. */
static int mint_token(uint64_t *tok)
{
    uint8_t b[8];
    int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return EFS_ERR_IO;
    do {
        size_t n = 0;
        while (n < sizeof(b)) {
            ssize_t r = read(fd, b + n, sizeof(b) - n);
            if (r < 0 && errno == EINTR)
                continue;
            if (r <= 0) {
                close(fd);
                return EFS_ERR_IO;
            }
            n += (size_t)r;
        }
        *tok = get64(b);
    } while (!*tok);
    assert(*tok); /* K398: a cluster identity is never 0, which means "cannot say" */
    close(fd);
    return EFS_OK;
}

static int path_exists(const char *dir, const char *name)
{
    char p[4200];
    struct stat st;
    snprintf(p, sizeof(p), "%s/%s", dir, name);
    if (!lstat(p, &st))
        return 1;
    return errno == ENOENT || errno == ENOTDIR ? 0 : -errno; /* K498: a failed probe is never "absent" */
}

int member_store_lost_identity(const char *dir, char *err, size_t errlen)
{
    int boot = path_exists(dir, "boot.bin"), kv = path_exists(dir, "kv"), log = path_exists(dir, "log");
    int bad = boot < 0 ? boot : kv < 0 ? kv : log < 0 ? log : 0;
    if (bad) {
        ms_err(err, errlen, "%s: %s", dir, strerror(-bad));
        return EFS_ERR_IO;
    }
    if (boot) {
        char p[4200];
        uint8_t b[EFS_BOOT_FILE_LEN + 1];
        uint64_t counter = 1;
        size_t bgot = 0;
        snprintf(p, sizeof(p), "%s/boot.bin", dir);
        if (read_small(p, b, EFS_BOOT_FILE_LEN, &bgot) != EFS_OK ||
            member_store_boot_decode(b, bgot, &counter) != EFS_OK || counter) {
            ms_err(err, errlen, "store %s has a boot counter but no member identity (it "
                   "started before and lost identity.bin, or its boot counter is "
                   "unreadable); format it fresh", dir);
            return EFS_ERR_UNSUPPORTED;
        }
    }
    if (kv || log) {
        ms_err(err, errlen, "store %s holds Raft/KV data without a member identity "
               "(another build's format); format it fresh", dir);
        return EFS_ERR_UNSUPPORTED;
    }
    return EFS_OK;
}

#if EFS_FAULTS
void (*member_store_fault_exit)(const char *point);
#endif

void member_store_close(struct member_store *ms)
{
    if (ms && ms->lockfd >= 0) {
        close(ms->lockfd); /* releases the flock */
        ms->lockfd = -1;
    }
}

int member_store_metadata_root_check(const char *root)
{
    int fd = open(root, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return errno == ENOENT ? EFS_ERR_NOT_FOUND : EFS_ERR_UNSUPPORTED;
    DIR *entries = fdopendir(fd);
    if (!entries) {
        close(fd);
        return EFS_ERR_IO;
    }
    int rc = EFS_OK;
    struct dirent *entry;
    errno = 0;
    while ((entry = readdir(entries)) != NULL) {
        const char *name = entry->d_name;
        if (!strcmp(name, ".") || !strcmp(name, ".."))
            continue;
        struct stat st;
        /* server.sh records the owned PID and stdout in log/. Both
         * control directories must be real directories, never symlinks. */
        if ((strcmp(name, "mdraft") && strcmp(name, "log")) ||
            fstatat(fd, name, &st, AT_SYMLINK_NOFOLLOW) != 0 || !S_ISDIR(st.st_mode)) {
            rc = EFS_ERR_UNSUPPORTED;
            break;
        }
        errno = 0;
    }
    if (rc == EFS_OK && errno)
        rc = EFS_ERR_IO;
    closedir(entries);
    return rc;
}

static int metadata_dir_check(const char *dir, int fresh)
{
    DIR *entries = opendir(dir);
    if (!entries)
        return EFS_ERR_IO;
    int rc = EFS_OK;
    struct dirent *entry;
    errno = 0;
    while ((entry = readdir(entries)) != NULL) {
        const char *name = entry->d_name;
        if (!strcmp(name, ".") || !strcmp(name, ".."))
            continue;
        struct stat st;
        if (fstatat(dirfd(entries), name, &st, AT_SYMLINK_NOFOLLOW) != 0 ||
            S_ISLNK(st.st_mode) || !strcmp(name, "data") || !strcmp(name, "meta") ||
            (fresh && strcmp(name, "owner.lock") && strcmp(name, "boot.bin"))) {
            rc = EFS_ERR_UNSUPPORTED;
            break;
        }
        errno = 0;
    }
    if (rc == EFS_OK && errno)
        rc = EFS_ERR_IO;
    closedir(entries);
    return rc;
}

static int ms_persist(struct member_store *ms, const struct member_store *next, char *err,
                      size_t errlen);

/* What an existing identity.bin says about a start in `mode`; rc is read_small's. */
static int identity_judge(struct member_store *ms, const char *dir, uint32_t mode, int may_change, int rc,
                          const uint8_t *buf, size_t got, char *err, size_t errlen)
{
    if (rc == EFS_OK)
        rc = member_store_identity_decode(buf, got, ms, err, errlen);
    else
        ms_err(err, errlen, "%s/identity.bin: %s", dir, strerror(errno));
    /* A store still joining holds no membership record, so a retried join may ask in the other mode; the
     * cluster's own check at HELLO stays the authority. */
    if (rc == EFS_OK && ms->mode != mode && !(may_change && ms->state == EFS_MEMBER_JOINING)) {
        /* The path is last, so a long one cuts nothing off. */
        if (ms->state == EFS_MEMBER_JOINING)
            ms_err(err, errlen, "member mode mismatch: this store was prepared as %s and this start asks for %s. It "
                   "holds no membership record: start it with --join to change the mode (store %s)",
                   member_mode_name(ms->mode), member_mode_name(mode), dir);
        else
            ms_err(err, errlen, "member mode mismatch: this member is %s and this start asks for %s. Start it with "
                   "the mode it has, %s (store %s)", member_mode_name(ms->mode), member_mode_name(mode),
                   ms->mode == EFS_MEMBER_MODE_METADATA ? "with --metadata-only" : "without --metadata-only", dir);
        rc = EFS_ERR_UNSUPPORTED;
    }
    return rc;
}

int member_store_identity_check(const char *dir, uint32_t mode, int joining, int *change, char *err,
                                size_t errlen)
{
    struct member_store ms = {0};
    if (!dir || !change || mode > EFS_MEMBER_MODE_METADATA || strlen(dir) >= sizeof(ms.dir) - 32) {
        ms_err(err, errlen, "invalid member mode or store path");
        return EFS_ERR_INVAL;
    }
    *change = 0;
    struct stat st;
    if (lstat(dir, &st) != 0) {
        if (errno == ENOENT)
            return EFS_OK;
        ms_err(err, errlen, "store %s: %s", dir, strerror(errno));
        return EFS_ERR_IO;
    }
    if (!S_ISDIR(st.st_mode)) {
        ms_err(err, errlen, "store %s: invalid control directory", dir);
        return EFS_ERR_INVAL;
    }
    char p[4200];
    uint8_t buf[EFS_IDENTITY_FILE_LEN + 1];
    size_t got = 0;
    snprintf(ms.dir, sizeof(ms.dir), "%s", dir);
    snprintf(p, sizeof(p), "%s/identity.bin", dir);
    int rc = read_small(p, buf, EFS_IDENTITY_FILE_LEN, &got);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    rc = identity_judge(&ms, dir, mode, joining, rc, buf, got, err, errlen);
    *change = rc == EFS_OK && ms.mode != mode;
    return rc;
}

static int lock_store(struct member_store *ms, const char *dir, int create, char *err, size_t errlen)
{
    char p[4200];
    if (!dir || strlen(dir) >= sizeof(ms->dir) - 32) {
        ms_err(err, errlen, "store path too long");
        return EFS_ERR_INVAL;
    }
    snprintf(ms->dir, sizeof(ms->dir), "%s", dir);
    if (create && mkdir(dir, 0755) != 0 && errno != EEXIST) {
        ms_err(err, errlen, "mkdir %s: %s", dir, strerror(errno));
        return EFS_ERR_IO;
    }
    struct stat st;
    if (lstat(dir, &st) != 0 || !S_ISDIR(st.st_mode)) {
        ms_err(err, errlen, "store %s: invalid mode or control directory", dir);
        return EFS_ERR_INVAL;
    }
    snprintf(p, sizeof(p), "%s/owner.lock", dir);
    ms->lockfd = open(p, O_RDWR | (create ? O_CREAT : 0) | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (ms->lockfd < 0) {
        ms_err(err, errlen, "%s: %s", p, strerror(errno));
        return EFS_ERR_IO;
    }
    if (flock(ms->lockfd, LOCK_EX | LOCK_NB) != 0) {
        int e = errno;
        member_store_close(ms);
        if (e == EWOULDBLOCK) {
            ms_err(err, errlen, "store %s is owned by another running process", dir);
            return EFS_ERR_BUSY;
        }
        ms_err(err, errlen, "lock %s: %s", p, strerror(e));
        return EFS_ERR_IO;
    }
    return EFS_OK;
}

/* A completed stop is distinguishable from a crash during formation.
 * Before that stop, identity can legitimately lead local application of
 * membership. Do not prevent a joining replica from catching up. */
static int stopped_anchors(const struct member_store *ms, char *err, size_t errlen)
{
    if (ms->mode != EFS_MEMBER_MODE_METADATA || ms->state != EFS_MEMBER_FORMED)
        return EFS_OK;
    char path[sizeof(ms->dir) + 32];
    uint8_t record[1024];
    size_t n = 0;
    snprintf(path, sizeof(path), "%s/log/efsd.exit", ms->dir);
    int rc = read_small(path, record, sizeof(record) - 1, &n);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    if (rc != EFS_OK || n >= sizeof(record)) {
        ms_err(err, errlen, "member %u: cannot inspect previous stop", ms->member_id);
        return EFS_ERR_IO;
    }
    record[n] = 0;
    if (!strstr((char *)record, "\noutcome=orderly\n") ||
        !strstr((char *)record, "\nmetadata_persist=done\n"))
        return EFS_OK;

    snprintf(path, sizeof(path), "%s/kv", ms->dir);
    struct efs_kv *kv = efs_kv_lsm_inspect(path);
    if (!kv) {
        ms_err(err, errlen, "member %u: cannot inspect membership in %s", ms->member_id, path);
        return EFS_ERR_IO;
    }
    const uint32_t anchors[] = {efs_kv_inode_shard(EFS_ROOT_INO), efs_kv_anchor_shard(2)};
    unsigned missing = 0;
    int root_matches = 0;
    for (unsigned i = 0; i < 2; ++i) {
        uint32_t voters = efs_md_group_voters(efs_raft_shard_group(anchors[i]), ms->members.count);
        if (!ms->member_id || ms->member_id > EFS_MAX_NODES ||
            !(voters & (1u << (ms->member_id - 1))))
            continue;
        uint8_t key[EFS_KV_KEY_MAX], value[EFS_MEMBERSHIP_MAX_LEN];
        uint32_t kl, vl = sizeof(value);
        rc = efs_kv_key_membership(anchors[i], key, &kl);
        if (!rc) rc = efs_kv_get(kv, key, kl, value, &vl);
        if (rc == EFS_ERR_NOT_FOUND) {
            missing |= 1u << i;
            rc = EFS_OK;
            continue;
        }
        struct efs_membership m;
        if (rc || efs_membership_decode(value, vl, &m) ||
            (!efs_membership_extends(&ms->members, &m) &&
             !efs_membership_extends(&m, &ms->members))) {
            ms_err(err, errlen, "member %u: invalid or divergent membership in group %u",
                   ms->member_id, 2 * i);
            rc = EFS_ERR_FENCED;
            break;
        }
        if (i == 0)
            root_matches = efs_membership_equal(&ms->members, &m);
    }
    efs_kv_lsm_close(kv);
    /* A normal stop can come before group 2 stores its first record.
     * Only the group 0 leader may propose it again. Never copy it here. */
    if (rc == EFS_OK && missing == 2 && root_matches)
        return EFS_OK;
    if (rc == EFS_OK && missing) {
        ms_err(err, errlen, "member %u: missing membership anchor%s%s%s", ms->member_id,
               missing == 3 ? "s" : "", missing & 1 ? " in group 0" : "",
               missing & 2 ? " in group 2" : "");
        return EFS_ERR_FENCED;
    }
    return rc;
}

int member_store_open_mode(struct member_store *ms, const char *dir, uint32_t mode,
                           int seed, int retry_join, const char *addr, uint16_t port,
                           char *err, size_t errlen)
{
    char p[4200];
    uint8_t buf[EFS_IDENTITY_FILE_LEN + 1];
    size_t got = 0;
    int rc;

    memset(ms, 0, sizeof(*ms));
    ms->lockfd = -1;
    if (mode > EFS_MEMBER_MODE_METADATA || (seed && retry_join)) {
        ms_err(err, errlen, "invalid member mode or conflicting join and seed request");
        return EFS_ERR_INVAL;
    }
    rc = lock_store(ms, dir, 1, err, errlen);
    if (rc != EFS_OK)
        return rc;
    /* Which stores start, which are refused (K33; identity.bin absent):
     *   nothing          initialize (below).
     *   boot.bin at 0    initialization was interrupted between boot.bin
     *                    and identity.bin: initialize again (a new token).
     *                    Counter 0 means member_store_boot never ran, so
     *                    open never returned and the token minted then
     *                    never left the process: no seed, joiner or record
     *                    can know this store.
     *   boot.bin above 0, unreadable, or Raft/KV data
     *                    refused: the store started before and lost its
     *                    identity (or is another build's).
     * identity.bin present: every state is opened as recorded; what the
     * cluster thinks of it is settled by the HELLO, not here:
     *   joining   retries the join with its token (the seed's record
     *             names it if the addition committed, else it is added
     *             now at count + 1);
     *   seed, promised, formed  start as that node id at that endpoint;
     *             a cluster whose record holds this id or endpoint under
     *             another token refuses it (wiped or swapped store). */
    snprintf(p, sizeof(p), "%s/identity.bin", dir);
    rc = read_small(p, buf, EFS_IDENTITY_FILE_LEN, &got);
    if (mode == EFS_MEMBER_MODE_METADATA && (rc == EFS_OK || rc == EFS_ERR_NOT_FOUND) &&
        metadata_dir_check(dir, rc == EFS_ERR_NOT_FOUND) != EFS_OK) {
        ms_err(err, errlen, "store %s: invalid metadata-only control layout", dir);
        member_store_close(ms);
        return EFS_ERR_UNSUPPORTED;
    }
    if (rc == EFS_ERR_NOT_FOUND) {
        rc = member_store_lost_identity(dir, err, errlen);
        if (rc != EFS_OK) {
            member_store_close(ms);
            return rc;
        }
        if (seed && (!addr || !*addr || strlen(addr) > EFS_MEMBER_ADDR_MAX || !port)) {
            ms_err(err, errlen, "store %s: a new cluster needs this node's ADDR:PORT", dir);
            member_store_close(ms);
            return EFS_ERR_INVAL;
        }
        uint8_t b[EFS_BOOT_FILE_LEN], id[EFS_IDENTITY_FILE_LEN];
        member_store_boot_encode(0, b);
        ms->mode = mode;
        ms->state = seed ? EFS_MEMBER_SEED : EFS_MEMBER_JOINING;
        if (mint_token(&ms->token) != EFS_OK || (seed && mint_token(&ms->cluster) != EFS_OK)) {
            ms_err(err, errlen, "store %s: cannot read /dev/urandom for its token", dir);
            member_store_close(ms);
            return EFS_ERR_IO;
        }
        if (seed) {
            ms->member_id = 1;
            snprintf(ms->addr, sizeof(ms->addr), "%s", addr);
            ms->port = port;
        }
        rc = member_store_identity_encode(ms, id) == EFS_OK &&
             write_replace(dir, "boot.bin", b, sizeof(b)) == EFS_OK;
#if EFS_FAULTS
        /* K33 test hook: boot.bin at 0 written, identity.bin not yet. */
        if (rc && member_store_fault_exit)
            member_store_fault_exit("before-identity");
#endif
        if (!rc || write_replace(dir, "identity.bin", id, sizeof(id)) != EFS_OK) {
            ms_err(err, errlen, "store %s: cannot persist its initialization: %s", dir,
                   strerror(errno));
            member_store_close(ms);
            return EFS_ERR_IO;
        }
        ms->created = 1;
        efs_declare_member(ms->cluster);
        return EFS_OK;
    }
    rc = identity_judge(ms, dir, mode, retry_join, rc, buf, got, err, errlen);
    if (rc == EFS_OK)
        rc = stopped_anchors(ms, err, errlen);
    if (rc == EFS_OK && ms->mode != mode) {
        struct member_store next = *ms; /* the token stays */
        next.mode = mode;
        rc = ms_persist(ms, &next, err, errlen);
        if (rc != EFS_OK)
            member_store_close(ms);
        return rc;
    }
    if (rc != EFS_OK)
        member_store_close(ms);
    else
        efs_declare_member(ms->cluster);
    return rc;
}

/* 1 empty, 0 not (`first`: one entry's name), -1 unreadable. */
static int dir_empty(int rootfd, const char *name, char *first, size_t firstlen)
{
    int fd = openat(rootfd, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    DIR *d = fd < 0 ? NULL : fdopendir(fd);
    if (!d) {
        if (fd >= 0)
            close(fd);
        return -1;
    }
    struct dirent *e;
    int empty = 1;
    errno = 0;
    while (empty == 1 && (e = readdir(d)) != NULL) {
        empty = !strcmp(e->d_name, ".") || !strcmp(e->d_name, "..");
        if (!empty)
            snprintf(first, firstlen, "%s", e->d_name);
    }
    if (empty == 1 && errno)
        empty = -1;
    closedir(d);
    return empty;
}

/* Refuse corrupt, foreign or multi-root records. These are the single-root
 * layouts from storage_roots.c (format 1) and store.c (EFSDUR04, 208 bytes: put_sync_record_put()). */
static int single_root_record(int rootfd, const char *name, int marker)
{
    uint8_t b[209], hash[32];
    int fd = openat(rootfd, name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0)
        return 0;
    ssize_t got = read(fd, b, sizeof(b));
    close(fd);
    if (!marker)
        return got == 208 && !memcmp(b, "EFSDUR04", 8) && get64(b + 48) == 1 && !get64(b + 184) &&
               get64(b + 200) == efs_crc32(b, 200);
    if (got != 128 || memcmp(b, "EFSENG01", 8) || b[8] != 1 || memcmp(b + 16, b + 32, 16) ||
        efs_load_be32(b + 48) != 0 || efs_load_be32(b + 52) != 1)
        return 0;
    efs_hash(b, 96, hash);
    return !memcmp(b + 96, hash, sizeof(hash));
}

/* Validate the entire full root before removing any of its known remnants.
 * Never recurse. Report partial progress if a filesystem operation fails. */
static int clear_joining_root(const char *root, char *removed, size_t removedlen, char *err, size_t errlen)
{
    enum { ROOT_MARKER = 4, ROOT_LOCK };
    static const struct { const char *name; int dir; } left[] = {
        { "data", 1 }, { "log", 1 }, { "meta", 1 }, { ".efs-durable-epoch", 0 },
        [ROOT_MARKER] = { ".efs-engine", 0 }, [ROOT_LOCK] = { ".efs-engine-lock", 0 }
    };
    struct stat seen[sizeof(left) / sizeof(left[0])] = {0};
    int rc = EFS_OK, rootfd = -1, lockfd = -1;
    DIR *entries = NULL;
    rootfd = open(root, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (rootfd < 0) {
        ms_err(err, errlen, "storage %s: %s", root, strerror(errno));
        rc = EFS_ERR_IO;
        goto out;
    }
    /* A full start takes the root lock before it opens the identity. Do not
     * clear the root from under it, even while we hold owner.lock. */
    lockfd = openat(rootfd, ".efs-engine-lock", O_RDWR | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if ((lockfd < 0 && errno != ENOENT) || (lockfd >= 0 && flock(lockfd, LOCK_EX | LOCK_NB) != 0)) {
        ms_err(err, errlen, "storage %s: cannot lock the full root: %s", root, strerror(errno));
        rc = EFS_ERR_BUSY;
        goto out;
    }
    int scan = dup(rootfd);
    entries = scan < 0 ? NULL : fdopendir(scan);
    if (!entries) {
        ms_err(err, errlen, "storage %s: %s", root, strerror(errno));
        if (scan >= 0)
            close(scan);
        rc = EFS_ERR_IO;
        goto out;
    }
    struct dirent *e;
    errno = 0;
    while (rc == EFS_OK && (e = readdir(entries)) != NULL) {
        const char *n = e->d_name;
        if (!strcmp(n, ".") || !strcmp(n, "..") || !strcmp(n, "mdraft"))
            continue;
        struct stat st;
        char inside[256] = "";
        int ok = 0;
        for (size_t i = 0; i < sizeof(left) / sizeof(left[0]); i++) {
            if (strcmp(n, left[i].name) || fstatat(rootfd, n, &st, AT_SYMLINK_NOFOLLOW) != 0)
                continue;
            ok = left[i].dir ? S_ISDIR(st.st_mode) && dir_empty(rootfd, n, inside, sizeof(inside)) == 1
                             : S_ISREG(st.st_mode) && st.st_nlink == 1;
            if (ok)
                seen[i] = st;
        }
        if (ok && !strcmp(n, ".efs-engine-lock")) {
            struct stat locked;
            ok = st.st_size == 0 && lockfd >= 0 && fstat(lockfd, &locked) == 0 &&
                 locked.st_dev == st.st_dev && locked.st_ino == st.st_ino;
        }
        if (ok && !strcmp(n, ".efs-durable-epoch"))
            ok = single_root_record(rootfd, n, 0);
        if (ok && !strcmp(n, ".efs-engine") && !single_root_record(rootfd, n, 1)) {
            ms_err(err, errlen, "storage %s/%s: not the marker of a single storage root; nothing was removed", root, n);
            rc = EFS_ERR_UNSUPPORTED;
        } else if (!ok && !strncmp(n, ".efs-engine.tmp.", 16)) {
            ms_err(err, errlen, "storage %s/%s is a leftover of an interrupted start; it is safe to remove by hand "
                   "while this store has not joined, then retry; nothing was removed", root, n);
            rc = EFS_ERR_UNSUPPORTED;
        } else if (!ok && !strcmp(n, "data") && !strncmp(inside, ".efs-direct-io-probe.", 21)) {
            /* A full start removes it only while the root has no marker yet. */
            ms_err(err, errlen, "storage %s/data/%s is a leftover of an interrupted start: start once as a full member "
                   "and stop it, then retry; if it is still there it is safe to remove by hand; nothing was removed",
                   root, inside);
            rc = EFS_ERR_UNSUPPORTED;
        } else if (!ok) {
            ms_err(err, errlen, "storage %s/%s is not something a full start that never joined leaves; nothing was "
                   "removed", root, n);
            rc = EFS_ERR_UNSUPPORTED;
        }
        errno = 0;
    }
    if (rc == EFS_OK && errno) {
        ms_err(err, errlen, "storage %s: %s", root, strerror(errno));
        rc = EFS_ERR_IO;
    }
    /* Remove the proof of a single root last, while holding its lock.
     * A retry may see just the lock, or nothing but mdraft. Never infer
     * a single root from the absence of the marker. */
    for (size_t i = 0; rc == EFS_OK && i < ROOT_LOCK; i++) {
        if (!seen[i].st_mode)
            continue;
        if (!seen[ROOT_MARKER].st_mode || !seen[ROOT_LOCK].st_mode) {
            const char *missing = left[seen[ROOT_MARKER].st_mode ? ROOT_LOCK : ROOT_MARKER].name;
            ms_err(err, errlen, "storage %s/%s missing on the full root; nothing was removed", root, missing);
            rc = EFS_ERR_UNSUPPORTED;
        }
    }
    for (size_t i = 0; rc == EFS_OK && i < sizeof(left) / sizeof(left[0]); i++) {
        if (!seen[i].st_mode)
            continue;
        struct stat st;
        if (fstatat(rootfd, left[i].name, &st, AT_SYMLINK_NOFOLLOW) != 0 ||
            st.st_dev != seen[i].st_dev || st.st_ino != seen[i].st_ino) {
            ms_err(err, errlen, "storage %s/%s changed during the retry", root, left[i].name);
            rc = EFS_ERR_IO;
            break;
        }
        if (unlinkat(rootfd, left[i].name, left[i].dir ? AT_REMOVEDIR : 0) == 0) {
            size_t at = strlen(removed);
            snprintf(removed + at, removedlen - at, " %s%s", left[i].name, left[i].dir ? "/" : "");
        } else {
            ms_err(err, errlen, "storage %s/%s: %s", root, left[i].name, strerror(errno));
            rc = EFS_ERR_IO;
        }
    }
    if (rc == EFS_OK && fsync(rootfd) != 0) {
        ms_err(err, errlen, "storage %s: %s", root, strerror(errno));
        rc = EFS_ERR_IO;
    }
out:
    if (entries)
        closedir(entries);
    if (lockfd >= 0)
        close(lockfd);
    if (rootfd >= 0)
        close(rootfd);
    return rc;
}

int member_store_prepare_mode_change(struct member_store *ms, const char *dir, uint32_t mode,
                                     const char *root, char *removed, size_t removedlen,
                                     char *err, size_t errlen)
{
    char p[4200];
    uint8_t buf[EFS_IDENTITY_FILE_LEN + 1];
    size_t got = 0;
    uint64_t boot;
    memset(ms, 0, sizeof(*ms));
    ms->lockfd = -1;
    if (!removed || !removedlen || !dir || mode > EFS_MEMBER_MODE_METADATA ||
        (mode == EFS_MEMBER_MODE_METADATA) != (root != NULL) ||
        (root && ((size_t)snprintf(p, sizeof(p), "%s/mdraft", root) >= sizeof(p) || strcmp(p, dir)))) {
        ms_err(err, errlen, "invalid member mode or control root for join retry");
        return EFS_ERR_INVAL;
    }
    removed[0] = '\0';
    int rc = lock_store(ms, dir, 0, err, errlen);
    if (rc != EFS_OK)
        return rc;
    snprintf(p, sizeof(p), "%s/identity.bin", dir);
    rc = read_small(p, buf, EFS_IDENTITY_FILE_LEN, &got);
    rc = identity_judge(ms, dir, mode, 1, rc, buf, got, err, errlen);
    if (rc != EFS_OK)
        goto out;
    if (ms->state != EFS_MEMBER_JOINING || ms->mode == mode) {
        ms_err(err, errlen, "store %s changed during the join retry", dir);
        rc = EFS_ERR_UNSUPPORTED;
        goto out;
    }
    snprintf(p, sizeof(p), "%s/boot.bin", dir);
    if (metadata_dir_check(dir, 0) != EFS_OK ||
        read_small(p, buf, EFS_BOOT_FILE_LEN, &got) != EFS_OK ||
        member_store_boot_decode(buf, got, &boot) != EFS_OK) {
        ms_err(err, errlen, "store %s: invalid control layout or boot counter", dir);
        rc = EFS_ERR_UNSUPPORTED;
        goto out;
    }
    if (root)
        rc = clear_joining_root(root, removed, removedlen, err, errlen);
out:
    if (rc != EFS_OK)
        member_store_close(ms);
    return rc;
}

int member_store_finish_mode_change(struct member_store *ms, uint32_t mode, char *err, size_t errlen)
{
    if (ms->lockfd < 0 || ms->state != EFS_MEMBER_JOINING || ms->mode == mode || mode > EFS_MEMBER_MODE_METADATA) {
        ms_err(err, errlen, "invalid mode change for a joining store");
        return EFS_ERR_INVAL;
    }
    struct member_store next = *ms;
    next.mode = mode;
    return ms_persist(ms, &next, err, errlen);
}

int member_store_open(struct member_store *ms, const char *dir, int seed, const char *addr,
                      uint16_t port, char *err, size_t errlen)
{
    return member_store_open_mode(ms, dir, EFS_MEMBER_MODE_FULL, seed, 0, addr, port, err, errlen);
}

int member_store_recorded_state(const char *dir)
{
    char p[4200], err[256];
    uint8_t buf[EFS_IDENTITY_FILE_LEN + 1];
    size_t got = 0;
    struct member_store ms = {0};
    if ((size_t)snprintf(p, sizeof(p), "%s/identity.bin", dir) >= sizeof(p) ||
        read_small(p, buf, EFS_IDENTITY_FILE_LEN, &got) != EFS_OK ||
        member_store_identity_decode(buf, got, &ms, err, sizeof(err)) != EFS_OK)
        return -1;
    return (int)ms.state;
}

int member_store_boot(struct member_store *ms, uint64_t fresh, uint64_t *incarnation,
                      char *err, size_t errlen)
{
    char p[4200];
    uint8_t buf[EFS_BOOT_FILE_LEN + 1];
    size_t got = 0;
    uint64_t saved = 0, next;

    snprintf(p, sizeof(p), "%s/boot.bin", ms->dir);
    int rc = read_small(p, buf, EFS_BOOT_FILE_LEN, &got);
    if (rc == EFS_ERR_NOT_FOUND) {
        ms_err(err, errlen, "store %s: boot counter is missing", ms->dir);
        return EFS_ERR_NOT_FOUND;
    }
    if (rc != EFS_OK) {
        ms_err(err, errlen, "store %s: boot counter unreadable: %s", ms->dir, strerror(errno));
        return rc;
    }
    rc = member_store_boot_decode(buf, got, &saved);
    if (rc != EFS_OK) {
        ms_err(err, errlen, "store %s: boot counter is %s", ms->dir,
               rc == EFS_ERR_DECODE ? "short or long" :
               rc == EFS_ERR_UNSUPPORTED ? "of another encoding or version" : "corrupt");
        return rc;
    }
    if (saved == UINT64_MAX) {
        ms_err(err, errlen, "store %s: boot counter exhausted", ms->dir);
        return EFS_ERR_OVERFLOW;
    }
    next = fresh > saved ? fresh : saved + 1;
    member_store_boot_encode(next, buf);
    if (write_replace(ms->dir, "boot.bin", buf, EFS_BOOT_FILE_LEN) != EFS_OK) {
        ms_err(err, errlen, "store %s: cannot persist the boot counter: %s", ms->dir,
               strerror(errno));
        return EFS_ERR_IO;
    }
    *incarnation = next;
    return EFS_OK;
}

/* Write `next` as this store's identity, then adopt it (under h->mu once the
 * host runs: the K93 lock rule in member_store.h). */
static int ms_persist(struct member_store *ms, const struct member_store *next, char *err,
                      size_t errlen)
{
    uint8_t id[EFS_IDENTITY_FILE_LEN];
    if (member_store_identity_encode(next, id) != EFS_OK ||
        write_replace(ms->dir, "identity.bin", id, sizeof(id)) != EFS_OK) {
        ms_err(err, errlen, "store %s: cannot persist identity: %s", ms->dir, strerror(errno));
        return EFS_ERR_IO;
    }
    int lockfd = ms->lockfd, created = ms->created;
    *ms = *next;
    ms->lockfd = lockfd;
    ms->created = created;
    efs_declare_member(ms->cluster);
    return EFS_OK;
}

/* The record's entry for this store (by token, then checked against the
 * node id and endpoint it already has), or NULL with err set. */
static const struct efs_member *ms_self(const struct member_store *ms,
                                        const struct efs_membership *m, char *err,
                                        size_t errlen)
{
    const struct efs_member *self = NULL;
    for (uint32_t i = 0; i < m->count; i++)
        if (m->m[i].token == ms->token)
            self = &m->m[i];
    if (ms->state != EFS_MEMBER_JOINING) {
        const struct efs_member *at = efs_membership_find(m, ms->member_id);
        if (!self && at) {
            ms_err(err, errlen, "store %s: the committed member %u holds store token %016llx, "
                   "this store is %016llx (the store was replaced; a member's store cannot be "
                   "swapped)", ms->dir, ms->member_id, (unsigned long long)at->token,
                   (unsigned long long)ms->token);
            return NULL;
        }
        if (self && (self->id != ms->member_id || self->port != ms->port ||
                     strcmp(self->addr, ms->addr))) {
            ms_err(err, errlen, "store %s: the record holds this store as node %u at %s:%u; "
                   "it is node %u at %s:%u", ms->dir, self->id, self->addr, self->port,
                   ms->member_id, ms->addr, ms->port);
            return NULL;
        }
    }
    if (!self)
        ms_err(err, errlen, "store %s: node %u (store %016llx) is not in the membership of %u "
               "members", ms->dir, ms->member_id, (unsigned long long)ms->token, m->count);
    return self;
}

int member_store_promise(struct member_store *ms, const struct efs_membership *proposal,
                         char *err, size_t errlen)
{
    const struct efs_member *self;
    if (!efs_membership_valid(proposal) || proposal->count != proposal->formed) {
        ms_err(err, errlen, "store %s: invalid formation proposal", ms->dir);
        return EFS_ERR_INVAL;
    }
    if (ms->state == EFS_MEMBER_PROMISED || ms->state == EFS_MEMBER_FORMED) {
        if (ms->state == EFS_MEMBER_PROMISED ? efs_membership_equal(&ms->members, proposal)
                                            : efs_membership_extends(&ms->members, proposal))
            return EFS_OK;
        ms_err(err, errlen, "store %s: it promised (or formed) %u members of cluster %016llx; "
               "a proposal of %u members of cluster %016llx is refused", ms->dir,
               ms->members.formed, (unsigned long long)ms->cluster, proposal->count,
               (unsigned long long)proposal->cluster);
        return EFS_ERR_FENCED;
    }
    if (ms->state == EFS_MEMBER_SEED && proposal->cluster != ms->cluster) {
        ms_err(err, errlen, "store %s: the seed of cluster %016llx cannot promise cluster "
               "%016llx", ms->dir, (unsigned long long)ms->cluster,
               (unsigned long long)proposal->cluster);
        return EFS_ERR_FENCED;
    }
    self = ms_self(ms, proposal, err, errlen);
    if (!self)
        return EFS_ERR_FENCED;
    struct member_store next = *ms;
    next.state = EFS_MEMBER_PROMISED;
    next.member_id = self->id;
    next.cluster = proposal->cluster;
    next.port = self->port;
    snprintf(next.addr, sizeof(next.addr), "%s", self->addr);
    next.members = *proposal;
    return ms_persist(ms, &next, err, errlen);
}

int member_store_learn(struct member_store *ms, const struct efs_membership *m,
                       char *err, size_t errlen)
{
    if (!efs_membership_valid(m)) {
        ms_err(err, errlen, "store %s: invalid membership record", ms->dir);
        return EFS_ERR_INVAL;
    }
    if (ms->state != EFS_MEMBER_JOINING && m->cluster != ms->cluster) {
        ms_err(err, errlen, "store %s belongs to cluster %016llx; a record of cluster %016llx "
               "is refused", ms->dir, (unsigned long long)ms->cluster,
               (unsigned long long)m->cluster);
        return EFS_ERR_FENCED;
    }
    const struct efs_member *self = ms_self(ms, m, err, errlen);
    if (!self)
        return EFS_ERR_FENCED;
    if (ms->state == EFS_MEMBER_FORMED || ms->state == EFS_MEMBER_PROMISED) {
        if (ms->state == EFS_MEMBER_FORMED && efs_membership_extends(&ms->members, m))
            return EFS_OK; /* the same or an earlier revision */
        if (!efs_membership_extends(m, &ms->members)) {
            ms_err(err, errlen, "store %s: committed membership of %u members (cluster %016llx) "
                   "conflicts with the persisted one of %u members (cluster %016llx)", ms->dir,
                   m->count, (unsigned long long)m->cluster, ms->members.count,
                   (unsigned long long)ms->members.cluster);
            return EFS_ERR_FENCED;
        }
    }
    struct member_store next = *ms;
    next.state = EFS_MEMBER_FORMED;
    next.member_id = self->id;
    next.cluster = m->cluster;
    next.port = self->port;
    snprintf(next.addr, sizeof(next.addr), "%s", self->addr);
    next.members = *m;
    return ms_persist(ms, &next, err, errlen);
}
