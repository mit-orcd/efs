/* Exact-image mtime fencing, publication races, and durable decision recovery. */
#include "efs/meta_apply.h"
#include "efs/dir_layout.h"
#include "efs/kv_key.h"
#include "efs/session.h"
#include "efs/kv_lsm.h"
#include "efs/raft.h"
#include <assert.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include "test_tmpdir.h"
static int decision(void *ctx,const struct efs_txid *t,uint32_t sh,int *d)
{ return efs_txn_decision_get(ctx,sh,t,d); }
static int prepare(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                   const struct efs_meta_mtime_image *q)
{
    return efs_txn_prepare_excl_value(ctx,t,p,q->key,q->klen,q->expected,q->expected_len,
                                     EFS_TXN_PUT,q->value,q->new_len);
}
static int decide(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{ return efs_txn_decide(ctx,efs_txn_coordinator(t,p),t,d); }
static int resolve(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{
    for(unsigned i=0;i<p->n;++i) {
        int rc=efs_txn_resolve(ctx,t,p->shard[i],d); if(rc!=EFS_OK)return rc;
    }
    return EFS_OK;
}
static const struct efs_meta_mtime_ops ops={prepare,decide,resolve};
static int lost_decision(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{
    assert(decide(ctx,t,p,d)==EFS_OK);
    return EFS_ERR_IO; /* durable decision, lost acknowledgement */
}

/* K218: identified utimens() calls of one session on files of one inode shard, prepared as host_mtime_prepare does. */
enum { RUN, HOLD_UNDECIDED, HOLD_COMMITTED };
struct held { struct efs_kv *kv; int hold; unsigned prepared; struct efs_txid t; struct efs_txn_parts parts;
              void (*inside)(void *); void *peer; };
static int ident_prepare(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                         const struct efs_meta_mtime_image *q)
{
    struct held *h=ctx;
    if(h->inside){void (*run)(void *)=h->inside;h->inside=NULL;run(h->peer);} /* before this call's first PREPARE */
    h->prepared++;h->t=*t;h->parts=*p;
    if(q->reduce)return efs_txn_apply_prepare(h->kv,EFS_TXN_REDUCE_OPID_ONCE,t,p,q->key,q->klen,q->value,q->new_len);
    uint8_t pay[9+2*EFS_OPID_VAL_MAX];uint32_t n;
    if(q->expected_len==q->new_len && !memcmp(q->expected,q->value,q->new_len)) { /* K132: the session row */
        pay[0]=pay[1]=pay[2]=0;pay[3]=(uint8_t)q->expected_len;memcpy(pay+4,q->expected,q->expected_len);
        return efs_txn_apply_prepare(h->kv,EFS_TXN_GUARD_VALUE_ONCE,t,p,q->key,q->klen,pay,4+q->expected_len);
    }
    assert(efs_txn_encode_excl_value(pay,sizeof(pay),&n,q->expected,q->expected_len,EFS_TXN_PUT,q->value,q->new_len)==EFS_OK);
    return efs_txn_apply_prepare(h->kv,EFS_TXN_EXCL_VALUE_ONCE,t,p,q->key,q->klen,pay,n);
}
static int ident_decide(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{
    struct held *h=ctx;
    if(d==EFS_TXN_COMMIT && h->hold==HOLD_UNDECIDED)return EFS_ERR_IO;
    return decide(h->kv,t,p,d);
}
static int ident_resolve(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{
    struct held *h=ctx;
    if(d==EFS_TXN_COMMIT && h->hold==HOLD_COMMITTED)return EFS_ERR_IO;
    return resolve(h->kv,t,p,d);
}
static const struct efs_meta_mtime_ops ident_ops={ident_prepare,ident_decide,ident_resolve};
static struct efs_opid_req identity(uint64_t seq,uint64_t ack)
{
    struct efs_opid_req q={.id={.client_uuid={1},.session_epoch=1,.seq=seq},.ack=ack};return q;
}
/* Capture on the real KV, execute on `view` (the same KV, or the racing wrapper). */
static int utimens_as(struct held *h,struct efs_kv *view,efs_ino_t ino,uint64_t seq,uint64_t ack,int hold)
{
    static unsigned id=20;
    struct efs_meta_mtime_plan *plan=malloc(sizeof(*plan));assert(plan);
    assert(efs_meta_capture_mtime(h->kv,ino,600,EFS_META_SET_MTIME,1000+seq,0,decision,h->kv,plan)==EFS_OK);
    struct efs_txid t={{0}};id++;t.bytes[0]=(uint8_t)id;t.bytes[1]=(uint8_t)(id>>8);
    struct efs_opid_req q=identity(seq,ack);h->hold=hold;h->prepared=0;
    int rc=efs_meta_execute_mtime_identified(view,plan,&q,&t,&ident_ops,h);
    free(plan);return rc;
}
static void finish(struct held *h,const struct efs_txid *t,const struct efs_txn_parts *p)
{
    assert(decide(h->kv,t,p,EFS_TXN_COMMIT)==EFS_OK && resolve(h->kv,t,p,EFS_TXN_COMMIT)==EFS_OK);
}
static int recorded(struct efs_kv *kv,uint64_t seq)
{
    struct efs_opid_req q=identity(seq,0);struct efs_opid_reply r={0};
    return efs_meta_apply_opid_probe(kv,1,&q.id,&r)==1 && r.rc==EFS_OK && r.ino;
}
/* A KV that resolves the held transaction right after the first read of the receipt window (row or intent). */
struct racing { struct efs_kv *kv; struct held *a; struct efs_txid t; struct efs_txn_parts parts;
                uint8_t row[EFS_KV_KEY_MAX],intent[EFS_KV_KEY_MAX]; uint32_t rn,in; int fired; };
static int racing_get(void *ctx,const uint8_t *k,uint32_t n,uint8_t *v,uint32_t *vn)
{
    struct racing *r=ctx;int rc=r->kv->ops->get(r->kv->ctx,k,n,v,vn);
    if(!r->fired && ((n==r->rn && !memcmp(k,r->row,n)) || (n==r->in && !memcmp(k,r->intent,n)))) {
        r->fired=1;assert(resolve(r->a->kv,&r->t,&r->parts,EFS_TXN_COMMIT)==EFS_OK);
    }
    return rc;
}
static int racing_scan(void *ctx,const uint8_t *p,uint32_t n,
    int (*cb)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t),void *u)
{ struct racing *r=ctx;return r->kv->ops->scan_prefix(r->kv->ctx,p,n,cb,u); }
/* A second copy of a request, started after the first passed the pending check and the probe. */
struct copy { struct held a; efs_ino_t ino; uint64_t seq, ack; int hold, rc; };
static void other_copy(void *ctx)
{
    struct copy *c=ctx;c->rc=utimens_as(&c->a,c->a.kv,c->ino,c->seq,c->ack,c->hold);
}
/* Only the inode row's exact image, whose mtime_gen only rises, refuses the later PREPAREs: the second receipt record
 * alone is accepted. */
static void two_copies(struct efs_kv *kv,efs_ino_t ino,uint64_t seq)
{
    uint32_t sh=efs_kv_inode_shard(ino);uint8_t uuid[EFS_OPID_UUID_LEN]={1},key[EFS_KV_KEY_MAX];uint32_t kn=0;
    assert(efs_session_establish(kv,sh,uuid,1)==EFS_OK && efs_kv_key_opid(sh,uuid,1,key,&kn)==EFS_OK);
    for(int hold=RUN;hold<=HOLD_COMMITTED;hold++,seq++) {
        struct efs_meta_row before,after;assert(efs_meta_apply_get_inode(kv,ino,&before)==EFS_OK);
        struct copy c={.a={.kv=kv},.ino=ino,.seq=seq,.ack=seq-1,.hold=hold};
        struct held b={.kv=kv,.inside=other_copy,.peer=&c};
        int rc=utimens_as(&b,kv,ino,seq,seq-1,RUN);
        assert(c.rc==(hold==RUN?EFS_OK:EFS_ERR_IO));
        assert(rc==(hold==RUN?EFS_ERR_STALE:EFS_ERR_BUSY) && b.prepared==3); /* owner, receipt, refused inode */
        if(hold==HOLD_UNDECIDED)assert(decide(kv,&c.a.t,&c.a.parts,EFS_TXN_COMMIT)==EFS_OK);
        if(hold!=RUN)assert(resolve(kv,&c.a.t,&c.a.parts,EFS_TXN_COMMIT)==EFS_OK);
        assert(efs_meta_apply_get_inode(kv,ino,&after)==EFS_OK && after.mtime_gen==before.mtime_gen+1);
        struct efs_opid_req q=identity(seq,0);struct efs_opid_reply r={0};
        assert(efs_txn_opid_busy(kv,key,kn,seq)==EFS_OK && efs_meta_apply_opid_probe(kv,sh,&q.id,&r)==1 && r.rc==EFS_OK);
    }
}
/* A full window follows ack 10. NEXT_SEQ first needs an acknowledgement. */
enum { SLOTS=EFS_OPID_REPLY_CACHE, BASE_ACK=10, FIRST_SEQ=BASE_ACK+1,
       LAST_SEQ=BASE_ACK+SLOTS, NEXT_SEQ=LAST_SEQ+1 };
static void identified(void)
{
    enum { N=SLOTS+1 };
    struct efs_kv *kv=efs_kv_mem_create();assert(kv);struct efs_meta_attrs a={1000,1000,100};
    efs_ino_t f[N];uint8_t uuid[EFS_OPID_UUID_LEN]={1};
    assert(efs_meta_apply_init(kv,1)==EFS_OK);
    for(unsigned i=0;i<N;i++) {
        char name[8];snprintf(name,sizeof(name),"f%u",i);
        assert(efs_meta_apply_create_file(kv,&a,EFS_ROOT_INO,S_IFREG|0644,name,&f[i])==EFS_OK);
        assert(efs_kv_inode_shard(f[i])==1);
    }
    assert(efs_session_establish(kv,1,uuid,1)==EFS_OK);
    struct held first={.kv=kv},h={.kv=kv};uint8_t key[EFS_KV_KEY_MAX];uint32_t kn=0;
    assert(efs_kv_key_opid(1,uuid,1,key,&kn)==EFS_OK);

    /* A second call prepares and commits while the first call's receipt is pending. */
    assert(utimens_as(&first,kv,f[0],1,0,HOLD_UNDECIDED)==EFS_ERR_IO);
    assert(utimens_as(&h,kv,f[1],2,0,RUN)==EFS_OK && recorded(kv,2));
    /* One execution per request: the pending request again prepares nothing. */
    assert(utimens_as(&h,kv,f[0],1,0,RUN)==EFS_ERR_BUSY && !h.prepared);
    assert(decide(kv,&first.t,&first.parts,EFS_TXN_COMMIT)==EFS_OK);
    /* Committed, not resolved: the receipt replays, and the request does not run again. */
    struct efs_opid_reply r={0};
    assert(efs_txn_opid_replay(kv,key,kn,1,decision,kv,&r)==1 && r.rc==EFS_OK && r.ino==f[0]);
    assert(utimens_as(&h,kv,f[0],1,0,RUN)==EFS_ERR_BUSY && !h.prepared);
    assert(resolve(kv,&first.t,&first.parts,EFS_TXN_COMMIT)==EFS_OK && recorded(kv,1));
    assert(utimens_as(&h,kv,f[0],1,0,RUN)==EFS_OK && !h.prepared);

    /* The first call resolves between the two reads of a second copy of it: no second execution. */
    assert(utimens_as(&first,kv,f[0],3,0,HOLD_COMMITTED)==EFS_ERR_IO);
    struct racing race={.kv=kv,.a=&first,.t=first.t,.parts=first.parts,.rn=kn};
    memcpy(race.row,key,kn);assert(efs_kv_key_intent(key,kn,race.intent,&race.in)==EFS_OK);
    struct efs_kv_ops ops_view=*kv->ops;ops_view.get=racing_get;ops_view.scan_prefix=racing_scan;
    struct efs_kv view={0};view.ops=&ops_view;view.ctx=&race;
    assert(utimens_as(&h,&view,f[0],3,0,RUN)==EFS_OK && race.fired && !h.prepared);

    /* Refuse the first excess call before PREPARE. Resolve the full window in reverse order. */
    static struct held many[SLOTS];
    for(unsigned i=0;i<SLOTS;i++) {
        many[i].kv=kv;
        assert(utimens_as(&many[i],kv,f[i],FIRST_SEQ+i,BASE_ACK,HOLD_UNDECIDED)==EFS_ERR_IO);
    }
    assert(utimens_as(&h,kv,f[SLOTS],NEXT_SEQ,BASE_ACK,RUN)==EFS_ERR_BUSY && !h.prepared);
    for(unsigned i=SLOTS;i--;)finish(&many[i],&many[i].t,&many[i].parts);
    uint8_t win[EFS_OPID_VAL_MAX];uint32_t wn=sizeof(win);struct efs_opid_window w;
    assert(efs_kv_get(kv,key,kn,win,&wn)==EFS_OK && efs_opid_window_unpack(&w,win,wn)==EFS_OK && w.ncache==SLOTS);
    for(uint64_t seq=FIRST_SEQ;seq<=LAST_SEQ;seq++)assert(recorded(kv,seq));
    assert(utimens_as(&h,kv,f[SLOTS],NEXT_SEQ,LAST_SEQ,RUN)==EFS_OK && recorded(kv,NEXT_SEQ));
    efs_ino_t dir=0;assert(efs_meta_apply_mkdir(kv,&a,EFS_ROOT_INO,S_IFDIR|0755,"d",&dir)==EFS_OK);
    two_copies(kv,f[0],NEXT_SEQ+1);two_copies(kv,dir,NEXT_SEQ+4);
    efs_kv_mem_free(kv);
}
/* K218: a result that RESOLVE folds late never takes the slot of a call the mount has no answer to. Every stored id is
 * above the highest acknowledgement the window has folded (`acked`) and at most one window past it. */
static void window_invariant(const uint8_t *win,uint32_t n,uint64_t acked)
{
    struct efs_opid_window w;assert(efs_opid_window_unpack(&w,win,n)==EFS_OK);
    for(int i=0;i<w.ncache;i++)assert(w.cache[i].seq>acked && w.cache[i].seq<=acked+EFS_OPID_REPLY_CACHE);
}
static void finish_acked(struct held *h,uint64_t ack,uint64_t *acked)
{
    uint8_t uuid[EFS_OPID_UUID_LEN]={1},key[EFS_KV_KEY_MAX],win[EFS_OPID_VAL_MAX];uint32_t kn=0,wn=sizeof(win);
    finish(h,&h->t,&h->parts);if(ack>*acked)*acked=ack;
    assert(efs_kv_key_opid(1,uuid,1,key,&kn)==EFS_OK && efs_kv_get(h->kv,key,kn,win,&wn)==EFS_OK);
    window_invariant(win,wn,*acked);
}
static uint64_t mtime_of(struct efs_kv *kv,efs_ino_t ino)
{ struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK);return st.mtime; }
/* The first call commits but its RESOLVE is late. Acknowledging it admits one more call.
 * BOTH_CHECK runs the last and extra calls' checks before either PREPARE.
 * LOG_WRITER fills the extra slot with a create refusal from the log path. */
enum { ONE_BY_ONE, BOTH_CHECK, LOG_WRITER };
static void late_fold(int shape)
{
    struct efs_kv *kv=efs_kv_mem_create();assert(kv);struct efs_meta_attrs a={1000,1000,100};
    efs_ino_t f[SLOTS+1];uint8_t uuid[EFS_OPID_UUID_LEN]={1};
    assert(efs_meta_apply_init(kv,1)==EFS_OK);
    for(unsigned i=0;i<=SLOTS;i++) {
        char name[8];snprintf(name,sizeof(name),"r%u",i);
        assert(efs_meta_apply_create_file(kv,&a,EFS_ROOT_INO,S_IFREG|0644,name,&f[i])==EFS_OK);
        assert(efs_kv_inode_shard(f[i])==1);
    }
    assert(efs_session_establish(kv,1,uuid,1)==EFS_OK);
    struct held h[SLOTS+1]={0};for(unsigned i=0;i<=SLOTS;i++)h[i].kv=kv;
    unsigned pending=shape==BOTH_CHECK?SLOTS-1:SLOTS;
    for(unsigned i=0;i<pending;i++)
        assert(utimens_as(&h[i],kv,f[i],FIRST_SEQ+i,BASE_ACK,HOLD_UNDECIDED)==EFS_ERR_IO);
    assert(decide(kv,&h[0].t,&h[0].parts,EFS_TXN_COMMIT)==EFS_OK);
    if(shape==ONE_BY_ONE)assert(utimens_as(&h[SLOTS],kv,f[SLOTS],NEXT_SEQ,FIRST_SEQ,HOLD_UNDECIDED)==EFS_ERR_IO);
    if(shape==BOTH_CHECK) {
        struct copy c={.a={.kv=kv},.ino=f[SLOTS-1],.seq=LAST_SEQ,.ack=BASE_ACK,.hold=HOLD_UNDECIDED};
        h[SLOTS].inside=other_copy;h[SLOTS].peer=&c;
        assert(utimens_as(&h[SLOTS],kv,f[SLOTS],NEXT_SEQ,FIRST_SEQ,HOLD_UNDECIDED)==EFS_ERR_IO && c.rc==EFS_ERR_IO);
        h[SLOTS-1]=c.a;
    }
    struct efs_opid_req logged=identity(NEXT_SEQ,FIRST_SEQ);uint64_t acked=0;
    if(shape==LOG_WRITER) {
        assert(efs_meta_apply_create_refusal(kv,1,&logged,EFS_ERR_EXIST)==EFS_ERR_EXIST);acked=FIRST_SEQ;
    } else finish_acked(&h[SLOTS],FIRST_SEQ,&acked);
    finish_acked(&h[0],BASE_ACK,&acked); /* the late one */
    for(unsigned i=1;i<SLOTS;i++)finish_acked(&h[i],BASE_ACK,&acked);
    for(uint64_t seq=FIRST_SEQ+1;seq<=LAST_SEQ;seq++)assert(recorded(kv,seq));
    struct efs_opid_reply r={0};
    if(shape==LOG_WRITER)assert(efs_meta_apply_opid_probe(kv,1,&logged.id,&r)==1 && r.rc==EFS_ERR_EXIST);
    else assert(recorded(kv,NEXT_SEQ));
    /* Lose the last reply, set a newer mtime, then retry. The newer time stands. */
    struct held next={.kv=kv},again={.kv=kv};
    efs_ino_t last=f[SLOTS-1];
    assert(utimens_as(&next,kv,last,NEXT_SEQ+1,LAST_SEQ-1,RUN)==EFS_OK && mtime_of(kv,last)==1000+NEXT_SEQ+1);
    assert(utimens_as(&again,kv,last,LAST_SEQ,BASE_ACK,RUN)==EFS_OK && !again.prepared && mtime_of(kv,last)==1000+NEXT_SEQ+1);
    /* A late copy of the acknowledged first call has no stored result. It must not run. */
    assert(utimens_as(&next,kv,f[0],NEXT_SEQ+2,NEXT_SEQ+1,RUN)==EFS_OK);
    assert(utimens_as(&again,kv,f[0],FIRST_SEQ,BASE_ACK,RUN)==EFS_OK && !again.prepared && mtime_of(kv,f[0])==1000+NEXT_SEQ+2);
    efs_kv_mem_free(kv);
}
/* The log path: a create whose id a later request acknowledged is answered as acknowledged and does not run (it would
 * answer EXIST if it did). */
static void acknowledged_create(void)
{
    struct efs_kv *kv=efs_kv_mem_create();assert(kv);struct efs_meta_attrs a={1000,1000,100};
    uint8_t uuid[EFS_OPID_UUID_LEN]={1};
    assert(efs_meta_apply_init(kv,1)==EFS_OK && efs_session_establish(kv,1,uuid,1)==EFS_OK);
    struct efs_opid_req first=identity(40,39),later=identity(41,40);efs_ino_t ino=0,other=0,again=7;
    assert(efs_meta_apply_create_file_log_op(kv,&a,EFS_ROOT_INO,S_IFREG|0644,"a",0,EFS_META_LAYOUT_LOCAL,&first,&ino)==EFS_OK && ino);
    assert(efs_meta_apply_create_file_log_op(kv,&a,EFS_ROOT_INO,S_IFREG|0644,"b",0,EFS_META_LAYOUT_LOCAL,&later,&other)==EFS_OK);
    assert(efs_meta_apply_create_file_log_op(kv,&a,EFS_ROOT_INO,S_IFREG|0644,"a",0,EFS_META_LAYOUT_LOCAL,&first,&again)==EFS_OK && !again);
    efs_kv_mem_free(kv);
}
/* Random histories of one mount, the same on every run: sent ids stay within a window of the oldest unanswered one,
 * with everything below that one acknowledged; replies and folds come in any order. No fold finds the window full and
 * no unanswered call is without its stored result. */
static uint32_t rnd(uint64_t *s,uint32_t n)
{ *s^=*s<<13;*s^=*s>>7;*s^=*s<<17;return (uint32_t)(*s%n); }
static void window_histories(void)
{
    enum { HISTORIES=30000, N=200 };
    uint64_t state=0x218218218218ull;unsigned long late=0;
    for(unsigned h=0;h<HISTORIES;h++) {
        uint8_t uuid[EFS_OPID_UUID_LEN]={1},win[EFS_OPID_VAL_MAX],out[EFS_OPID_VAL_MAX];uint32_t wn=0;
        uint64_t ack_of[N+1],next=1,low=1,acked=0;char answered[N+1]={0},folded[N+1]={0};
        uint32_t bias=1+rnd(&state,8);
        for(unsigned step=0;step<2000 && low<=N;step++) {
            while(low<next && answered[low])low++;
            uint32_t what=rnd(&state,10);
            if(what<bias && next<=N && next-low<EFS_OPID_REPLY_CACHE) {ack_of[next]=low-1;next++;continue;}
            if(next==1)continue;
            uint64_t s=next-1-rnd(&state,next>40?40:(uint32_t)(next-1));
            if(what&1) {if(!rnd(&state,3))answered[s]=1;continue;}
            if(folded[s])continue;
            folded[s]=1;
            struct efs_opid_req q=identity(s,ack_of[s]);struct efs_opid_reply r={.seq=s,.ino=s};uint32_t on=sizeof(out);
            assert(efs_opid_fold(win,wn,uuid,1,&q,&r,out,&on)==EFS_OK);
            memcpy(win,out,on);wn=on;
            if(q.ack>acked)acked=q.ack;
            late+=s<=acked;
            window_invariant(win,wn,acked);
            struct efs_opid_window w;assert(efs_opid_window_unpack(&w,win,wn)==EFS_OK);
            for(uint64_t t=low;t<next;t++)if(folded[t] && !answered[t]) {
                int i=0;while(i<w.ncache && w.cache[i].seq!=t)i++;
                assert(i<w.ncache);
            }
        }
    }
    assert(late>1000); /* the histories do fold results an acknowledgement already covers */
}
static void bootstrap(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint8_t lane,unsigned id)
{
    struct efs_meta_lane_bootstrap q; struct efs_txid t={{0}};t.bytes[0]=id;
    assert(efs_meta_capture_lane_bootstrap(kv,ino,gen,lane,EFS_MIN_CHUNK_SIZE,decision,kv,&q)==EFS_OK);
    struct efs_txn_parts p={0}; p.shard[p.n++]=efs_kv_inode_shard(ino);
    uint32_t sh=efs_kv_lane_shard(ino,lane);if(sh!=p.shard[0])p.shard[p.n++]=sh;
    for(unsigned i=0;i<2;++i) {
        uint8_t key[EFS_KV_KEY_MAX],pay[EFS_META_LANE_BOOTSTRAP_BYTES];uint32_t kl;
        assert(efs_meta_encode_lane_bootstrap(&q,i?lane:EFS_META_FENCE_INODE,key,&kl,pay)==EFS_OK);
        assert(efs_txn_apply_prepare(kv,EFS_TXN_LANE_BOOTSTRAP,&t,&p,key,kl,pay,sizeof(pay))==EFS_OK);
    }
    assert(decide(kv,&t,&p,EFS_TXN_COMMIT)==EFS_OK);
    assert(resolve(kv,&t,&p,EFS_TXN_COMMIT)==EFS_OK);
}
static struct efs_meta_pub publication(efs_ino_t ino,uint64_t gen,unsigned ci)
{
    struct efs_meta_pub p={0};p.ino=ino;p.inode_gen=gen;p.chunk_index=ci;
    p.lane_local=1;p.new_size=1;p.now=500;p.candidate_gen=70;
    p.coding_profile_id=EFS_META_PROFILE_K2F1;
    for(unsigned i=0;i<EFS_NUM_FRAGMENTS;++i)p.ch.nodes[i]=i+1;
    return p;
}
static void fixture(struct efs_kv *kv,efs_ino_t *ino,uint64_t *gen)
{
    struct efs_meta_attrs a={1000,1000,100};struct efs_meta_row row;
    assert(efs_meta_apply_init(kv,1)==EFS_OK);
    assert(efs_meta_apply_create_file(kv,&a,EFS_ROOT_INO,S_IFREG|0644,"file",ino)==EFS_OK);
    assert(efs_meta_apply_get_inode(kv,*ino,&row)==EFS_OK);*gen=row.generation;
    bootstrap(kv,*ino,*gen,17,1);
    struct efs_meta_pub p=publication(*ino,*gen,17);
    assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
}
static void unit(void)
{
    struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen;
    fixture(kv,&ino,&gen);
    struct efs_meta_mtime_plan *plan=malloc(sizeof(*plan));assert(plan);
    assert(efs_meta_capture_mtime(kv,ino,600,EFS_META_SET_MTIME|EFS_META_SET_ATIME,10,20,decision,kv,plan)==EFS_OK);
    struct efs_txid t={{2}};struct efs_meta_writer_view view;
    assert(prepare(kv,&t,&plan->parts,&plan->images[0])==EFS_OK);
    /* The inode hold closes the active-lane set against cold bootstrap. */
    struct efs_meta_lane_bootstrap q;
    assert(efs_meta_capture_lane_bootstrap(kv,ino,gen,18,EFS_MIN_CHUNK_SIZE,decision,kv,&q)==EFS_OK);
    uint8_t bk[EFS_KV_KEY_MAX],bp[EFS_META_LANE_BOOTSTRAP_BYTES]; uint32_t bkl;
    assert(efs_meta_encode_lane_bootstrap(&q,EFS_META_FENCE_INODE,bk,&bkl,bp)==EFS_OK);
    struct efs_txid competing={{99}};
    struct efs_txn_parts bparts={0};bparts.shard[bparts.n++]=efs_kv_inode_shard(ino);
    uint32_t bsh=efs_kv_lane_shard(ino,18);if(bsh!=bparts.shard[0])bparts.shard[bparts.n++]=bsh;
    assert(efs_txn_apply_prepare(kv,EFS_TXN_LANE_BOOTSTRAP,&competing,&bparts,bk,bkl,bp,sizeof(bp))==EFS_ERR_BUSY);
    assert(prepare(kv,&t,&plan->parts,&plan->images[1])==EFS_OK);
    assert(efs_meta_get_lane_writer_view(kv,ino,gen,17,EFS_MIN_CHUNK_SIZE,&view)==EFS_ERR_BUSY);
    struct efs_meta_pub p=publication(ino,gen,81);p.now=700;
    assert(efs_meta_apply_publish(kv,&p)==EFS_ERR_BUSY);
    assert(decide(kv,&t,&plan->parts,EFS_TXN_COMMIT)==EFS_OK);
    /* A committed but unresolved lane remains unavailable to publication. */
    assert(efs_meta_get_lane_writer_view(kv,ino,gen,17,EFS_MIN_CHUNK_SIZE,&view)==EFS_ERR_BUSY);
    assert(resolve(kv,&t,&plan->parts,EFS_TXN_COMMIT)==EFS_OK);
    struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK);
    assert(st.mtime==10 && st.atime==20 && st.ctime==600 && st.size==1);
    /* A stale legacy REPORT cannot resurrect pre-utimens mtime. */
    assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
    assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.mtime==10 && st.ctime==700);
    p=publication(ino,gen,145);p.mtime_gen=1;p.now=800;
    assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
    assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.mtime==800);
    /* Cold bootstrap copies the current mtime generation. */
    bootstrap(kv,ino,gen,18,3);
    uint8_t key[EFS_KV_KEY_MAX],val[EFS_META_LANE_BYTES];uint32_t kl,vl=sizeof(val);
    assert(efs_kv_key_lane(efs_kv_lane_shard(ino,18),ino,gen,18,key,&kl)==EFS_OK);
    assert(efs_kv_get(kv,key,kl,val,&vl)==EFS_OK && val[47]==1);
    /* Publication racing capture loses exact lane CAS, aborts inode changes. */
    assert(efs_meta_capture_mtime(kv,ino,900,EFS_META_SET_MTIME,5,0,decision,kv,plan)==EFS_OK);
    p=publication(ino,gen,209);p.mtime_gen=1;p.now=850;
    assert(efs_meta_apply_publish(kv,&p)==EFS_OK);t.bytes[0]=4;
    assert(efs_meta_execute_mtime(plan,&t,&ops,kv)==EFS_ERR_STALE);
    assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.mtime==850);
    /* A fresh full barrier preserves data and deliberately sets time backwards. */
    assert(efs_meta_capture_mtime(kv,ino,900,EFS_META_SET_MTIME,5,0,decision,kv,plan)==EFS_OK);
    t.bytes[0]=5;assert(efs_meta_execute_mtime(plan,&t,&ops,kv)==EFS_OK);
    assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.mtime==5 && st.atime==20);
    assert(efs_meta_capture_mtime(kv,ino,950,EFS_META_SET_MTIME,4,0,decision,kv,plan)==EFS_OK);
    /* Reject an incomplete participant set before preparing anything. */
    unsigned count=plan->count;plan->count=1;t.bytes[0]=6;
    assert(efs_meta_execute_mtime(plan,&t,&ops,kv)==EFS_ERR_INVAL);plan->count=count;
    struct efs_meta_mtime_ops lost_ops={prepare,lost_decision,resolve};
    assert(efs_meta_execute_mtime(plan,&t,&lost_ops,kv)==EFS_ERR_IO);
    int d=0;assert(efs_txn_decision_get(kv,efs_txn_coordinator(&t,&plan->parts),&t,&d)==EFS_OK && d==EFS_TXN_COMMIT);
    assert(efs_meta_get_lane_writer_view(kv,ino,gen,17,EFS_MIN_CHUNK_SIZE,&view)==EFS_ERR_BUSY);
    assert(resolve(kv,&t,&plan->parts,EFS_TXN_COMMIT)==EFS_OK);
    assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.mtime==4);
    free(plan);efs_kv_mem_free(kv);
}
static void recovery(int verdict)
{
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-mtime-XXXXXX");assert(efs_test_mkdtemp(dir));
    struct efs_kv *kv=efs_kv_lsm_open(dir,NULL);assert(kv);efs_ino_t ino;uint64_t gen;
    fixture(kv,&ino,&gen);efs_kv_lsm_close(kv);
    struct efs_txid t={{9}};pid_t child=fork();assert(child>=0);
    if(!child) {
        kv=efs_kv_lsm_open(dir,NULL);assert(kv);
        struct efs_meta_mtime_plan *plan=malloc(sizeof(*plan));assert(plan);
        assert(efs_meta_capture_mtime(kv,ino,600,EFS_META_SET_MTIME,10,0,decision,kv,plan)==EFS_OK);
        for(unsigned i=0;i<plan->count;++i)assert(prepare(kv,&t,&plan->parts,&plan->images[i])==EFS_OK);
        if(verdict)assert(decide(kv,&t,&plan->parts,verdict)==EFS_OK);
        _exit(0);
    }
    int status;assert(waitpid(child,&status,0)==child && WIFEXITED(status) && !WEXITSTATUS(status));
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);struct efs_meta_writer_view view;
    assert(efs_meta_get_lane_writer_view(kv,ino,gen,17,EFS_MIN_CHUNK_SIZE,&view)==EFS_ERR_BUSY);
    struct efs_txn_parts parts={0};parts.shard[parts.n++]=efs_kv_inode_shard(ino);
    uint32_t lane=efs_kv_lane_shard(ino,17);if(lane!=parts.shard[0])parts.shard[parts.n++]=lane;
    if(!verdict){verdict=EFS_TXN_ABORT;assert(decide(kv,&t,&parts,verdict)==EFS_OK);}
    /* Resolve lane first, crash/reopen before inode resolve. */
    assert(efs_txn_resolve(kv,&t,lane,verdict)==EFS_OK);efs_kv_lsm_close(kv);
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);
    assert(resolve(kv,&t,&parts,verdict)==EFS_OK);
    struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK);
    assert(st.mtime==(verdict==EFS_TXN_COMMIT?10:500));
    assert(efs_meta_get_lane_writer_view(kv,ino,gen,17,EFS_MIN_CHUNK_SIZE,&view)==EFS_OK);
    efs_kv_lsm_close(kv);DIR *d=opendir(dir);assert(d);struct dirent *e;
    while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
    closedir(d);assert(!rmdir(dir));
}
/* D25: utimens after a lazy shrink adopts the lagging lane in its plan. */
static void lagging_lane(void)
{
    struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen,e=0;
    struct efs_meta_attrs a={1000,1000,100};struct efs_meta_row row;
    assert(efs_meta_apply_init(kv,1)==EFS_OK);
    assert(efs_meta_apply_create_file(kv,&a,EFS_ROOT_INO,S_IFREG|0644,"lag",&ino)==EFS_OK);
    assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK);gen=row.generation;
    assert(efs_meta_apply_activate_lanes(kv,ino,1ull<<17)==EFS_OK);
    assert(efs_meta_apply_bootstrap_lane(kv,ino,gen,17,0)==EFS_OK);
    struct efs_meta_pub p=publication(ino,gen,17);p.new_size=17ull*EFS_MIN_CHUNK_SIZE+9;
    assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
    struct efs_meta_truncate_lazy t={0};
    t.ino=ino;t.inode_gen=gen;t.size=5;t.kind=EFS_META_TRUNCATE_SHRINK;
    t.q.id.client_uuid[0]=3;t.q.id.session_epoch=1;t.q.id.seq=1;
    assert(efs_meta_apply_truncate_lazy(kv,&t,&e)==EFS_OK && e==1);
    struct efs_meta_mtime_plan *plan=malloc(sizeof(*plan));assert(plan);
    assert(efs_meta_capture_mtime(kv,ino,700,EFS_META_SET_MTIME,11,0,decision,kv,plan)==EFS_OK);
    struct efs_txid x={{9}};
    assert(efs_meta_execute_mtime(plan,&x,&ops,kv)==EFS_OK);
    uint64_t le=0;assert(efs_meta_get_lane_epoch(kv,ino,gen,17,&le)==EFS_OK && le==1);
    free(plan);efs_kv_mem_free(kv);
}
/* K189: a utimens() whose COMMIT is refused is run again by the server (host_regular_mtime). The decide op here does
 * what host_mtime_decide does with that refusal (the function itself: test_mtime_prepare_batch.py); capture, receipt,
 * once PREPAREs, verdict and reclaim are the real ones. */
struct refused { struct efs_kv *kv; int refuse, reclaim; unsigned n; struct efs_txid t; struct efs_txn_parts parts;
                 struct efs_meta_mtime_image saved[8]; };
static int refused_once(struct efs_kv *kv,const struct efs_txid *t,const struct efs_txn_parts *p,
                        const struct efs_meta_mtime_image *q)
{
    uint8_t pay[9+2*EFS_OPID_VAL_MAX];uint32_t n;
    if(q->reduce)return efs_txn_apply_prepare(kv,EFS_TXN_REDUCE_OPID_ONCE,t,p,q->key,q->klen,q->value,q->new_len);
    if(q->expected_len==q->new_len && !memcmp(q->expected,q->value,q->new_len)) { /* K132: the session row */
        pay[0]=pay[1]=pay[2]=0;pay[3]=(uint8_t)q->expected_len;memcpy(pay+4,q->expected,q->expected_len);
        return efs_txn_apply_prepare(kv,EFS_TXN_GUARD_VALUE_ONCE,t,p,q->key,q->klen,pay,4+q->expected_len);
    }
    assert(efs_txn_encode_excl_value(pay,sizeof(pay),&n,q->expected,q->expected_len,EFS_TXN_PUT,q->value,q->new_len)==EFS_OK);
    return efs_txn_apply_prepare(kv,EFS_TXN_EXCL_VALUE_ONCE,t,p,q->key,q->klen,pay,n);
}
static int refused_prepare(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                           const struct efs_meta_mtime_image *q)
{
    struct refused *r=ctx;assert(r->n<8);r->saved[r->n++]=*q;r->t=*t;r->parts=*p;
    return refused_once(r->kv,t,p,q);
}
static int refused_decide(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{
    struct refused *r=ctx;uint32_t c=efs_txn_coordinator(t,p);
    if(d!=EFS_TXN_COMMIT || !r->refuse)return decide(r->kv,t,p,d);
    assert(decide(r->kv,t,p,EFS_TXN_ABORT)==EFS_OK); /* recovery first */
    assert(decide(r->kv,t,p,EFS_TXN_COMMIT)==EFS_ERR_PROTO);
    assert(resolve(r->kv,t,p,EFS_TXN_ABORT)==EFS_OK);
    if(r->reclaim) { /* a RETIRE past the retention drops the record */
        uint64_t born=efs_txid_ns(t),later=born+2*EFS_TXN_DECISION_RETAIN_NS;struct efs_txid other={{0}};
        memcpy(other.bytes,&later,8);
        assert(efs_txn_retire(r->kv,c,t,born+1)==EFS_OK);
        assert(efs_txn_decide(r->kv,c,&other,EFS_TXN_ABORT)==EFS_OK && efs_txn_retire(r->kv,c,&other,later)==EFS_OK);
        int seen=0;assert(efs_txn_decision_get(r->kv,c,t,&seen)==EFS_ERR_STALE);
    }
    return EFS_ERR_STALE;
}
static int refused_resolve(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{ struct refused *r=ctx;return resolve(r->kv,t,p,d); }
/* One attempt of the identified utimens() `seq`, setting mtime `when`. */
static int refused_attempt(struct refused *r,efs_ino_t ino,uint64_t seq,uint64_t when)
{
    static uint64_t born=1000*EFS_TXN_DECISION_RETAIN_NS;
    static const struct efs_meta_mtime_ops refused_ops={refused_prepare,refused_decide,refused_resolve};
    struct efs_meta_mtime_plan *plan=malloc(sizeof(*plan));assert(plan);
    assert(efs_meta_capture_mtime(r->kv,ino,600,EFS_META_SET_MTIME,when,0,decision,r->kv,plan)==EFS_OK);
    struct efs_txid t={{0}};born+=10*EFS_TXN_DECISION_RETAIN_NS;memcpy(t.bytes,&born,8);
    unsigned i=0;while(efs_txn_coordinator(&t,&plan->parts)!=efs_kv_inode_shard(ino)){assert(++i<4096);t.bytes[8]=(uint8_t)i;t.bytes[9]=(uint8_t)(i>>8);}
    struct efs_opid_req q={.id={.client_uuid={1},.session_epoch=1,.seq=seq}};r->n=0;
    int rc=efs_meta_execute_mtime_identified(r->kv,plan,&q,&t,&refused_ops,r);
    free(plan);return rc;
}
static void refused_expect(struct efs_kv *kv,efs_ino_t ino,uint64_t when,uint64_t gen)
{
    struct efs_meta_stat st;struct efs_meta_row row;
    assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.mtime==when);
    assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK && row.mtime_gen==gen);
}
/* `copy`: another copy of call 1 commits before call 2, so the rerun must leave call 2's time. Without it call 1 never
 * applied: its rerun applies it once, after call 2 (both calls were in progress together). */
static void refused_then_rerun(int reclaim,int copy)
{
    struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
    uint8_t uuid[EFS_OPID_UUID_LEN]={1};uint32_t sh=efs_kv_inode_shard(ino);
    assert(efs_session_establish(kv,sh,uuid,1)==EFS_OK);
    struct efs_meta_row row;assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK);uint64_t g=row.mtime_gen;
    struct refused one={.kv=kv,.refuse=1,.reclaim=reclaim},two={.kv=kv},again={.kv=kv};
    assert(refused_attempt(&one,ino,1,111)==EFS_ERR_STALE);refused_expect(kv,ino,500,g);
    /* A late copy of a PREPARE in the coordinator's group, every row still unchanged: the verdict refuses it. */
    unsigned late=0;
    for(unsigned i=0;i<one.n;i++) {
        uint32_t ks=((uint32_t)one.saved[i].key[0]<<8)|one.saved[i].key[1];
        if(efs_raft_shard_group(ks)!=efs_raft_shard_group(sh))continue;
        assert(refused_once(kv,&one.t,&one.parts,&one.saved[i])==EFS_ERR_STALE);late++;
    }
    assert(late>=3); /* session guard, receipt, inode */
    if(copy)assert(refused_attempt(&again,ino,1,111)==EFS_OK);
    assert(refused_attempt(&two,ino,2,222)==EFS_OK);
    uint64_t at=g+(copy?2:1);refused_expect(kv,ino,222,at);
    assert(refused_attempt(&again,ino,1,111)==EFS_OK); /* the server's rerun of call 1 */
    if(copy)assert(!again.n);else {assert(again.n);at++;}
    refused_expect(kv,ino,copy?222:111,at);
    assert(refused_attempt(&again,ino,1,111)==EFS_OK && !again.n);
    for(unsigned i=0;i<one.n;i++) { /* every late PREPARE of the refused attempt, after the rows moved */
        assert(refused_once(kv,&one.t,&one.parts,&one.saved[i])!=EFS_OK);
        assert(efs_txn_key_busy(kv,one.saved[i].key,one.saved[i].klen)==EFS_OK);
    }
    refused_expect(kv,ino,copy?222:111,at);efs_kv_mem_free(kv);
}
/* K553. Migrating the name populates used_shards without writing a
 * time stamp. The first committed directory REDUCE supplies that row. */
static int directory_reduce(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_attrs attrs = {1000, 1000, 100};
    const efs_ino_t dir = EFS_ROOT_INO;
    efs_ino_t child;
    struct efs_meta_row row;
    struct efs_txid update = {{31}}, change = {{32}};
    struct efs_txn_parts parts = {0};
    struct efs_meta_mtime_plan *plan = malloc(sizeof(*plan));
    uint8_t key[EFS_KV_KEY_MAX], val[128];
    uint32_t klen, len = sizeof(val);
    uint8_t lane = efs_kv_dir_lane("seed");

    assert(kv && plan);
    assert(efs_meta_apply_init(kv, 1) == EFS_OK);
    assert(efs_meta_apply_create_file(kv, &attrs, dir, S_IFREG | 0644, "seed", &child) == EFS_OK);
    assert(efs_meta_dir_begin_split(kv, dir) == EFS_OK);
    assert(efs_meta_dir_migrate_one(kv, dir) == EFS_OK);
    assert(efs_meta_dir_finish_hashed(kv, dir) == EFS_OK);
    assert(efs_meta_apply_get_inode(kv, dir, &row) == EFS_OK);
    assert(row.layout == EFS_META_LAYOUT_HASHED && row.used_shards == (1ull << lane));
    struct efs_txn_reduce delta = {.max_mtime = 200, .max_ctime = 200, .mtime_gen = row.mtime_gen};
    parts.shard[parts.n++] = efs_kv_lane_shard(dir, lane);
    assert(efs_kv_key_lane(parts.shard[0], dir, row.generation, lane, key, &klen) == EFS_OK);
    assert(efs_txn_prepare_reduce(kv, &update, &parts, key, klen, &delta) == EFS_OK);
    assert(decide(kv, &update, &parts, EFS_TXN_COMMIT) == EFS_OK);
    assert(resolve(kv, &update, &parts, EFS_TXN_COMMIT) == EFS_OK);
    assert(efs_kv_get(kv, key, klen, val, &len) == EFS_OK && len == 48);
    assert(efs_meta_capture_mtime(kv, dir, 300, EFS_META_SET_MTIME, 150, 0,
                                  decision, kv, plan) == EFS_OK);
    assert(plan->count == 2 && plan->images[1].expected_len == len);
    assert(!memcmp(plan->images[1].expected, val, len));
    int rc = efs_meta_execute_mtime(plan, &change, &ops, kv);
    printf("K553 REDUCE=%u captured=%u proposed=%u execute=%d INVAL=%d\n",
           len, plan->images[1].expected_len, plan->images[1].new_len, rc, EFS_ERR_INVAL);
    if (rc == EFS_OK) {
        assert(efs_meta_apply_get_inode(kv, dir, &row) == EFS_OK);
        assert(row.base_mtime == 150);
    }
    free(plan);
    efs_kv_mem_free(kv);
    return rc == EFS_OK ? EXIT_SUCCESS : EXIT_FAILURE;
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--directory-reduce"))
        return directory_reduce();
    lagging_lane();unit();identified();for(int i=ONE_BY_ONE;i<=LOG_WRITER;i++)late_fold(i);acknowledged_create();window_histories();for(int i=0;i<4;i++)refused_then_rerun(i&1,i>>1);recovery(EFS_TXN_COMMIT);recovery(EFS_TXN_ABORT);recovery(0);puts("mtime barrier publication races and durable recovery PASS");}
