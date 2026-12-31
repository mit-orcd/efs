/* Deterministic real async fold/newer-flush overlap, then SIGKILL/reopen.
 * Link-wrap iterator scheduling only: no production fault hook or added sync.
 * The child verifies the warm view before dying; the parent verifies that
 * exactly that view survives cold open, including tombstones.
 * Ported from W123 9921b990b; the counter key stands in for its TIP row. */
#include "efs/kv_lsm.h"
#include "../src/kv/kv_lsm_internal.h"
#include "test_tmpdir.h"
#include <assert.h>
#include <signal.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/prctl.h>
#endif

static const uint8_t tipkey[]={0,2,EFS_KV_KIND_INODE};
static const uint8_t deadkey[]={0,2,EFS_KV_KIND_INODE,1};
static const uint8_t livekey[]={0,2,EFS_KV_KIND_INODE,2};
static const uint8_t fillerkey[]={0,2,EFS_KV_KIND_INODE,255};
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int entered,released;
static __thread int fold_owner;
int __real_kv_seg_iter_next(struct kv_seg_iter *,const uint8_t **,uint32_t *,const uint8_t **,uint32_t *,uint8_t *);
static void await(int *flag)
{
    struct timespec end;assert(!clock_gettime(CLOCK_REALTIME,&end));end.tv_sec+=15;
    while(!*flag)assert(!pthread_cond_timedwait(&cv,&gate,&end));
}
int __wrap_kv_seg_iter_next(struct kv_seg_iter *it,const uint8_t **k,uint32_t *kn,const uint8_t **v,uint32_t *vn,uint8_t *op)
{
    if(fold_owner) {
        assert(!pthread_mutex_lock(&gate));
        if(!entered){entered=1;assert(!pthread_cond_broadcast(&cv));await(&released);}
        assert(!pthread_mutex_unlock(&gate));
    }
    return __real_kv_seg_iter_next(it,k,kn,v,vn,op);
}
static void put_tip(struct efs_kv *kv,uint64_t n)
{
    uint8_t value[8];for(unsigned i=0;i<8;i++)value[7-i]=n>>(8*i);
    assert(!efs_kv_put(kv,tipkey,sizeof(tipkey),value,8));
}
static void expect(struct efs_kv *kv)
{
    uint8_t tipv[8];uint32_t n=8;uint64_t tip=0;
    assert(!efs_kv_get(kv,tipkey,sizeof(tipkey),tipv,&n)&&n==8);
    for(unsigned i=0;i<8;i++)tip=tip<<8|tipv[i];
    assert(tip==111);
    uint8_t value=0;n=1;
    assert(efs_kv_get(kv,deadkey,sizeof(deadkey),&value,&n)==EFS_ERR_NOT_FOUND);
    n=1;assert(!efs_kv_get(kv,livekey,sizeof(livekey),&value,&n)&&n==1&&value==9);
}
static void *fold(void *arg)
{
    struct kv_lsm *l=arg;fold_owner=1;
    lsm_lock(l);l->compact_busy=1;
    assert(!kv_compact_locked(l,1));
    l->compact_busy=0;pthread_cond_broadcast(&l->cv);lsm_unlock(l);
    return NULL;
}
static struct efs_kv_lsm_cfg cfg={.memtable_max=16<<20,.l0_max=64};
static void child(const char *dir,int ready)
{
    #ifdef __linux__
    assert(!prctl(PR_SET_PDEATHSIG,SIGKILL));
    #endif
    struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);assert(kv);
    struct kv_lsm *l=kv->ctx;
    /* Keep only our explicitly scheduled real compactor. */
    kv_compactor_stop(l);
    uint8_t *filler=calloc(1,1<<20),value=1;assert(filler);
    put_tip(kv,106);
    assert(!efs_kv_put(kv,fillerkey,sizeof(fillerkey),filler,1<<20));free(filler);
    assert(!efs_kv_put(kv,deadkey,sizeof(deadkey),&value,1));
    assert(!efs_kv_put(kv,livekey,sizeof(livekey),&value,1));
    assert(!efs_kv_lsm_flush(kv));assert(!efs_kv_lsm_compact(kv));
    put_tip(kv,107);assert(!efs_kv_del(kv,livekey,sizeof(livekey)));
    assert(!efs_kv_lsm_flush(kv));put_tip(kv,108);assert(!efs_kv_lsm_flush(kv));
    lsm_lock(l);assert(l->n_l0==2&&l->n_l1>0);l->cfg.l0_max=2;lsm_unlock(l);
    pthread_t thread;assert(!pthread_create(&thread,NULL,fold,l));
    assert(!pthread_mutex_lock(&gate));await(&entered);assert(!pthread_mutex_unlock(&gate));
    /* Fold inputs are fixed, but its output id is not allocated yet. */
    put_tip(kv,111);assert(!efs_kv_del(kv,deadkey,sizeof(deadkey)));value=9;
    assert(!efs_kv_put(kv,livekey,sizeof(livekey),&value,1));
    assert(!efs_kv_lsm_flush(kv));
    lsm_lock(l);uint64_t flush_id=l->l0[0].seq;lsm_unlock(l);
    assert(!pthread_mutex_lock(&gate));released=1;assert(!pthread_cond_broadcast(&cv));assert(!pthread_mutex_unlock(&gate));
    assert(!pthread_join(thread,NULL));
    lsm_lock(l);
    assert(l->n_l0==2&&l->l0[0].seq==flush_id&&l->l0[1].seq>flush_id);
    lsm_unlock(l);
    expect(kv);fprintf(stderr,"Warm TIP111 and tombstones verified before SIGKILL\n");
    assert(write(ready,"R",1)==1);close(ready);
    for(;;)pause(); /* Parent kills; no engine close, flush or destructor. */
}
static int scan(void *arg,const uint8_t *k,uint32_t kn,const uint8_t *v,uint32_t vn)
{
    unsigned *count=arg;
    if(kn==sizeof(tipkey)&&!memcmp(k,tipkey,kn))assert(vn==8&&v[7]==111);
    else if(kn==sizeof(livekey)&&!memcmp(k,livekey,kn))assert(vn==1&&v[0]==9);
    else {assert(kn==sizeof(fillerkey)&&!memcmp(k,fillerkey,kn)&&vn==(1<<20));}
    (*count)++;return 0;
}
/* A large older run must survive a background fold of three small
 * updates. The newest delete hides PUTs in both the retained L0 and L1. */
enum tier_trigger { TIER_DRAIN, TIER_FILES, TIER_BYTES, TIER_PROMOTE };
static void test_size_tier(enum tier_trigger trigger)
{
    char dir[EFS_TEST_PATH];
    efs_test_path(dir,sizeof(dir),"efs-fold-tier-XXXXXX");assert(efs_test_mkdtemp(dir));
    struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);assert(kv);
    struct kv_lsm *l=kv->ctx;
    kv_compactor_stop(l);
    uint8_t value=9, *fill=calloc(1,1u<<20);assert(fill);
    for (unsigned i=3;i<5;i++) {
        uint8_t k[]={0,(uint8_t)i,EFS_KV_KIND_INODE,1};
        assert(!efs_kv_put(kv,k,sizeof(k),fill,4096));
        assert(!efs_kv_lsm_flush(kv));assert(!efs_kv_lsm_compact(kv));
    }
    /* The L1 promotion threshold here is just over 1 MiB + 32 KiB. */
    for (unsigned i=0;i<132;i++) {
        uint8_t k[]={0,2,EFS_KV_KIND_INODE,200,(uint8_t)i};
        assert(!efs_kv_put(kv,k,sizeof(k),fill,65536));
    }
    assert(!efs_kv_put(kv,deadkey,sizeof(deadkey),&value,1));
    assert(!efs_kv_lsm_flush(kv));assert(!efs_kv_lsm_compact(kv));
    assert(!efs_kv_put(kv,fillerkey,sizeof(fillerkey),fill,1u<<20));free(fill);
    assert(!efs_kv_put(kv,deadkey,sizeof(deadkey),&value,1));
    assert(!efs_kv_lsm_flush(kv));
    uint64_t base=l->l0[0].seq;
    put_tip(kv,109);assert(!efs_kv_lsm_flush(kv));
    assert(!efs_kv_del(kv,deadkey,sizeof(deadkey)));
    put_tip(kv,110);assert(!efs_kv_lsm_flush(kv));
    assert(!efs_kv_put(kv,livekey,sizeof(livekey),&value,1));
    put_tip(kv,111);assert(!efs_kv_lsm_flush(kv));
    lsm_lock(l);
    assert(l->n_l0==4 && l->n_l1>0);
    l->cfg.l0_max=0;
    assert(!kv_compact_locked(l,1));
    assert(l->n_l0==2 && l->l0[1].seq==base);
    lsm_unlock(l);
    expect(kv);
    efs_kv_lsm_close(kv);
    kv=efs_kv_lsm_open(dir,&cfg);assert(kv);expect(kv);
    /* Bring the global count up to four without adding to the pair. */
    for (unsigned i=3;i<5;i++) {
        uint8_t k[]={0,(uint8_t)i,EFS_KV_KIND_INODE,2};
        assert(!efs_kv_put(kv,k,sizeof(k),&value,1));
    }
    assert(!efs_kv_lsm_flush(kv));
    l=kv->ctx;kv_compactor_stop(l);
    lsm_lock(l);l->cfg.l0_max=0;
    assert(l->n_l0==4 && kv_compact_locked(l,1)==EFS_ERR_BUSY);
    assert(l->n_l0==4 && !l->compact_idle);
    l->cfg.l0_max=cfg.l0_max;
    lsm_unlock(l);

    /* A second small update stays separate even with the global trigger
     * active. A 64 KiB addition crosses the L1 threshold, while still
     * small enough for deferral if the promotion check were bypassed. */
    uint8_t tailkey[]={0,2,EFS_KV_KIND_INODE,3};
    uint8_t tail[65536]={42}, readback[sizeof(tail)];
    uint32_t size=trigger==TIER_PROMOTE ? sizeof(tail) : 1;
    assert(!efs_kv_put(kv,tailkey,sizeof(tailkey),tail,size));
    assert(!efs_kv_lsm_flush(kv));
    lsm_lock(l);assert(l->n_l0==5);
    l->cfg.l0_max=trigger==TIER_FILES ? 4 : 0;
    if (trigger==TIER_BYTES) l->l0_cap_bytes=1;
    if (trigger==TIER_DRAIN) {
        assert(kv_compact_locked(l,1)==EFS_ERR_BUSY);
        assert(l->n_l0==5 && !l->compact_idle);
    } else {
        assert(!kv_compact_locked(l,1));
        assert(l->n_l0==(trigger==TIER_FILES ? 3 : 2));
    }
    l->cfg.l0_max=cfg.l0_max;
    lsm_unlock(l);
    expect(kv);efs_kv_lsm_close(kv);
    kv=efs_kv_lsm_open(dir,&cfg);assert(kv);expect(kv);
    if (trigger==TIER_DRAIN) {
        l=kv->ctx;lsm_lock(l);assert(l->n_l0==5);l->cfg.l0_max=0;lsm_unlock(l);
        assert(!efs_kv_lsm_quiesce(kv));
        lsm_lock(l);assert(l->n_l0==3);lsm_unlock(l);
    }
    uint32_t n=sizeof(readback);
    assert(!efs_kv_get(kv,tailkey,sizeof(tailkey),readback,&n));
    assert(n==size && !memcmp(tail,readback,size));
    if (trigger!=TIER_DRAIN) {efs_kv_lsm_close(kv);return;}
    /* Force the byte trigger. The full merge must include the old run
     * and L1 before dropping a marker. */
    l=kv->ctx;kv_compactor_stop(l);
    lsm_lock(l);l->l0_cap_bytes=1;
    assert(!kv_compact_locked(l,1));assert(l->n_l0==2);
    lsm_unlock(l);
    expect(kv);efs_kv_lsm_close(kv);
    kv=efs_kv_lsm_open(dir,&cfg);assert(kv);expect(kv);efs_kv_lsm_close(kv);
}

/* Four singletons hit the global count but cannot legally fold with
 * one another. A subsequent flush must invalidate that idle decision. */
static void test_drain(void)
{
    char dir[EFS_TEST_PATH];
    efs_test_path(dir,sizeof(dir),"efs-fold-drain-XXXXXX");assert(efs_test_mkdtemp(dir));
    struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);assert(kv);
    uint8_t fill[4096]={0}, value=1;
    for (unsigned i=1;i<=4;i++) {
        uint8_t k[]={0,(uint8_t)i,EFS_KV_KIND_INODE};
        assert(!efs_kv_put(kv,k,sizeof(k),fill,sizeof(fill)));
        assert(!efs_kv_lsm_flush(kv));assert(!efs_kv_lsm_compact(kv));
    }
    struct kv_lsm *l=kv->ctx;
    lsm_lock(l);l->cfg.l0_max=0;lsm_unlock(l);
    for (unsigned i=1;i<=4;i++) {
        uint8_t k[]={0,(uint8_t)i,EFS_KV_KIND_INODE,1};
        assert(!efs_kv_put(kv,k,sizeof(k),&value,1));
    }
    assert(!efs_kv_lsm_flush(kv));assert(!efs_kv_lsm_quiesce(kv));
    lsm_lock(l);assert(l->n_l0==4);lsm_unlock(l);
    put_tip(kv,123);
    assert(!efs_kv_lsm_flush(kv));assert(!efs_kv_lsm_quiesce(kv));
    lsm_lock(l);assert(l->n_l0==4);lsm_unlock(l);
    efs_kv_lsm_close(kv);
}

/* A streak ends at ties coming from either side of the heap. Check
 * every key after two newer runs replace and delete older rows. */
static void test_streaks(void)
{
    char dir[EFS_TEST_PATH];
    efs_test_path(dir,sizeof(dir),"efs-fold-streak-XXXXXX");assert(efs_test_mkdtemp(dir));
    struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);assert(kv);
    uint8_t key[]={0,2,EFS_KV_KIND_INODE,0,0};
    for (unsigned pass=0;pass<3;pass++) {
        for (unsigned i=0;i<4096;i++) {
            key[3]=(uint8_t)(i>>8);key[4]=(uint8_t)i;
            if (pass==1 && i%61!=0 && (i<1500 || i>=2600)) continue;
            if (pass==2 && i%103!=0) continue;
            uint8_t value=(uint8_t)(1+pass);
            if (pass==2) assert(!efs_kv_del(kv,key,sizeof(key)));
            else assert(!efs_kv_put(kv,key,sizeof(key),&value,1));
        }
        assert(!efs_kv_lsm_flush(kv));
    }
    assert(!efs_kv_lsm_compact(kv));
    efs_kv_lsm_close(kv);
    kv=efs_kv_lsm_open(dir,&cfg);assert(kv);
    for (unsigned i=0;i<4096;i++) {
        key[3]=(uint8_t)(i>>8);key[4]=(uint8_t)i;
        uint8_t v=0;uint32_t n=1;
        int rc=efs_kv_get(kv,key,sizeof(key),&v,&n);
        if (i%103==0) assert(rc==EFS_ERR_NOT_FOUND);
        else assert(!rc && n==1 && v==((i%61==0 || (i>=1500 && i<2600))?2:1));
    }
    efs_kv_lsm_close(kv);
}

int main(void)
{
    alarm(60);
    test_streaks();
    test_size_tier(TIER_DRAIN);
    test_size_tier(TIER_FILES);
    test_size_tier(TIER_BYTES);
    test_size_tier(TIER_PROMOTE);
    test_drain();
    char dir[EFS_TEST_PATH];
    efs_test_path(dir,sizeof(dir),"efs-fold-reopen-XXXXXX");assert(efs_test_mkdtemp(dir));
    int p[2];assert(!pipe(p));pid_t pid=fork();assert(pid>=0);
    if(!pid){close(p[0]);child(dir,p[1]);_exit(1);}
    close(p[1]);char ready;assert(read(p[0],&ready,1)==1&&ready=='R');close(p[0]);
    assert(!kill(pid,SIGKILL));int status;assert(waitpid(pid,&status,0)==pid&&WIFSIGNALED(status)&&WTERMSIG(status)==SIGKILL);
    for(unsigned i=0;i<3;i++) {
        struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);assert(kv);expect(kv);
        unsigned count=0;assert(!efs_kv_scan(kv,scan,&count)&&count==3);
        int rc=efs_kv_lsm_compact(kv);assert(rc==EFS_OK||rc==EFS_ERR_BUSY);
        efs_kv_lsm_close(kv);
    }
    puts("KV async fold SIGKILL/reopen PASS: real manifest, warm/cold TIP and tombstones");
}
