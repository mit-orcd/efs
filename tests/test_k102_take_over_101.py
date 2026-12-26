#!/usr/bin/env python3
"""1.0.2 takes over a 1.0.1 server store: the 200-byte EFSDUR03 durability record.

Slices the record, attach and abandon code of src/server/store.c into a harness (store.c itself needs Linux headers)
and drives it on real files:
  - a 1.0.1 record is read, never reused: the start takes a new verifier and 0 finds, a clean one stays clean, an
    unclean one stays fenced, and the file becomes EFSDUR04;
  - a start refused before serving puts the 200 bytes back;
  - a process killed at any write of the first start, or of that restore, leaves a record the next start reads;
  - EFSDUR02, and a 03 or 04 record of the wrong length or checksum, stay refused and unchanged.
A killed process stands in for a power cut: it proves the order of the calls, not what a drive keeps.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap, timeout

root = Path(__file__).resolve().parents[1]
text = Path(os.environ.get('EFS_TAKE_OVER_SOURCE', root / 'src/server/store.c')).read_text()


def span(first, last):
    i = text.index(first)
    return text[i:text.index(last, i)]


def function(head):
    i = text.index(head)
    return text[i:text.index('\n}\n', i) + 3]


sliced = (span('#define PUT_SYNC_RECORD ', '/* One barrier for everything') +
          function('static void put_sync_note(') + function('static void put_sync_attach(') +
          function('int server_put_sync_serving(void)\n{') +
          function('void server_put_sync_abandon(void)'))

sums = (root / 'src/common/checksum.c').read_text()
crc = sums[sums.index('static uint32_t crc_tab'):sums.index('\n}\n', sums.index('uint32_t efs_crc32(')) + 3]

code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/checksum.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
''' + crc + r'''
#ifdef __APPLE__
#include <sys/mount.h>
#define fdatasync fsync
#else
#include <sys/vfs.h>
#endif
struct efsd_server {
    uint64_t put_lost_finds;
    int put_record_old;
    uint32_t storage_path_count;
    char storage_paths[EFS_MAX_STORAGE_PATHS][EFS_MAX_PATH];
};
/* The process dies inside its cut_at-th write or rename; a write leaves its first cut_keep bytes. */
static int cut_at, cut_keep, calls;
static ssize_t cut_pwrite(int fd, const void *p, size_t n, off_t off)
{
    if (++calls == cut_at) {
        size_t k = (size_t)cut_keep < n ? (size_t)cut_keep : n;
        if (k) (void)!pwrite(fd, p, k, off);
        _exit(0);
    }
    return pwrite(fd, p, n, off);
}
static int cut_rename(const char *a, const char *b)
{
    if (++calls == cut_at) _exit(0);
    return rename(a, b);
}
#define pwrite cut_pwrite
#define rename cut_rename
static void *put_sync_thread(void *arg) { return arg; }
#define XFS_SUPER_MAGIC_ 0x58465342
''' + sliced + r'''
#undef pwrite
#undef rename

static char dir[1024], rec[1100];

/* The record 1.0, and 1.0.1, write: CRC at 192 over 0..191. */
static void old_record(uint8_t out[200], int clean, uint64_t verifier)
{
    memset(out, 0, 200);
    memcpy(out, "EFSDUR03", 8);
    efs_put_epoch_write(out + 8, 7);        /* boot */
    efs_put_epoch_write(out + 16, (uint64_t)clean);
    efs_put_epoch_write(out + 24, 33);      /* seq */
    efs_put_epoch_write(out + 32, 44);      /* time */
    efs_put_epoch_write(out + 40, verifier);
    efs_put_epoch_write(out + 48, 1);       /* roots */
    efs_put_epoch_write(out + 56, 1);       /* ring_ok */
    efs_put_epoch_write(out + 64, 1);       /* ring_n */
    efs_put_epoch_write(out + 72, 90);
    efs_put_epoch_write(out + 80, 91);
    efs_put_epoch_write(out + 192, efs_crc32(out, 192));
}
static void put_file(const void *p, size_t n)
{
    int fd = open(rec, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    assert(fd >= 0 && write(fd, p, n) == (ssize_t)n && !close(fd));
}
static size_t get_file(uint8_t *p, size_t cap)
{
    int fd = open(rec, O_RDONLY);
    assert(fd >= 0);
    ssize_t n = read(fd, p, cap);
    assert(n >= 0 && !close(fd));
    return (size_t)n;
}
static int reuse(struct efsd_server *s, uint64_t *epoch)
{
    memset(s, 0, sizeof(*s));
    s->storage_path_count = 1;
    snprintf(s->storage_paths[0], EFS_MAX_PATH, "%s", dir);
    return put_sync_reuse_epoch(s, epoch);
}
static struct put_sync_root *attach(uint64_t verifier)
{
    struct put_sync_root *r = &put_sync_roots[0];
    memset(r, 0, sizeof(*r));
    put_sync_state[0] = 0;
    put_sync_serving = put_sync_stopped = 0;
    put_sync_attach(r, dir, verifier, 1, 0);
    put_sync_state[0] = r->fd >= 0 ? 1 : 0;
    return r;
}
static void detach(struct put_sync_root *r)
{
    if (r->fd < 0) return;
    if (r->thread_started && !r->stop) pthread_join(r->thread, NULL);
    close(r->fd);
    close(r->record_fd);
    r->fd = -1;
}
#define CHECK(x) do { if (!(x)) { printf("FAIL line %d: %s\n", __LINE__, #x); fails++; } } while (0)

int main(int argc, char **argv)
{
    assert(argc == 2);
    snprintf(dir, sizeof(dir), "%s", argv[1]);
    snprintf(rec, sizeof(rec), "%s/%s", dir, PUT_SYNC_RECORD);
    int fails = 0;
    struct efsd_server *s = calloc(1, sizeof(*s));
    uint8_t old[200], got[256];
    uint64_t epoch;

    for (int clean = 1; clean >= 0; clean--) {
        old_record(old, clean, 101);
        put_file(old, 200);
        epoch = 5;
        CHECK(reuse(s, &epoch) == EFS_OK && !epoch && !s->put_lost_finds && s->put_record_old);
        struct put_sync_root *r = attach(202);
        CHECK(r->fd >= 0);
        if (r->fd < 0) continue;
        CHECK(r->boot == 8 && r->recovery_uncertain == !clean && r->ring_ok == clean);
        CHECK(r->ring_n == 2 && r->ring[0].verifier == 101 && r->ring[1].verifier == 90);
        struct put_sync_record now;
        CHECK(get_file(got, sizeof(got)) == 208 && !memcmp(got, "EFSDUR04", 8));
        int fd = open(rec, O_RDONLY);
        /* Nothing was written yet: a clean root keeps its clean mark until the daemon serves. */
        CHECK(put_sync_record_read(fd, &now) == EFS_OK && now.verifier == 202 && (int)now.clean == clean && !now.finds);
        close(fd);
        server_put_sync_abandon(); /* refused before serving: the 1.0.1 record again, byte for byte */
        CHECK(get_file(got, sizeof(got)) == 200 && !memcmp(got, old, 200));
        close(r->fd);
        close(r->record_fd);
    }

    /* A cut before serving, then the next start: a root that was clean is not fenced, an unclean one still is.
     * After serving, a cut fences it as after any start; a root whose record cannot be written refuses to serve. */
    for (int clean = 1; clean >= 0; clean--) {
        old_record(old, clean, 101);
        put_file(old, 200);
        struct put_sync_root *r = attach(202);
        CHECK(r->fd >= 0);
        detach(r); /* killed: nothing more is written */
        r = attach(303);
        CHECK(r->fd >= 0 && r->recovery_uncertain == !clean);
        detach(r);
        put_file(old, 200);
        r = attach(202);
        int rw = r->record_fd;
        r->record_fd = open(rec, O_RDONLY);
        if (clean) CHECK(server_put_sync_serving() != EFS_OK && !put_sync_serving);
        close(r->record_fd);
        r->record_fd = rw;
        CHECK(server_put_sync_serving() == EFS_OK && put_sync_serving);
        for (int i = 0; i < EFS_MAX_STORAGE_PATHS; i++) CHECK(!put_sync_roots[i].holds_clean); /* no second write at the first PUT */
        detach(r);
        r = attach(303);
        CHECK(r->fd >= 0 && r->recovery_uncertain);
        detach(r);
    }

    /* If that write cannot take the mark away, it is not acknowledged, and neither is the next. */
    {
        old_record(old, 1, 101);
        put_file(old, 200);
        struct put_sync_root *r = attach(202);
        int rw = r->record_fd;
        r->record_fd = open(rec, O_RDONLY);
        CHECK(put_sync_note(r, 1) == EFS_ERR_IO);
        CHECK(put_sync_note(r, 1) == EFS_ERR_IO);
        close(r->record_fd);
        r->record_fd = rw;
        detach(r);
    }

    /* A write that comes before the serving call drops the clean mark first: a cut then fences. */
    {
        old_record(old, 1, 101);
        put_file(old, 200);
        struct put_sync_root *r = attach(202);
        CHECK(r->fd >= 0);
        put_sync_note(r, 1);
        detach(r);
        r = attach(303);
        CHECK(r->fd >= 0 && r->recovery_uncertain);
        detach(r);
    }

    /* A first start stopped part way: one root already new, one still 1.0.1's, same verifier, both clean. */
    {
        char two[1100], first[1100];
        snprintf(two, sizeof(two), "%s/b", dir);
        snprintf(first, sizeof(first), "%s/%s", two, PUT_SYNC_RECORD);
        assert(!mkdir(two, 0755));
        struct put_sync_root w = {.boot = 8, .verifier = 101, .root_count = 2, .index = 0};
        pthread_mutex_init(&w.rec_mu, NULL);
        old_record(old, 1, 101);
        efs_put_epoch_write(old + 48, 2);
        efs_put_epoch_write(old + 192, efs_crc32(old, 192));
        int fd = open(rec, O_RDWR | O_CREAT | O_TRUNC, 0644);
        assert(fd >= 0);
        w.record_fd = fd;
        assert(put_sync_record_write(&w, 3, 1) == EFS_OK && !close(fd));
        fd = open(first, O_WRONLY | O_CREAT, 0644);
        assert(fd >= 0 && write(fd, old, 200) == 200 && !close(fd));
        memset(s, 0, sizeof(*s));
        s->storage_path_count = 2;
        snprintf(s->storage_paths[0], EFS_MAX_PATH, "%s", dir);
        snprintf(s->storage_paths[1], EFS_MAX_PATH, "%s", two);
        epoch = 5;
        CHECK(put_sync_reuse_epoch(s, &epoch) == EFS_OK && !epoch && !s->put_lost_finds && s->put_record_old);
        assert(!unlink(first) && !rmdir(two));
    }

    /* Killed at every write and rename of the first start, then of the restore after a refused one. */
    for (int restore = 0; restore < 2; restore++) {
        int cuts = 0;
        for (int at = 1; at < 12; at++)
            for (int keep = 0; keep <= 208; keep += 8) {
                old_record(old, 1, 101);
                put_file(old, 200);
                fflush(stdout);
                pid_t pid = fork();
                assert(pid >= 0);
                if (!pid) {
                    calls = 0; /* inherited from the parent's own starts */
                    if (!restore) { cut_at = at; cut_keep = keep; }
                    struct put_sync_root *r = attach(202);
                    if (restore && r->fd >= 0) { calls = 0; cut_at = at; cut_keep = keep; server_put_sync_abandon(); }
                    _exit(3); /* fewer than `at` calls */
                }
                int st;
                assert(waitpid(pid, &st, 0) == pid && WIFEXITED(st));
                if (WEXITSTATUS(st) == 3) continue;
                cuts++;
                if (reuse(s, &epoch) != EFS_OK) {
                    printf("FAIL %s cut in call %d after %d bytes: the next start refuses the record\n",
                           restore ? "restore" : "first start", at, keep);
                    fails++;
                    keep = 208;
                    continue;
                }
                struct put_sync_root *r = attach(303);
                CHECK(r->fd >= 0);
                detach(r);
            }
        printf("%s: %d cut points tried\n", restore ? "restore" : "first start", cuts);
        CHECK(cuts > 0);
    }

    /* Still refused, and left as found. */
    static const struct { const char *magic; size_t len; int bad_crc; } no[] = {
        {"EFSDUR02", 200, 0}, {"EFSDUR03", 200, 1}, {"EFSDUR03", 208, 0}, {"EFSDUR03", 80, 0}, {"EFSDUR04", 200, 0}};
    for (unsigned i = 0; i < sizeof(no) / sizeof(no[0]); i++) {
        uint8_t bad[208] = {0};
        old_record(bad, 1, 101);
        memcpy(bad, no[i].magic, 8);
        efs_put_epoch_write(bad + 192, efs_crc32(bad, 192) ^ (uint64_t)no[i].bad_crc);
        put_file(bad, no[i].len);
        CHECK(reuse(s, &epoch) == EFS_ERR_IO && !epoch);
        struct put_sync_root *r = attach(202);
        CHECK(r->fd < 0);
        CHECK(get_file(got, sizeof(got)) == no[i].len && !memcmp(got, bad, no[i].len));
    }
    printf(fails ? "take-over: %d FAIL\n" : "take-over from 1.0.1 PASS\n", fails);
    return fails != 0;
}
'''

cc = shlex.split(os.environ.get('CC', 'cc'))
with tempfile.TemporaryDirectory() as d:
    src, exe, store = Path(d) / 'h.c', Path(d) / 'h', Path(d) / 'root'
    store.mkdir()
    src.write_text(code)
    subprocess.run(cc + ['-std=gnu11', '-D_GNU_SOURCE', '-D_DARWIN_C_SOURCE', '-O1', '-g', '-Wall', '-pthread',
                         '-Wno-unused-function', '-I' + str(root / 'include')] + cflags() +
                   [str(src), '-o', str(exe)], check=True)
    out = subprocess.run(wrap() + [str(exe), str(store)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         universal_newlines=True, timeout=timeout(60))
    print(out.stdout, end='')
    assert out.returncode == 0, 'harness failed rc=%d' % out.returncode
