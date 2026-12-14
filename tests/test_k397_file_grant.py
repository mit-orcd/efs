#!/usr/bin/env python3
"""K397 part 1b: while a create's rights are untold to the other group (mirror_due), file_grant never returns a
grant it could not confirm. A failed query is retried only inside one budget; when that ends with nothing moved, or
the failure is not one to retry, the admission fails.

file_grant and its helpers are the production bodies over the real progress.c with a stopped clock. The member's
answer while the row is mirror_pending is BUSY (src/server/raft_host.c, host_delegation_view); the line is checked
below, so the stub cannot drift from it. EFS_FILE_GRANT_SOURCE selects another delegation.c (the old one fails)."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('EFS_FILE_GRANT_SOURCE', root / 'src/client/efs_fuse/delegation.c')).read_text()
member = (root / 'src/server/raft_host.c').read_text()
assert 'return state->mirror_pending ? EFS_ERR_BUSY : EFS_OK;' in member, 'the member no longer answers BUSY'


def func(signature):
    a = src.index(signature)
    return src[a:src.index('\n}', a) + 2] + '\n'


old = 'static uint64_t file_grant(' in src
code = r'''
#include "client_internal.h"
#include "progress.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#define EFS_FAULTS 0
#define DELEG_BUCKETS 257u
struct efs_file_delegation {
    struct efs_file_delegation *next;
    efs_ino_t ino; uint64_t gen, grant; unsigned references; int mirror_due; struct efs_cv changed;
};
static struct efs_file_delegation *files[DELEG_BUCKETS], file;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
struct efs_client g_client;
static uint64_t fake_now = 1000, deadline;
uint64_t efs_wait_now_ms(void) { return fake_now; }
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *m, uint64_t until_ms)
{ (void)cv; (void)m; assert(until_ms); if (until_ms > fake_now) fake_now = until_ms; return ETIMEDOUT; }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
uint64_t efs_net_deadline_ms(void) { return deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
static int identity(struct efs_opid *id) { memset(id, 0, sizeof(*id)); return EFS_OK; }
static void file_put(struct efs_file_delegation *f) { f->references--; }
static int answer_rc, refuse_first; /* BUSY/NET/NOT_PRIMARY for this many queries (0: every one) */
static unsigned queries;
int efs_client_delegation_view(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                      struct efs_delegation_view *v)
{
    (void)ino; (void)gen; (void)id; (void)v;
    queries++; fake_now += 100;
    return refuse_first && queries > (unsigned)refuse_first ? EFS_OK : answer_rc;
}
''' + func('static uint64_t recall_deadline(') + func('static int election_in_progress(') + \
    func('static int recall_view(') + func('static uint64_t file_grant(' if old else 'static int file_grant(') + \
    ('static int ask(uint64_t *g) { *g = file_grant(8193, 1); return EFS_OK; }\n' if old else
     'static int ask(uint64_t *g) { return file_grant(8193, 1, g); }\n') + r'''
static void create(void)
{
    file = (struct efs_file_delegation){ .ino = 8193, .gen = 1, .grant = 1, .mirror_due = 1 };
    efs_cv_init(&file.changed);
    files[file.ino % DELEG_BUCKETS] = &file;
    queries = 0; refuse_first = 0;
}
int main(void)
{
    static const struct { int rc; const char *name; int retried; } fail[] = {
        { EFS_ERR_BUSY, "mirror_pending BUSY", 1 }, { EFS_ERR_NET, "connection lost", 1 },
        { EFS_ERR_NOT_PRIMARY, "not primary", 1 }, { EFS_ERR_PROTO, "bad reply", 0 } };
    for (unsigned i = 0; i < sizeof(fail) / sizeof(fail[0]); i++) {
        struct efs_wait_scope call;
        efs_wait_scope_enter(&call, 0); /* the fsync()'s own scope */
        create(); answer_rc = fail[i].rc;
        uint64_t from = fake_now, grant = 99;
        int rc = ask(&grant);
        if (rc == EFS_OK) {
            printf("%s: admitted under unconfirmed grant %llu after %llu ms (%u queries)\n", fail[i].name,
                   (unsigned long long)grant, (unsigned long long)(fake_now - from), queries);
            return 1;
        }
        assert(rc == EFS_ERR_BUSY && file.mirror_due && !file.references);
        if (fail[i].retried) {
            assert(fake_now - from >= EFS_WAIT_B_MS && fake_now - from <= EFS_WAIT_B_MS + 100 && queries > 1);
            /* The same call asks again with nothing moved: one query, no new budget. */
            from = fake_now; queries = 0;
            assert(ask(&grant) != EFS_OK && queries == 1 && fake_now - from <= 100);
        } else
            assert(queries == 1 && fake_now - from == 100);
        efs_wait_scope_leave(&call);
    }
    /* A removed file keeps its own answer. */
    create(); answer_rc = EFS_ERR_NOT_FOUND;
    uint64_t none = 0;
    assert(ask(&none) == EFS_ERR_NOT_FOUND && queries == 1);
    /* Told after a few refusals: confirmed, and not asked about again. */
    struct efs_wait_scope call;
    efs_wait_scope_enter(&call, 0);
    create(); answer_rc = EFS_ERR_BUSY; refuse_first = 3;
    uint64_t grant = 0;
    assert(ask(&grant) == EFS_OK && grant == 1 && !file.mirror_due && queries == 4);
    assert(ask(&grant) == EFS_OK && grant == 1 && queries == 4);
    efs_wait_scope_leave(&call);
    puts("K397 file_grant: an unconfirmed create grant is never returned; one budget per call PASS");
    return 0;
}
'''
sources = [str(root / f) for f in ('src/client/progress.c', 'src/client/stop_phase.c')]
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-I' + str(root / 'include'),
         '-I' + str(root / 'src/client'), '-I' + str(root / 'deps/blake3'), '-DEFS_WAIT_B_MS=1000u',
         '-DEFS_WAIT_HOOKS', '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k397-grant-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'test')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags + [str(p)] + sources +
                   [gc, '-pthread', '-o', exe], check=True)
    sys.exit(subprocess.run(wrap() + [exe], timeout=30).returncode)
