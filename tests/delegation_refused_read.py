"""K285/K287: readers and read-only opens beside a flush that is refused for room and later succeeds.

Included in K171's native and sanitizer gates. admission (efs_delegation_enter/leave), open_step, observe,
answer, quiesce and reconcile are production bodies, run by real threads; only the metadata RPCs and the flush
are stubs. The property: a read admitted from the mount's own bytes has left before the drain runs its flush, and
so before the rights are given back.

mutant=True drops the reader's count in `admitted`; the harness must then fail.
"""


def refused_read_source(root, mutant=False):
    d = (root / 'src/client/efs_fuse/delegation.c').read_text()
    client = (root / 'src/client/client_internal.h').read_text()

    def struct(text, name):
        a = text.index('struct ' + name + ' {')
        return text[a:text.index('\n};', a) + 3] + '\n'

    def part(start, end):
        a = d.index(start)
        return d[a:d.index(end, a)]

    def func(signature):
        a = d.index(signature)
        return d[a:d.index('\n}', a) + 2] + '\n'

    admission = part('static void wait_again(', 'static void stop_callbacks(')
    if mutant:
        for old, new in (('        f->admitted++;\n    }\n    pthread_mutex_unlock(&mu);\n    transition_release(f);',
                          '    }\n    pthread_mutex_unlock(&mu);\n    transition_release(f);'),
                         ('    f->admitted--;\n', '    if (f->admitted)\n        f->admitted--;\n')):
            assert admission.count(old) == 1, old
            admission = admission.replace(old, new)

    return r'''
#include "delegation_wait.h"
#include "efs/protocol.h"
#include "efs/metadata.h"
#include "efs_fuse/delegation.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
typedef void *fuse_req_t;
typedef uint64_t fuse_ino_t;
''' + struct(client, 'efs_unknown_report') + struct(client, 'efs_delegation_view') + struct(d, 'efs_file_delegation') + r'''
struct efs_file_handle { struct efs_file_delegation *delegation; };
struct fuse_file_info { struct efs_file_handle *handle; };
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi) { return fi->handle; }
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t open_ready = PTHREAD_COND_INITIALIZER, attr_ready = PTHREAD_COND_INITIALIZER;
static int open_started, attr_started, stopping;
#define DELEG_BUCKETS 257u
__attribute__((unused)) static uint64_t attr_wakes[DELEG_BUCKETS]; /* K301: no parked stat() in these cases */
__attribute__((unused)) static uint64_t surrenders[DELEG_BUCKETS];
static struct efs_file_delegation file;
uint64_t efs_net_deadline_ms(void) { return 0; }
static __thread uint64_t rpc_until;
static uint64_t efs_client_rpc_deadline_ms(void) { return rpc_until; }
static void efs_client_rpc_set_deadline_ms(uint64_t until) { rpc_until = until; }
static int efs_dcache_trace_on(void) { return 0; }
static int identity(struct efs_opid *id) { *id = (struct efs_opid){.client_uuid={1}, .session_epoch=7}; return EFS_OK; }
static int wb_lock_budget(pthread_mutex_t *m) { return pthread_mutex_lock(m) ? EFS_ERR_IO : EFS_OK; }
static uint64_t efs_client_last_report_sequence(void) { return 0; }
static int efs_client_session_usable(uint64_t age) { (void)age; return EFS_OK; }
static void efs_client_map_opened(efs_ino_t ino) { assert(ino == 4097); }
static void (*efs_client_recall_progress)(efs_ino_t); /* only the drain's thread, under transition */
static __thread const struct efs_unknown_report *efs_reclaimed_report;

/* The replicated state: a peer's recall of this mount's grant. */
static pthread_mutex_t model = PTHREAD_MUTEX_INITIALIZER;
static struct efs_delegation_view durable = {.phase=EFS_DELEG_RECALL, .owner=1, .grant=81, .revision=1};
static int efs_client_delegation_view(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                      struct efs_delegation_view *v)
{
    (void)ino; (void)gen; (void)id;
    pthread_mutex_lock(&model);
    *v = durable;
    pthread_mutex_unlock(&model);
    return EFS_OK;
}
enum { REFUSALS = 20 };
static int reading, flushes, surrendered, refused_reads, refused_opens, shared_reads;
static int efs_client_delegation_apply(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                       unsigned op, uint64_t expected, uint64_t detail)
{
    (void)ino; (void)gen; (void)id; (void)expected; (void)detail;
    if (op == EFS_DELEG_SURRENDER) {
        assert(!__atomic_load_n(&reading, __ATOMIC_SEQ_CST) && "rights given back beside a cached read");
        __atomic_store_n(&surrendered, 1, __ATOMIC_SEQ_CST);
        pthread_mutex_lock(&model);
        durable = (struct efs_delegation_view){.phase=EFS_DELEG_SHARED, .revision=durable.revision+1};
        pthread_mutex_unlock(&model);
        return EFS_OK;
    }
    assert(op == EFS_DELEG_ACCESS); /* a read that asks again after the rights are gone */
    return EFS_OK;
}
static int efs_append_flush_report(const char *why, efs_ino_t ino)
{
    (void)why; (void)ino;
    for (int i = 0; i < 20; ++i) {
        assert(!__atomic_load_n(&reading, __ATOMIC_SEQ_CST) && "flush runs beside a cached read");
        usleep(50);
    }
    return __atomic_add_fetch(&flushes, 1, __ATOMIC_SEQ_CST) <= REFUSALS ? EFS_ERR_QUOTA : EFS_OK;
}
static int efs_client_stat_refresh(efs_ino_t ino, struct efs_inode *row)
{ *row = (struct efs_inode){.ino=ino, .generation=3}; return EFS_OK; }
static int efs_client_delegation_report_quota(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                              uint64_t rev, const struct efs_inode *row)
{
    (void)ino; (void)gen; (void)id; (void)rev; (void)row;
    pthread_mutex_lock(&model);
    durable.has_quota_attrs = 1;
    durable.revision++;
    pthread_mutex_unlock(&model);
    return EFS_OK;
}
static struct efs_file_delegation *file_get(efs_ino_t ino, uint64_t gen)
{
    (void)ino; (void)gen;
    pthread_mutex_lock(&mu);
    file.references++;
    pthread_mutex_unlock(&mu);
    return &file;
}
static void file_put(struct efs_file_delegation *f)
{
    pthread_mutex_lock(&mu);
    assert(f->references > 1);
    f->references--;
    pthread_mutex_unlock(&mu);
}
static int schedule_callback(struct efs_file_delegation *f) { (void)f; return 0; } /* main is the callback */
''' + func('static void rearm(') + func('static void set_mode(') + part(
        'struct recall_progress {', '/* mu held. Each waiting OPEN') + func(
        'static inline void unlink_open_drain(') + part(
        '/* Bound a blocking lock or RPC', 'static void *drain_callbacks(') + admission + struct(
        d, 'pending_open') + part('enum { OPEN_WAIT', 'static void finish_pending_open(') + r'''
static void *reader(void *unused)
{
    (void)unused;
    struct efs_file_handle h = {&file};
    struct fuse_file_info fi = {&h};
    while (__atomic_load_n(&shared_reads, __ATOMIC_SEQ_CST) < 100) {
        struct efs_delegation_use use = {.reading = 1};
        assert(efs_delegation_enter(&fi, &use) == EFS_OK && use.file == &file);
        if (use.shared) {
            assert(__atomic_load_n(&surrendered, __ATOMIC_SEQ_CST));
            __atomic_add_fetch(&shared_reads, 1, __ATOMIC_SEQ_CST);
        } else {
            __atomic_add_fetch(&reading, 1, __ATOMIC_SEQ_CST);
            assert(!__atomic_load_n(&surrendered, __ATOMIC_SEQ_CST) && "a cached read after the rights are gone");
            if (__atomic_load_n(&flushes, __ATOMIC_SEQ_CST))
                __atomic_add_fetch(&refused_reads, 1, __ATOMIC_SEQ_CST);
            usleep(300);
            assert(!__atomic_load_n(&surrendered, __ATOMIC_SEQ_CST) && "a cached read after the rights are gone");
            __atomic_sub_fetch(&reading, 1, __ATOMIC_SEQ_CST);
        }
        efs_delegation_leave(&use);
        usleep(100);
    }
    return NULL;
}
static void *opener(void *unused)
{
    (void)unused;
    while (!__atomic_load_n(&surrendered, __ATOMIC_SEQ_CST)) {
        struct pending_open p = {.file = &file, .drain = {.read_only = 1}};
        assert(identity(&p.id) == EFS_OK);
        struct efs_wait_scope scope;
        struct efs_wait w;
        efs_wait_scope_enter(&scope, 0);
        efs_wait_begin(&w);
        int rc = open_step(&p, &w);
        efs_wait_end(&w, NULL);
        efs_wait_scope_leave(&scope);
        pthread_mutex_lock(&mu);
        assert(!p.drain.error && "a refused flush failed a read-only open");
        unlink_open_drain(&file, &p.drain);
        pthread_mutex_unlock(&mu);
        assert(rc == EFS_OK || rc == OPEN_WAIT);
        if (rc == EFS_OK && __atomic_load_n(&flushes, __ATOMIC_SEQ_CST))
            __atomic_add_fetch(&refused_opens, 1, __ATOMIC_SEQ_CST);
        usleep(200);
    }
    return NULL;
}
int main(void)
{
    file = (struct efs_file_delegation){.ino=4097, .gen=3, .grant=81, .handles=1, .references=1, .exclusive=1};
    assert(!pthread_mutex_init(&file.transition, NULL));
    efs_cv_init(&file.changed);
    pthread_t t[5];
    for (int i = 0; i < 4; ++i)
        assert(!pthread_create(&t[i], NULL, reader, NULL));
    assert(!pthread_create(&t[4], NULL, opener, NULL));
    usleep(2000);
    /* The recall's callback: it retries the drain until the flush gets room. Readers must not keep it out. */
    int rc;
    while ((rc = reconcile(&file, 0, 0)) == EFS_ERR_QUOTA)
        usleep(3000);
    assert(rc == EFS_OK);
    for (int i = 0; i < 5; ++i)
        assert(!pthread_join(t[i], NULL));
    assert(surrendered && flushes == REFUSALS + 1 && !file.admitted && file.references == 1);
    assert(!file.open_drains && !file.refused && !file.blocked && !file.exclusive);
    assert(refused_reads > REFUSALS && refused_opens);
    printf("refused flush: %d cached reads and %d read-only opens beside %d refusals\n",
           refused_reads, refused_opens, REFUSALS);
    return 0;
}
'''
