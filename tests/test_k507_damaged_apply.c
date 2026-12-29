/* K507: a member that cannot read its own store must not record a verdict for a committed command. The real
 * host_apply over a real segment in which one value length is damaged: a CREATE and an UNLINK must not be consumed
 * (non-OK return, the durable cursor stays, the group halts). The controls on a sound store (EEXIST, NOENT) must be consumed. */
#include <unistd.h>
#include "../src/server/raft_host.c"
#include "efs/kv_lsm.h"
#include "test_tmpdir.h"

#include <assert.h>

static int fails;

/* linked with --wrap=pread: while set, every read of a segment's blocks fails with EIO */
static _Atomic int eio; /* a KV thread reads it */
ssize_t __real_pread(int fd, void *p, size_t n, off_t off);
ssize_t __wrap_pread(int fd, void *p, size_t n, off_t off)
{
    if (eio) {
        errno = EIO;
        return -1;
    }
    return __real_pread(fd, p, n, off);
}
#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, m); exit(1); } } while (0)

static const struct efs_kv_lsm_cfg nosync = {.sync_mode = EFS_KV_LSM_NOSYNC};

struct member {
    char dir[EFS_TEST_PATH + 8];
    struct efs_raft_host *h;
    struct host_group *g;
    uint64_t index;
};

static int scan_stop(void *user, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    (void)k, (void)kl, (void)v, (void)vl;
    return *(int *)user;
}

static void member_open(struct member *m)
{
    uint8_t group = efs_raft_shard_group(efs_kv_inode_shard(EFS_ROOT_INO));

    m->h->kv = efs_kv_lsm_open(m->dir, &nosync);
    efs_kv_lsm_set_apply_io_dwell(m->h->kv, 1);
    CHECK(m->h->kv, "open kv");
    for (int i = 0; i < HOST_NGROUPS; i++) {
        m->h->g[i].host = m->h;
        m->h->g[i].group = (uint8_t)i;
        m->h->g[i].part_fd = -1;
    }
    m->g = group_slot(m->h, group);
    CHECK(m->g, "group");
    /* as the daemon: the engine reports a stored row a reader rejected (raft_host.c, after kv_lsm_open) */
    m->g->hosted = 1;
    efs_kv_lsm_set_decode_error(m->h->kv, host_stored_decode_error, m->h);
}

static int apply(struct member *m, const uint8_t *cmd, uint32_t len)
{
    return host_apply(m->g, ++m->index, 1, cmd, len);
}

static int verdict(struct member *m)
{
    struct efs_arc_view v;

    CHECK(efs_arc_load(&m->g->arc[m->index & HOST_APPLY_RC_MASK], &v, 100) && v.idx == m->index, "no verdict");
    return v.rc;
}

/* Index in the durable cursor, or 0 if it cannot be read. */
static uint64_t cursor(struct member *m)
{
    uint8_t key[7], value[16], got[16];
    uint32_t len = sizeof(got);

    host_kv_cursor(m->g->group, 0, key, value);
    return efs_kv_get(m->h->kv, key, sizeof(key), got, &len) == EFS_OK && len == 16 ? rd64be(got) : 0;
}

static uint32_t create_cmd(uint8_t *cmd, const char *name)
{
    struct efs_meta_attrs at = {.now = 1000};
    uint32_t len = 0;

    CHECK(pack_create_cmd(cmd, &len, EFS_ROOT_INO, S_IFREG | 0644, name, &at, 0, 0, 0, NULL, 0) == EFS_OK, "pack create");
    return len;
}

static uint32_t unlink_cmd(uint8_t *cmd, const char *name)
{
    uint32_t len = 0;

    CHECK(pack_unlink_cmd(cmd, &len, EFS_ROOT_INO, 2000, name, NULL, efs_kv_inode_shard(EFS_ROOT_INO)) == EFS_OK,
          "pack unlink");
    return len;
}

/* A sound store with files "a" and "b" under the root, everything in one level 0 segment. */
static void member_make(struct member *m, const char *top, const char *name)
{
    static struct efsd_server server = {.member_mode = EFS_MEMBER_MODE_FULL};
    uint8_t cmd[HOST_CMD_MAX];

    memset(m, 0, sizeof(*m));
    snprintf(m->dir, sizeof(m->dir), "%s/%s", top, name);
    m->h = calloc(1, sizeof(*m->h));
    CHECK(m->h && pthread_mutex_init(&m->h->mu, NULL) == 0, "host");
    m->h->s = &server; /* host_apply_dispatch checks the mode on each command. */
    member_open(m);
    CHECK(efs_meta_apply_mkfs(m->h->kv, 1, 7, 0, 0) == EFS_OK, "mkfs");
    CHECK(apply(m, cmd, create_cmd(cmd, "a")) == EFS_OK && verdict(m) == EFS_OK, "create a");
    CHECK(apply(m, cmd, create_cmd(cmd, "b")) == EFS_OK && verdict(m) == EFS_OK, "create b");
    CHECK(efs_kv_lsm_flush(m->h->kv) == EFS_OK, "flush");
}

/* One value length of the segment's first row is made to run past its block; reopen with no cached block. */
static void damage(struct member *m)
{
    const uint8_t big[4] = {0xff, 0xff, 0xff, 0x7f};
    char path[EFS_TEST_PATH + 300];
    struct dirent *de;
    DIR *d;
    int n = 0;

    efs_kv_lsm_close(m->h->kv);
    d = opendir(m->dir);
    CHECK(d, "opendir");
    while ((de = readdir(d))) {
        size_t l = strlen(de->d_name);
        if (l < 4 || strcmp(de->d_name + l - 4, ".sst"))
            continue;
        snprintf(path, sizeof(path), "%s/%s", m->dir, de->d_name);
        int fd = open(path, O_WRONLY);
        CHECK(fd >= 0 && pwrite(fd, big, 4, 5) == 4 && close(fd) == 0, "damage");
        n++;
    }
    closedir(d);
    CHECK(n >= 1, "no segment");
    printf("damaged %d segment(s)\n", n);
    member_open(m);
}

/* Lengths whose sum wraps (0xffffffff twice): the open and a scan refuse the block, neither reads past it. */
static void wrap_case(const char *top)
{
    struct member m;
    int go = 0;
    const uint8_t ff[8] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
    char path[EFS_TEST_PATH + 300];
    struct dirent *de;
    DIR *d;

    member_make(&m, top, "wrap");
    efs_kv_lsm_close(m.h->kv);
    d = opendir(m.dir);
    CHECK(d, "opendir");
    while ((de = readdir(d))) {
        size_t l = strlen(de->d_name);
        if (l < 4 || strcmp(de->d_name + l - 4, ".sst"))
            continue;
        snprintf(path, sizeof(path), "%s/%s", m.dir, de->d_name);
        int fd = open(path, O_WRONLY);
        CHECK(fd >= 0 && pwrite(fd, ff, 8, 1) == 8 && close(fd) == 0, "damage");
    }
    closedir(d);
    member_open(&m);
    CHECK(efs_kv_lsm_apply_begin(m.h->kv) == EFS_OK, "begin");
    CHECK(efs_kv_scan_prefix(m.h->kv, NULL, 0, scan_stop, &go) == EFS_ERR_STORE, "scan refuses");
    CHECK(efs_kv_lsm_apply_end(m.h->kv, NULL) == EFS_ERR_STORE, "end");
    printf("wrapping lengths: refused\n");
    efs_kv_lsm_close(m.h->kv);
    free(m.h);
}

static void damaged_case(const char *top, const char *what, int is_unlink)
{
    struct member m;
    uint8_t cmd[HOST_CMD_MAX], key[EFS_KV_KEY_MAX], val[512];
    uint32_t klen, vlen = sizeof(val);

    member_make(&m, top, what);
    uint64_t applied = m.index;
    damage(&m);
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO, key, &klen) == EFS_OK, "key");
    CHECK(efs_kv_get(m.h->kv, key, klen, val, &vlen) == EFS_ERR_PROTO, "the damaged block reads as PROTO");
    int ok = 1;
    for (int n = 0; n < 2; n++) {
        uint64_t before = m.index;
        int rc = apply(&m, cmd, is_unlink ? unlink_cmd(cmd, n ? "b" : "a") : create_cmd(cmd, n ? "d" : "c"));
        uint64_t at = cursor(&m);
        struct efs_arc_view v = {0};
        int has = efs_arc_load(&m.g->arc[m.index & HOST_APPLY_RC_MASK], &v, 100) && v.idx == m.index;
        int took = rc == EFS_OK || at == m.index;
        printf("%s %d on a damaged block: host_apply %d, verdict %s%d, cursor %llu (was %llu), damaged_row %d: %s\n",
               what, n + 1, rc, has ? "" : "none ", has ? v.rc : 0, (unsigned long long)at,
               (unsigned long long)(n ? before - 1 : applied), m.g->damaged_row, took ? "CONSUMED" : "not consumed");
        ok &= !took;
    }
    ok &= m.g->incompatible == 1 && m.g->halt_txn == EFS_ERR_STORE;
    fails += !ok;
    efs_kv_lsm_close(m.h->kv);
    free(m.h);
}

/* a different key per call, so the staged bytes add up */
static void staged_key_byte(struct efs_kv_item *it, uint8_t i)
{
    static uint8_t k[64][4];

    k[i][0] = 0xff, k[i][1] = 0xfd, k[i][2] = i, k[i][3] = 1;
    it->key = k[i];
    it->klen = 4;
}


/* The engine alone: whatever the reader does with the failed read, apply_end refuses the cursor. A callback's own
 * refusal is the reader's and does not. */
static void engine_case(const char *top)
{
    struct member m;
    uint8_t key[EFS_KV_KEY_MAX], val[512], ck[7], cv[16];
    uint32_t klen, vlen = sizeof(val);
    int stop = EFS_ERR_EXIST, go = 0;

    member_make(&m, top, "refusal");
    host_kv_cursor(m.g->group, m.index, ck, cv);
    struct efs_kv_item cur = {EFS_KV_PUT, ck, sizeof(ck), cv, sizeof(cv)};
    CHECK(efs_kv_lsm_apply_begin(m.h->kv) == EFS_OK, "begin");
    CHECK(efs_kv_scan_prefix(m.h->kv, NULL, 0, scan_stop, &stop) == EFS_ERR_EXIST, "callback code passes");
    CHECK(efs_kv_lsm_apply_end(m.h->kv, &cur) == EFS_OK, "a callback's refusal does not poison");

    damage(&m);
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO, key, &klen) == EFS_OK, "key");
    for (int scan = 0; scan < 2; scan++) {
        CHECK(efs_kv_lsm_apply_begin(m.h->kv) == EFS_OK, "begin");
        int rc = scan ? efs_kv_scan_prefix(m.h->kv, key, 2, scan_stop, &go)
                      : efs_kv_get(m.h->kv, key, klen, val, &vlen);
        CHECK(rc == EFS_ERR_STORE, scan ? "scan: engine code" : "get: engine code");
        CHECK(efs_kv_lsm_apply_end(m.h->kv, &cur) == EFS_ERR_STORE, "apply_end refuses the cursor");
    }
    printf("engine: get and scan of a damaged block refuse apply_end\n");
    efs_kv_lsm_close(m.h->kv);
    free(m.h);
}

/* Every entry apply reads or writes through: the engine's own failure refuses the cursor and what the scope
 * staged, whatever the caller did with the code. A read error is retried twice and is lasting the third time. */
static void entry_case(const char *top)
{
    static const char *const entry[] = {"get", "del", "scan", "scan_prefix", "scan_from", "batch"};
    static uint8_t big[1 << 20];
    int go = 0;

    for (int e = 0; e < 6; e++) {
        struct member m;
        uint8_t key[EFS_KV_KEY_MAX], val[512], ck[7], cv[16];
        const uint8_t staged[] = {0xff, 0xfe, 'n'};
        uint32_t klen, vlen;

        member_make(&m, top, entry[e]);
        efs_kv_lsm_close(m.h->kv);
        member_open(&m); /* no cached block: the next read goes to the file */
        CHECK(efs_kv_key_inode(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO, key, &klen) == EFS_OK, "key");
        host_kv_cursor(m.g->group, 777, ck, cv);
        struct efs_kv_item cur = {EFS_KV_PUT, ck, sizeof(ck), cv, sizeof(cv)};
        for (int pass = 1; pass <= 3; pass++) {
            usleep(2000); /* past the 1 ms dwell by the third */
            int want = pass < 3 ? EFS_ERR_IO : EFS_ERR_STORE, rc;

            vlen = sizeof(val);
            CHECK(efs_kv_lsm_apply_begin(m.h->kv) == EFS_OK, "begin");
            CHECK(efs_kv_put(m.h->kv, staged, sizeof(staged), staged, 1) == EFS_OK, "stage");
            eio = 1;
            switch (e) {
            case 0: rc = efs_kv_get(m.h->kv, key, klen, val, &vlen); break;
            case 1: rc = efs_kv_del(m.h->kv, key, klen); break;
            case 2: rc = m.h->kv->ops->scan(m.h->kv->ctx, scan_stop, &go); break;
            case 3: rc = efs_kv_scan_prefix(m.h->kv, key, 2, scan_stop, &go); break;
            case 4: rc = efs_kv_scan_from(m.h->kv, key, 2, key, klen, scan_stop, &go); break;
            default: { /* a write the engine cannot stage */
                struct efs_kv_item it = {EFS_KV_PUT, key, klen, big, sizeof(big)};
                rc = EFS_OK;
                for (int i = 0; i < 64 && rc == EFS_OK; i++) {
                    staged_key_byte(&it, (uint8_t)i);
                    rc = efs_kv_batch(m.h->kv, &it, 1);
                }
                want = rc;
                CHECK(rc != EFS_OK, "batch failed");
            }
            }
            eio = 0;
            if (rc != want)
                fprintf(stderr, "%s pass %d: rc %d want %d\n", entry[e], pass, rc, want);
            CHECK(rc == want, entry[e]);
            CHECK(efs_kv_lsm_apply_end(m.h->kv, &cur) == want, "apply_end refuses");
            if (e < 5) { /* what raft-status prints */
                struct efs_kv_read_state st;
                efs_kv_lsm_read_state(&st);
                CHECK(st.pass == (uint32_t)pass && st.err == EIO && st.file[0], "read state");
            }
        }
        /* only now: a read that succeeds resets the count */
        vlen = sizeof(val);
        CHECK(efs_kv_get(m.h->kv, staged, sizeof(staged), val, &vlen) == EFS_ERR_NOT_FOUND, "staged not written");
        CHECK(cursor(&m) != 777, "cursor not written");
        struct efs_kv_read_state rs;
        vlen = sizeof(val);
        CHECK(efs_kv_get(m.h->kv, key, klen, val, &vlen) == EFS_OK, "the block reads again");
        efs_kv_lsm_read_state(&rs);
        CHECK(rs.pass == 0, "a good read clears the status");
        printf("entry %s: refused, nothing written\n", entry[e]);
        efs_kv_lsm_close(m.h->kv);
        free(m.h);
    }
}

/* A file shorter than a block it should hold is lasting on the first read. */
static void short_case(const char *top)
{
    struct member m;
    uint8_t key[EFS_KV_KEY_MAX], val[512];
    uint32_t klen, vlen = sizeof(val);
    char path[EFS_TEST_PATH + 300];
    struct dirent *de;
    DIR *d;

    member_make(&m, top, "short");
    efs_kv_lsm_close(m.h->kv);
    member_open(&m);
    d = opendir(m.dir);
    CHECK(d, "opendir");
    while ((de = readdir(d))) {
        size_t l = strlen(de->d_name);
        if (l < 4 || strcmp(de->d_name + l - 4, ".sst"))
            continue;
        snprintf(path, sizeof(path), "%s/%s", m.dir, de->d_name);
        CHECK(truncate(path, 4) == 0, "truncate");
    }
    closedir(d);
    CHECK(efs_kv_key_inode(efs_kv_inode_shard(EFS_ROOT_INO), EFS_ROOT_INO, key, &klen) == EFS_OK, "key");
    CHECK(efs_kv_lsm_apply_begin(m.h->kv) == EFS_OK, "begin");
    CHECK(efs_kv_get(m.h->kv, key, klen, val, &vlen) == EFS_ERR_STORE, "short read is lasting");
    CHECK(efs_kv_lsm_apply_end(m.h->kv, NULL) == EFS_ERR_STORE, "end");
    printf("short read: lasting at once\n");
    efs_kv_lsm_close(m.h->kv);
    free(m.h);
}

int main(void)
{
    char top[EFS_TEST_PATH];
    uint8_t cmd[HOST_CMD_MAX];
    struct member m;

    efs_test_path(top, sizeof(top), "efs-k507-XXXXXX");
    CHECK(efs_test_mkdtemp(top), "tmpdir");

    /* true verdicts on a sound store: consumed */
    member_make(&m, top, "sound");
    CHECK(apply(&m, cmd, create_cmd(cmd, "a")) == EFS_OK && verdict(&m) == EFS_ERR_EXIST && cursor(&m) == m.index,
          "EEXIST is a verdict and is consumed");
    CHECK(apply(&m, cmd, unlink_cmd(cmd, "zz")) == EFS_OK && verdict(&m) == EFS_ERR_NOT_FOUND && cursor(&m) == m.index,
          "NOENT is a verdict and is consumed");
    efs_kv_lsm_close(m.h->kv);
    free(m.h);

    engine_case(top);
    entry_case(top);
    short_case(top);
    wrap_case(top);
    damaged_case(top, "create", 0);
    damaged_case(top, "unlink", 1);
    printf(fails ? "FAIL: %d\n" : "PASS\n", fails);
    return fails != 0;
}
