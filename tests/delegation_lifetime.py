"""Actual delegation ownership across a read reply and concurrent RELEASE.

Included in K171's native and sanitizer gates. RPC and FUSE reply boundaries
are controlled; admission, local metadata admission/end, detach, table refs
and the ll_read wrapper are production bodies.
"""
from pathlib import Path
import os
import subprocess
import tempfile
from sanitize_env import cflags, timeout, wrap


def lifetime_source(root):
    d = Path(os.environ.get('EFS_DELEGATION_LIFETIME_SOURCE',
                            root / 'src/client/efs_fuse/delegation.c')).read_text()
    client = (root / 'src/client/client_internal.h').read_text()
    ll = (root / 'src/client/efs_fuse/ll_run.c').read_text()
    attr = (root / 'src/client/efs_fuse/attr_wait.h').read_text()

    def struct(text, name):
        a = text.index('struct ' + name + ' {')
        return text[a:text.index('\n};', a) + 3] + '\n'

    def func(text, signature):
        a = text.index(signature)
        return text[a:text.index('\n}', a) + 2] + '\n'

    return r'''
#include "delegation_wait.h"
#include "efs/protocol.h"
#include "efs_fuse/delegation.h"
#include <assert.h>
#include <sched.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
typedef void *fuse_req_t;
typedef uint64_t fuse_ino_t;
''' + struct(client, 'efs_unknown_report') + struct(client, 'efs_delegation_view') + struct(d, 'efs_file_delegation') + struct(d, 'barrier_cleanup') + struct(d, 'pending_attr') + struct(attr, 'attr_call') + r'''
#define DELEG_BUCKETS 257u
static struct efs_file_delegation *files[DELEG_BUCKETS];
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t work = PTHREAD_COND_INITIALIZER;
static unsigned live, replies, closes;
static struct attr_call *attr_call;
static struct pending_attr *resuming_attr;
static fuse_req_t t_req;static uint64_t ll_t0;
static __thread int (*efs_client_read_killed)(void);static int ll_read_killed(void){return 0;} /* K559 */
static uint64_t stats_now_ms(void){return 0;}
static __thread efs_ino_t efs_client_strict_ino;
static __thread int efs_client_read_right;
static __thread uint64_t efs_client_read_began;
struct efs_read_seq { int unused; };
static void efs_read_seq_request(struct efs_read_seq *q) { (void)q; }
struct efs_file_handle { struct efs_file_delegation *delegation; struct efs_read_seq seq; };
struct fuse_file_info { struct efs_file_handle *handle; };
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi)
{ return fi ? fi->handle : NULL; }
uint64_t efs_net_deadline_ms(void) { return 0; }
static uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
static void efs_client_rpc_set_deadline_ms(uint64_t t) { (void)t; assert(0); }
static uint64_t ll_data_deadline_begin(void) { return 0; }
static void ll_data_deadline_restore(uint64_t *previous) { (void)previous; }
static int reconcile_error, stuck, reconciles;
/* K287: only a reader beside a refused flush takes these; no case here drains with QUOTA. */
static int wb_lock_budget(pthread_mutex_t *m) { assert(!pthread_mutex_lock(m)); return EFS_OK; }
static void transition_release(struct efs_file_delegation *f) { assert(!pthread_mutex_unlock(&f->transition)); }
static uint64_t attr_wakes[DELEG_BUCKETS];
static void wake_attrs(efs_ino_t ino) { (void)ino; } /* K301: nothing is parked in these cases */
static uint64_t inherited_ms;
enum { CLOSE_DESCRIPTION=2, METADATA_WAIT=1, METADATA_RECHECK=2, METADATA_LOCAL=3, METADATA_AFRESH=4 };
enum { OPEN_CACHE=2, CACHE_AFTER_USES=3 };
static int reconcile(struct efs_file_delegation *f, int opening, int closing)
{
    if (stuck) {
        /* stuck 1: 120 ms of the request go by with no progress and it leaves admission closed; 2: progress at the end. */
        struct efs_wait_scope scope;
        struct efs_wait w;
        efs_wait_scope_enter(&scope, 0);
        efs_wait_begin(&w);
        if (reconciles++)
            inherited_ms = efs_wait_now_ms() - w.from_ms;
        else {
            assert(opening && f->asking==1); /* a stat beside this ask reads locally (K236) */
            usleep(120000);
            f->blocked = 1;
            if (stuck == 2)
                efs_wait_operation_moved(efs_wait_now_ms());
        }
        int again = reconciles > 1;
        efs_wait_end(&w, NULL);
        efs_wait_scope_leave(&scope);
        return again ? EFS_ERR_NO_QUORUM : EFS_OK;
    }
    assert(!opening);
    if (!closing) {
        assert(f->blocked && reconcile_error);
        return reconcile_error;
    }
    assert(closing==CLOSE_DESCRIPTION && !f->handles);
    /* Successful remote surrender doesn't own the local admitted token. */
    f->retain=f->exclusive=0;
    ++closes;
    return EFS_OK;
}
/* Every remote metadata path is forbidden in these local admission cases. */
static int identity(struct efs_opid *id) { (void)id; assert(0); return EFS_ERR_IO; }
static int efs_client_session_admit(unsigned g, const struct efs_opid *id)
{ (void)g; (void)id; assert(0); return EFS_ERR_IO; }
static int admit_reading(unsigned g, const struct efs_opid *id) { return efs_client_session_admit(g, id); }
static void abandon_attr(struct pending_attr *p) { (void)p; assert(0); }
static void *efs_buf_metadata_alloc(size_t n) { (void)n; assert(0); return NULL; }
static void efs_buf_metadata_free(void *p, size_t n) { (void)p; (void)n; assert(0); }
static int start_callbacks(void) { assert(0); return 0; }
static uint64_t recall_deadline(struct efs_wait *w) { (void)w; assert(0); return 0; }
static int metadata_step(struct efs_metadata_barrier *b, int reading, struct recall_wait *s,
                         struct efs_wait *w, uint64_t *last)
{ (void)b; (void)reading; (void)s; (void)w; (void)last; assert(0); return EFS_ERR_IO; }
static int virt_kind(fuse_ino_t ino) { (void)ino; return 0; }
/* D92: what the two session questions answer. */
static int fenced_now, usable_rc, usable_asks, expect_err;
static int efs_client_session_fenced(void) { return fenced_now; }
static int efs_client_session_usable(uint64_t age) { (void)age; ++usable_asks; return usable_rc; }
static int park_attr(struct efs_metadata_barrier *b, uint64_t wakes,
                     const struct recall_wait *s, const struct efs_wait *w, uint64_t last)
{ (void)b; (void)wakes; (void)s; (void)w; (void)last; assert(0); return EFS_ERR_IO; }
static int efs_client_delegation_view(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                     struct efs_delegation_view *v)
{ (void)ino; (void)gen; (void)id; (void)v; assert(0); return EFS_ERR_IO; }
static int observable_view(const struct efs_delegation_view *v) { (void)v; assert(0); return 0; }
/* K298: what the cancel at a barrier's end answers, and what was left to the cleaner. */
static int cancel_rc;
static struct barrier_cleanup *queued;
static int cancel_barrier(const struct barrier_cleanup *c, uint64_t until)
{ (void)c; (void)until; assert(cancel_rc); return cancel_rc; }
static void cleanup_add(struct barrier_cleanup *c) { assert(!queued); queued=c; }
''' + ''.join(func(d, s) for s in [
        'static struct efs_file_delegation *file_get(', 'static void file_put(', 'static void rearm(', 'static void wait_again(',
        'int efs_delegation_detach(', 'static int admit_refused_reader(', 'int efs_delegation_enter(',
        'void efs_delegation_leave(', 'static int local_usable(', 'static int local_take(', 'int efs_metadata_begin(', 'int efs_metadata_end(',
        'static int ask_in_flight(', 'int efs_delegation_write_begin(', 'void efs_delegation_write_end(']) + r'''
static struct efs_file_delegation *gated;
static int in_shared, in_cached;
static void *gated_writer(void *arg)
{
    for (int i=0;i<4000;++i) {
        struct efs_delegation_use u={.file=gated,.shared=((long)arg+i)%4==0};
        assert(efs_delegation_write_begin(&u)==EFS_OK && u.writing);
        if (u.shared) {
            assert(__atomic_add_fetch(&in_shared,1,__ATOMIC_SEQ_CST)==1 && "two shared writes of one file at once");
            assert(!__atomic_load_n(&in_cached,__ATOMIC_SEQ_CST) && "a shared write beside a cached one");
        } else {
            __atomic_add_fetch(&in_cached,1,__ATOMIC_SEQ_CST);
            assert(!__atomic_load_n(&in_shared,__ATOMIC_SEQ_CST) && "a cached write beside a shared one");
        }
        sched_yield();
        __atomic_sub_fetch(u.shared?&in_shared:&in_cached,1,__ATOMIC_SEQ_CST);
        efs_delegation_write_end(&u);
        efs_delegation_write_end(&u); /* once only */
    }
    return NULL;
}
static void *release_after_reply(void *arg)
{
    struct fuse_file_info *fi=arg;
    assert(efs_delegation_detach(fi)==EFS_OK);
    assert(!fi->handle->delegation);
    free(fi->handle);
    fi->handle=NULL;
    return NULL;
}
static void ll_read_body(fuse_req_t req, fuse_ino_t ino, size_t size, off_t off,
                         struct fuse_file_info *fi)
{
    assert(req && ino==4097 && size==4096 && !off && efs_client_strict_ino==ino);
    /* The FUSE reply is the kernel's permission to dispatch RELEASE. Join
     * it here so the original ll_read still has to leave after last close. */
    ++replies;
    pthread_t releaser;
    assert(!pthread_create(&releaser,NULL,release_after_reply,fi));
    assert(!pthread_join(releaser,NULL));
    assert(live==1 && "RELEASE freed an admitted read before leave");
    assert(files[ino%DELEG_BUCKETS]->admitted==1);
}
static int efs_rc_to_errno(int rc) { return rc; }
static void fuse_reply_err(fuse_req_t req, int error)
{ (void)req; assert(expect_err && error==expect_err); expect_err=0; }
''' + func(ll, 'void ll_read(') + r'''
static void description(struct fuse_file_info *fi, int exclusive)
{
    fi->handle=calloc(1,sizeof(*fi->handle));
    assert(fi->handle);
    struct efs_file_delegation *f=file_get(4097,3);
    assert(f);
    f->handles=1;
    f->exclusive=exclusive;
    fi->handle->delegation=f;
}
int main(void)
{
    struct fuse_file_info fi={0};
    description(&fi,0);
    ll_read(&fi,4097,4096,0,&fi);
    assert(replies==1 && closes==1 && !live && !fi.handle);

    /* D92: rights are used only while the session is usable, and a refusal gives the admission back. A shared file
     * asks nothing. A mount that knows it is fenced answers read() EIO before it looks at the file. */
    description(&fi,1);
    {
        struct efs_delegation_use use={0};
        struct efs_metadata_barrier b={0};
        struct efs_inode row={.ino=4097,.generation=3,.mode=S_IFREG|0600};
        for (int n=0;n<2;++n) {
            usable_rc=n?EFS_ERR_NO_QUORUM:EFS_ERR_FENCED;
            assert(efs_delegation_enter(&fi,&use)==usable_rc && !use.file);
            assert(efs_metadata_begin(&b,&row,1)==usable_rc && !b.local.file);
            assert(!fi.handle->delegation->admitted);
        }
        assert(usable_asks==4);
        usable_rc=EFS_OK;
        assert(efs_delegation_enter(&fi,&use)==EFS_OK && use.file && !use.shared && usable_asks==5);
        efs_delegation_leave(&use);
        fi.handle->delegation->exclusive=0;
        assert(efs_delegation_enter(&fi,&use)==EFS_OK && use.shared && usable_asks==5);
        efs_delegation_leave(&use);
        fenced_now=1; expect_err=-EFS_ERR_FENCED;
        ll_read(&fi,4097,4096,0,&fi);
        assert(!expect_err && replies==1 && !fi.handle->delegation->admitted);
        fenced_now=0;
    }
    release_after_reply(&fi);
    assert(!live);

    /* Local GETATTR already owns a reference: END must consume it exactly
     * once, including when the description or another admission outlives it. */
    for (int close_first=0;close_first<2;++close_first) {
        description(&fi,1);
        struct efs_metadata_barrier b={0};
        struct efs_inode row={.ino=4097,.generation=3,.mode=S_IFREG|0600};
        assert(efs_metadata_begin(&b,&row,1)==EFS_OK && b.local.file);
        if (close_first) release_after_reply(&fi);
        assert(live==1);
        assert(efs_metadata_end(&b)==EFS_OK && !b.local.file);
        assert(efs_metadata_end(&b)==EFS_OK);
        if (!close_first) release_after_reply(&fi);
        assert(!live);
    }

    /* K298: a barrier whose cancel is refused mid-election goes to the cleaner, and the call it wrapped keeps its
     * own verdict: ftruncate() had committed and returned EBUSY. A fenced mount still says so. */
    {
        const int refused[]={EFS_ERR_BUSY,EFS_ERR_NOT_PRIMARY,EFS_ERR_NO_QUORUM,EFS_ERR_NET,EFS_ERR_FENCED};
        for (int n=0;n<5;++n) {
            struct barrier_cleanup c={.issued=1};
            struct efs_metadata_barrier b={.cleanup=&c};
            cancel_rc=refused[n]; queued=NULL;
            assert(efs_metadata_end(&b)==(refused[n]==EFS_ERR_FENCED?EFS_ERR_FENCED:EFS_OK));
            assert(queued==&c && !b.cleanup);
        }
    }

    /* K236: what a stat that sees this mount's own EXCLUSIVE grant does: wait for an ask in flight (1), read the
     * local exclusive file (2), or recall a grant that is blocked or not exclusive here (0). */
    description(&fi,1);
    assert(ask_in_flight(4097,3)==2);
    fi.handle->delegation->blocked=1;
    assert(ask_in_flight(4097,3)==0);
    fi.handle->delegation->blocked=0;
    fi.handle->delegation->exclusive=0;
    assert(ask_in_flight(4097,3)==0);
    fi.handle->delegation->asking=1;
    assert(ask_in_flight(4097,3)==1 && ask_in_flight(4097,4)==0);
    fi.handle->delegation->asking=0;
    release_after_reply(&fi);
    assert(!live);

    /* Two admitted syscalls retain independent ownership after last close. */
    description(&fi,0);
    struct efs_delegation_use a={0}, b={0};
    assert(efs_delegation_enter(&fi,&a)==EFS_OK && a.shared);
    assert(efs_delegation_enter(&fi,&b)==EFS_OK && b.shared);
    release_after_reply(&fi);
    efs_delegation_leave(&a);
    assert(!a.file && live==1 && b.file->admitted==1);
    efs_delegation_leave(&a);
    efs_delegation_leave(&b);
    assert(!b.file && !live);

    /* K236: a shared-mode write() runs alone among the writes of its file; cached ones run beside each other. */
    description(&fi,0);
    gated=fi.handle->delegation;
    /* One thread holds two cached writes of the file at once: a gate that let one in would not return the second. */
    struct efs_delegation_use c1={.file=gated}, c2={.file=gated};
    assert(efs_delegation_write_begin(&c1)==EFS_OK && c1.writing);
    assert(efs_delegation_write_begin(&c2)==EFS_OK && c2.writing);
    assert(gated->cached_writes==2 && !gated->shared_write);
    efs_delegation_write_end(&c1);
    efs_delegation_write_end(&c2);
    pthread_t writers[4];
    for (long i=0;i<4;++i) assert(!pthread_create(&writers[i],NULL,gated_writer,(void *)i));
    for (int i=0;i<4;++i) assert(!pthread_join(writers[i],NULL));
    assert(!gated->shared_write && !gated->cached_writes);
    struct efs_delegation_use none={0};
    assert(efs_delegation_write_begin(&none)==EFS_OK && !none.writing);
    efs_delegation_write_end(&none);
    release_after_reply(&fi);
    assert(!live);

    /* A failed admission and a non-file request acquire no token. */
    description(&fi,0);
    fi.handle->delegation->blocked=1;
    reconcile_error=EFS_ERR_FENCED;
    assert(efs_delegation_enter(&fi,&a)==EFS_ERR_FENCED && !a.file);
    efs_delegation_leave(&a);
    assert(fi.handle->delegation->references==1 && !fi.handle->delegation->admitted);
    /* The wait after a request starts where the request last saw progress (D64): one budget, not one each. */
    for (stuck=1;stuck<=2;++stuck) {
        fi.handle->delegation->blocked=reconciles=0;
        fi.handle->delegation->lost=0;
        fi.handle->delegation->uses=CACHE_AFTER_USES-1;
        assert(efs_delegation_enter(&fi,&a)==EFS_ERR_NO_QUORUM && !a.file && reconciles==2);
        assert(!fi.handle->delegation->asking); /* every exit of the ask clears it */
        assert(stuck==1 ? inherited_ms>=120 : inherited_ms<100);
    }
    stuck=0;
    release_after_reply(&fi);
    assert(efs_delegation_enter(NULL,&a)==EFS_OK && !a.file);
    efs_delegation_leave(&a);
    assert(!live);
    return 0;
}
'''


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='efs-delegation-life-') as name:
        path = Path(name) / 'lifetime.c'
        path.write_text(lifetime_source(root))
        exe = path.with_suffix('')
        subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wextra', '-Werror',
                        *cflags(), f'-I{root}/include', f'-I{root}/src/client', str(path),
                        str(root / 'src/client/progress.c'), '-o', str(exe)], check=True)
        subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(10))
    print('delegation lifetime: reply/RELEASE, metadata, multiple uses, refusal, write gate PASS')
