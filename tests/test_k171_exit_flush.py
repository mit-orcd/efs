#!/usr/bin/env python3
"""K171/D64: the FLUSHes of a SIGKILLed process's exit are answered before the
flush; every other FLUSH is answered after it.

The real code of efs_fuse/write.c (the stat reading, the early reply's table,
the flush behind it, close()'s flush), ll_flush_run of ll_run.c, the per-inode
writeback error state of client write.c and efs_file_sync_error of support.c.
Stubs: the flush itself, the reply and RELEASE (it frees the handle, so a later
read of it is an AddressSanitizer or crash failure). No daemon or mount.
Env EFS_K171_FLUSH_SOURCE, EFS_K171_LLRUN_SOURCE: other write.c / ll_run.c.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap, timeout
root = Path(__file__).resolve().parents[1]
fuse = Path(os.environ.get('EFS_K171_FLUSH_SOURCE', root / 'src/client/efs_fuse/write.c')).read_text()
llrun = Path(os.environ.get('EFS_K171_LLRUN_SOURCE', root / 'src/client/efs_fuse/ll_run.c')).read_text()
client = (root / 'src/client/write.c').read_text()
support = (root / 'src/client/efs_fuse/support.c').read_text()


def function(text, name):
    m = re.search(r'^(?:static )?[\w][\w \t*]*?\b%s\([^;{]*\)\s*\{' % name, text, re.M)
    assert m, name
    return text[m.start():text.index('\n}', m.start()) + 3]


behind = fuse[fuse.index('#define FUSE_PF_EXITING'):fuse.index('\nint efs_fuse_flush_ino(')]
behind = behind.replace('fopen(', 'stat_fopen(')
errors = client[client.index('#define WB_ERROR_BUCKETS'):client.index('/* Named test seams')]
errors += client[client.index('static pthread_mutex_t g_wb_error_mu'):client.index('/* Ends the given-up errors once')]

code = r'''
#include "efs/common.h"
#include "efs/wb_recovery.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint64_t fuse_ino_t;
struct fuse_file_info { uint64_t fh; };
struct efs_file_handle { efs_ino_t ino; struct efs_wb_description *errors; };
struct fuse_ctx { int pid; };
typedef struct fake_req { struct fuse_ctx ctx; } *fuse_req_t;
static __thread fuse_req_t t_req;
static const struct fuse_ctx *fuse_req_ctx(fuse_req_t r) { return &r->ctx; }
#define FUSE_FLUSH_WAITS (-1)
#define FUSE_FLUSH_JOINED (-2)
''' + errors + r'''
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi)
{ return fi && fi->fh ? (struct efs_file_handle *)(uintptr_t)fi->fh : NULL; }
static efs_ino_t efs_file_ino(struct fuse_file_info *fi, efs_ino_t ino)
{ struct efs_file_handle *h = efs_file_handle(fi); return h ? h->ino : ino; }
static int virt_kind(fuse_ino_t i) { return i >= 1000; }
static void efs_fuse_log_err(const char *w, int rc, efs_ino_t i, int a, int b, const char *c)
{ (void)w; (void)rc; (void)i; (void)a; (void)b; (void)c; }
/* /proc/<tid>/stat: one line the test sets. */
static const char *stat_line;
static int stat_opens;
static FILE *stat_fopen(const char *path, const char *mode)
{
    (void)mode;
    __atomic_add_fetch(&stat_opens, 1, __ATOMIC_RELAXED);
    assert(!strncmp(path, "/proc/", 6) && strstr(path, "/stat"));
    if (!stat_line)
        return NULL;
    FILE *f = tmpfile();
    assert(f && fputs(stat_line, f) >= 0);
    rewind(f);
    return f;
}
/* The flush: what it does is the case's. */
static int (*flush_body)(efs_ino_t);
static int efs_append_flush_report(const char *caller, efs_ino_t ino)
{ assert(!strcmp(caller, "close")); return flush_body(ino); }
''' + function(support, 'efs_file_sync_error') + behind + function(fuse, 'efs_fuse_flush_ino') + r'''
static void lookup_memo_mutation_begin(void);
static void lookup_memo_mutation_end(void);
static void fuse_reply_err(fuse_req_t req, int err);
static int plocks, plocks_at_reply; /* K226: the release, which needs the handle */
static void efs_fuse_plock_flush(fuse_ino_t ino, struct fuse_file_info *fi)
{ (void)ino; assert(efs_file_handle(fi)->ino == 3); plocks++; }
''' + function(llrun, 'll_flush_run') + r'''
/* "pid (comm) S ..." with field 9 = flags and field 52 = exit_code. */
static char *line_for(const char *comm, unsigned long flags, const char *code, int fields)
{
    static char out[2048];
    int n = snprintf(out, sizeof(out), "4242 (%s) R", comm);
    for (int f = 4; f <= fields; f++) {
        if (f == 9)
            n += snprintf(out + n, sizeof(out) - n, " %lu", flags);
        else if (f == 52)
            n += snprintf(out + n, sizeof(out) - n, " %s", code);
        else
            n += snprintf(out + n, sizeof(out) - n, " %d", f == 15 ? 9 : 1);
    }
    snprintf(out + n, sizeof(out) - n, "\n");
    return out;
}
#define EXITING 0x400104ul
static int killed_by(const char *line)
{
    static char copy[2048];
    snprintf(copy, sizeof(copy), "%s", line);
    return stat_killed_exiting(copy);
}
static void parser(void)
{
    assert(killed_by(line_for("sh", EXITING, "9", 52)));
    assert(killed_by(line_for("a ) 9 (b", EXITING, "9", 52)));
    assert(!killed_by(line_for("sh", EXITING & ~4ul, "9", 52))); /* not exiting */
    const char *others[] = { "0", "15", "137", "134", "2304", "1", "-9", "90" };
    for (unsigned i = 0; i < sizeof(others) / sizeof(*others); i++)
        assert(!killed_by(line_for("sh", EXITING, others[i], 52)));
    assert(!killed_by(line_for("sh", EXITING, "9", 51))); /* no field 52 */
    assert(!killed_by("4242 sh R 1 1"));
    assert(!killed_by(""));
    stat_line = line_for("sh", EXITING, "9", 52);
    assert(caller_killed_exiting(7) && !caller_killed_exiting(0) && !caller_killed_exiting(-1));
    assert(stat_opens == 1);
    stat_line = NULL; /* unreadable, or gone */
    assert(!caller_killed_exiting(7));
    puts("K171 exit flush: only a bare signal 9 with PF_EXITING; anything unread says no PASS");
}
/* ---- the table ---- */
static int runs[64];
static efs_ino_t join_during; /* one more exit FLUSH of this inode while it is flushed */
static struct fuse_file_info nofi;
static int counted(efs_ino_t ino)
{
    runs[ino]++;
    if (join_during == ino) {
        join_during = 0;
        assert(efs_fuse_flush_early(ino, &nofi, 7) == FUSE_FLUSH_JOINED);
        efs_fuse_flush_behind(FUSE_FLUSH_JOINED); /* nothing to do */
        assert(runs[ino] == 1);
    }
    return EFS_OK;
}
static void table(void)
{
    flush_body = counted;
    stat_line = line_for("sh", EXITING, "0", 52);
    assert(efs_fuse_flush_early(5, &nofi, 7) == FUSE_FLUSH_WAITS);
    stat_line = line_for("sh", EXITING, "9", 52);
    assert(efs_fuse_flush_early(1000, &nofi, 7) == FUSE_FLUSH_WAITS); /* a virtual file */
    int slot[FUSE_FLUSH_BEHIND_MAX];
    for (int i = 0; i < FUSE_FLUSH_BEHIND_MAX; i++) {
        slot[i] = efs_fuse_flush_early(10 + i, &nofi, 7);
        assert(slot[i] >= 0);
    }
    assert(efs_fuse_flush_early(40, &nofi, 7) == FUSE_FLUSH_WAITS); /* full: as before */
    assert(efs_fuse_flush_early(10, &nofi, 7) == FUSE_FLUSH_JOINED); /* full, but covered */
    efs_fuse_flush_behind(slot[0]);
    assert(runs[10] == 2); /* the joined FLUSH got a pass of its own */
    assert(efs_fuse_flush_early(40, &nofi, 7) == slot[0]); /* the slot is free again */
    join_during = 40;
    efs_fuse_flush_behind(slot[0]);
    assert(runs[40] == 2 && !join_during);
    for (int i = 1; i < FUSE_FLUSH_BEHIND_MAX; i++) {
        efs_fuse_flush_behind(slot[i]);
        assert(runs[10 + i] == 1);
    }
    for (int i = 0; i < FUSE_FLUSH_BEHIND_MAX; i++)
        assert(!g_behind[i].ino);
    /* A quarter of the mount's workers, eight at most; below four, none. */
    unsigned workers[] = { 1, 3, 4, 8, 31, 32, 1000 };
    int want[] = { 0, 0, 1, 2, 7, 8, 8 };
    for (unsigned w = 0; w < 7; w++) {
        efs_fuse_flush_workers(workers[w]);
        int n = 0, got[FUSE_FLUSH_BEHIND_MAX + 1];
        while (n <= FUSE_FLUSH_BEHIND_MAX && (got[n] = efs_fuse_flush_early(20 + n, &nofi, 7)) >= 0)
            n++;
        assert(n == want[w]);
        if (n)
            assert(efs_fuse_flush_early(20, &nofi, 7) == FUSE_FLUSH_JOINED);
        while (n--)
            efs_fuse_flush_behind(got[n]);
    }
    efs_fuse_flush_workers(32);
    puts("K171 exit flush: one flush per inode, a later FLUSH gets one more pass, past a quarter of the workers it waits PASS");
}
/* ---- ll_flush_run: reply, then RELEASE, then the flush ---- */
static int replies, reply_err, flushes_at_reply, flushes, memo, flush_rc;
static struct fuse_file_info *releasing;
static int plain(efs_ino_t ino)
{
    assert(ino == 3 && memo == 1);
    flushes++;
    return flush_rc;
}
static void lookup_memo_mutation_begin(void) { memo++; }
static void lookup_memo_mutation_end(void) { memo--; }
static void fuse_reply_err(fuse_req_t req, int err)
{
    (void)req;
    replies++;
    reply_err = err;
    flushes_at_reply = flushes;
    plocks_at_reply = plocks;
    if (releasing) { /* the kernel's RELEASE, at once: the handle is gone */
        struct efs_file_handle *h = efs_file_handle(releasing);
        efs_wb_description_close(h->errors);
        free(h);
        releasing->fh = 0xdead000;
        assert(!t_req);
    }
}
static struct fuse_file_info open_file(efs_ino_t ino)
{
    struct efs_file_handle *h = calloc(1, sizeof(*h));
    assert(h);
    h->ino = ino;
    h->errors = efs_wb_description_open(ino);
    assert(h->errors);
    return (struct fuse_file_info){ .fh = (uintptr_t)h };
}
static void close_file(struct fuse_file_info *fi)
{
    struct efs_file_handle *h = efs_file_handle(fi);
    efs_wb_description_close(h->errors);
    free(h);
    fi->fh = 0;
}
static void release_first(void)
{
    struct fake_req req = { { 7 } };
    flush_body = plain;
    struct fuse_file_info fi = open_file(3);
    stat_line = line_for("sh", EXITING, "9", 52);
    releasing = &fi;
    flush_rc = EFS_ERR_NET;
    ll_flush_run(&req, 99, &fi); /* 99: only the handle knows the inode */
    assert(replies == 1 && reply_err == 0 && flushes_at_reply == 0 && flushes == 1);
    assert(plocks == 1 && plocks_at_reply == 1);
    assert(!memo && !t_req);
    releasing = NULL;
    /* A FLUSH that is not a killed exit's: after the flush, with its error. */
    fi = open_file(3);
    stat_line = line_for("sh", EXITING, "15", 52);
    ll_flush_run(&req, 99, &fi);
    assert(replies == 2 && reply_err == EIO && flushes_at_reply == 2);
    flush_rc = EFS_OK;
    ll_flush_run(&req, 99, &fi);
    assert(replies == 3 && reply_err == 0 && flushes_at_reply == 3 && !memo && !t_req);
    assert(plocks == 3);
    close_file(&fi);
    puts("K171 exit flush: answered 0 before the flush, which runs with the handle released; others as before PASS");
}
/* ---- the error rule: what another descriptor's fsync() reports ---- */
static int lose;
static int failing(efs_ino_t ino)
{
    if (lose)
        wb_error_record_lost(ino);
    else
        assert(wb_error_record_add(ino));
    return EFS_ERR_NET;
}
static void errors_as_before(void)
{
    flush_body = failing;
    for (lose = 0; lose < 2; lose++) {
        int other_saw[2][3], sharer_saw[2];
        for (int killed = 0; killed < 2; killed++) {
            efs_ino_t ino = 600 + 10 * lose + killed;
            struct fuse_file_info dead = open_file(ino), other = open_file(ino);
            stat_line = line_for("sh", EXITING, killed ? "9" : "0", 52);
            if (killed) {
                int s = efs_fuse_flush_early(ino, &dead, 7);
                assert(s >= 0);
                efs_fuse_flush_behind(s);
            } else {
                assert(efs_fuse_flush_ino(ino, &dead) == -EIO);
            }
            /* A descriptor that shares the dead one's description (fork). */
            sharer_saw[killed] = efs_file_sync_error(&dead, ino, 0, EFS_OK);
            for (int i = 0; i < 3; i++)
                other_saw[killed][i] = efs_file_sync_error(&other, ino, 0, EFS_OK);
            close_file(&dead);
            close_file(&other);
        }
        assert(!memcmp(other_saw[0], other_saw[1], sizeof(other_saw[0])));
        assert(other_saw[1][0] == EFS_ERR_IO);
        /* The one difference: a lost byte close() would have taken from a
         * shared description is still reported to it. */
        printf("%s: shared description after close() %d, after a killed exit %d\n", lose ? "lost" : "stalled",
               sharer_saw[0], sharer_saw[1]);
        assert(sharer_saw[1] == EFS_ERR_IO);
        assert(sharer_saw[0] == (lose ? EFS_OK : EFS_ERR_IO));
    }
    puts("K171 exit flush: a failed flush behind leaves every other descriptor's report as after a failed close() PASS");
}
/* ---- threads: never two flushes of an inode, none left uncovered ---- */
#define INOS 12
static unsigned long tick, asked[INOS], started[INOS];
static int inside[INOS];
static int racing(efs_ino_t ino)
{
    assert(__atomic_add_fetch(&inside[ino], 1, __ATOMIC_SEQ_CST) == 1);
    __atomic_store_n(&started[ino], __atomic_add_fetch(&tick, 1, __ATOMIC_SEQ_CST), __ATOMIC_SEQ_CST);
    sched_yield();
    __atomic_sub_fetch(&inside[ino], 1, __ATOMIC_SEQ_CST);
    return EFS_OK;
}
static void *killer(void *seed)
{
    unsigned r = (unsigned)(uintptr_t)seed;
    for (int i = 0; i < 3000; i++) {
        efs_ino_t ino = rand_r(&r) % INOS;
        if (!ino)
            continue;
        unsigned long at = __atomic_add_fetch(&tick, 1, __ATOMIC_SEQ_CST); /* the exit's writes */
        int slot = efs_fuse_flush_early(ino, &nofi, 7);
        if (slot == FUSE_FLUSH_WAITS)
            continue;
        unsigned long seen = __atomic_load_n(&asked[ino], __ATOMIC_SEQ_CST);
        while (seen < at && !__atomic_compare_exchange_n(&asked[ino], &seen, at, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST))
            ;
        efs_fuse_flush_behind(slot);
    }
    return NULL;
}
static void threads(void)
{
    flush_body = racing;
    stat_line = line_for("sh", EXITING, "9", 52);
    static char fixed[2048];
    snprintf(fixed, sizeof(fixed), "%s", stat_line);
    stat_line = fixed;
    pthread_t t[8];
    for (unsigned i = 0; i < 8; i++)
        assert(!pthread_create(&t[i], NULL, killer, (void *)(uintptr_t)(i + 1)));
    for (unsigned i = 0; i < 8; i++)
        pthread_join(t[i], NULL);
    for (int i = 1; i < INOS; i++)
        assert(started[i] > asked[i]);
    puts("K171 exit flush: no two flushes of an inode at once, and one starts after every early reply PASS");
}
int main(void)
{
    parser();
    table();
    release_first();
    errors_as_before();
    threads();
    return 0;
}
'''
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Wno-unused-function', '-I' + str(root / 'include'),
         '-I' + str(root / 'src/client')]
with tempfile.TemporaryDirectory(prefix='efs-k171-exit-flush-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'test')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags +
                   [str(p), '-pthread', '-o', exe], check=True)
    subprocess.run(wrap() + [exe], check=True, timeout=timeout(30))
