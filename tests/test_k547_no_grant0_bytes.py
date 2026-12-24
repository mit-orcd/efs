#!/usr/bin/env python3
"""K547 condition 1: under the proposed rule a publication with grant 0 needs the sender's lease row, which the last
close() removes. Can bytes that would publish with grant 0 outlive that close? Each case shows why not, on the
production bodies where they can be sliced. It is green on devel; a change that breaks a case reopens the question.

A. A shared-mode write() (grant 0) publishes before it returns, or discards what it staged (failed close() cases).
B. An exclusive holder's entry, with its grant, outlives the last close while nothing gave the rights back.
C. No shared mapping, so no mmap() writeback: by source (a mount's ENODEV is test_k274's)."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
write = (root / 'src/client/efs_fuse/write.c').read_text()
deleg = (root / 'src/client/efs_fuse/delegation.c').read_text()


def func(src, signature):
    a = src.index(signature)
    return src[a:src.index('\n}', a) + 2] + '\n'


head = r'''
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <fcntl.h>
#include "client_internal.h"
#define EFS_FAULTS 0
'''
shared = head + r'''
#define CS 131072u
__thread int efs_capture_shared_report;
__thread struct efs_unknown_report efs_last_unknown_report;
static int report_rc, reports, takes, append_given_up;
static uint64_t took_first, took_end;
static uint32_t fuse_chunk_size(void) { return CS; }
static int efs_rc_to_errno(int rc) { return rc ? -EIO : 0; }
static int efs_append_flush_report(const char *why, efs_ino_t ino) { (void)why; (void)ino; reports++; return report_rc; }
void efs_dcache_take_back(efs_ino_t ino, uint32_t a, uint32_t b) { (void)ino; takes++; took_first = a; took_end = b; }
static int append_shared_end(int stored, uint64_t *off, uint64_t *len)
{ if (stored || !append_given_up) return 0; *off = 3ull * CS; *len = CS; return 1; }
int efs_client_stat_refresh(efs_ino_t ino, struct efs_inode *row) { (void)ino; (void)row; return EFS_OK; }
struct fuse_file_info { int flags; };
''' + func(write, 'static int shared_write_publish(') + func(write, 'static int shared_write_finish(') + r'''
int main(void)
{
    struct fuse_file_info plain = {0}, app = {O_APPEND};
    int unknown = 0;
    /* stored: published before the return, nothing discarded */
    assert(shared_write_finish(7, &plain, CS, 2 * CS, 2 * CS, 0, &unknown) == 2 * CS && reports == 1 && !takes);
    /* publication refused, and staging failed: the call's chunks are discarded */
    report_rc = EFS_ERR_IO;
    assert(shared_write_finish(7, &plain, CS, 2 * CS, 2 * CS, 0, &unknown) < 0 && takes == 1);
    assert(took_first == 1 && took_end == 3);
    assert(shared_write_finish(7, &plain, CS, 100, -EIO, 0, &unknown) < 0 && takes == 2);
    /* the same for O_APPEND: the reservation is given back and its bytes discarded */
    append_given_up = 1;
    assert(shared_write_finish(7, &app, 0, CS, CS, 0, &unknown) < 0 && takes == 3);
    assert(took_first == 3 && took_end == 4);
    /* no reservation was kept: nothing was staged (an append stages only after its reservation), nothing to discard */
    append_given_up = 0;
    assert(shared_write_finish(7, &app, 0, CS, -EIO, 0, &unknown) < 0 && takes == 3);
    puts("K547 A: a shared write() leaves nothing for a later publication PASS");
    return 0;
}
'''
exclusive = head + r'''
#define DELEG_BUCKETS 257u
struct efs_file_delegation {
    struct efs_file_delegation *next;
    efs_ino_t ino; uint64_t gen, grant, own_grant, flush_cookie; unsigned references, handles;
    int mirror_due, exclusive, blocked, retain, refused, own_loss; struct efs_cv changed;
    pthread_mutex_t transition;
};
static struct efs_file_delegation *files[DELEG_BUCKETS];
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static unsigned live = 1;
struct efs_client g_client;
static void rearm(struct efs_file_delegation *f) { (void)f; }
int efs_wait_sleep(pthread_cond_t *c, pthread_mutex_t *m, uint64_t u) { (void)c; (void)m; (void)u; return ETIMEDOUT; }
''' + func(deleg, 'static void file_put(') + func(deleg, 'static void set_mode(') + r'''
/* file_grant's lookup; its mirror step is test_k397_file_grant.py's */
static uint64_t grant_of(efs_ino_t ino, uint64_t gen)
{
    for (struct efs_file_delegation *f = files[ino % DELEG_BUCKETS]; f; f = f->next)
        if (f->ino == ino && f->gen == gen)
            return f->grant;
    return 0;
}
int main(void)
{
    static struct efs_file_delegation file = { .ino = 8193, .gen = 1, .grant = 1, .references = 1, .handles = 1 };
    efs_cv_init(&file.changed);
    files[8193 % DELEG_BUCKETS] = &file;
    set_mode(&file, 1, 0, 1);      /* rights held, as a create's open step or a GRANT_ACK leaves them */
    file.handles = 0;              /* last close; the drain failed, so no set_mode() gave the rights back */
    file_put(&file);
    assert(files[8193 % DELEG_BUCKETS] == &file && grant_of(8193, 1) == 1);
    puts("K547 B: left bytes of an exclusive holder still carry its grant after the last close PASS");
    return 0;
}
'''
lookup = 'return f->grant' if 'return f->grant' in deleg else 'grant = f->grant;'
assert lookup in func(deleg, 'static int file_grant('), 'file_grant no longer answers the entry\'s grant'
# A: the only grant-0 writers are the two write entries, both of which end in shared_write_finish when shared.
assert write.count('rc = shared_write_finish(ino, fi,') == 2
assert write.count('int staged = rc == 0 && use.shared') == 2
assert 'use->shared = !cached && !f->exclusive;' in deleg

with tempfile.TemporaryDirectory(prefix='efs-k547-') as d:
    for name, text in (('shared', shared), ('exclusive', exclusive)):
        p = Path(d) / (name + '.c')
        p.write_text(text)
        exe = str(p.with_suffix(''))
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                       ['-std=gnu11', '-w', '-pthread', '-I' + str(root / 'include'),
                        '-I' + str(root / 'src/client'), *cflags(), str(p),
                        str(root / 'src/client/progress.c'), str(root / 'src/client/stop_phase.c'),
                        '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip',
                        '-ffunction-sections', '-fdata-sections', '-o', exe], check=True)
        subprocess.run([*wrap(), exe], check=True, timeout=15)

# A, O_APPEND: staging follows a successful reservation, and a sent reservation always has its owed entry.
append = (root / 'src/client/efs_fuse/append.c').read_text()
assert 'rc = append_reserve_offset(ino, size, &offset, stage);\n    if (rc == 0) {\n        efs_client_append_stage_commit(' in write
assert write.count('efs_client_append_stage_commit(') == 1
assert 'if (!o || append_owed_locked(ino, 1)) abort();' in append, 'append_hold() may now return NULL'

# C
client = ''.join(p.read_text() for p in sorted((root / 'src/client').rglob('*.c')))
assert 'DIRECT_IO_ALLOW_MMAP' not in client, 'a shared mapping may now be allowed: mmap writeback needs a case'
assert 'conn->want &= ~FUSE_CAP_WRITEBACK_CACHE;' in client
assert '    fi->direct_io = 1;\n' in client
assert 'fi->fh = row.ino;\n        fuse_fi_direct_io(fi);' in client, 'open() of a regular file'
assert 'fuse_fi_direct_io(fi);' in (root / 'src/client/efs_fuse/namespace.c').read_text(), 'create'
print('K547 C: every regular open and create is direct_io, no mapping is requested PASS (by source)')
