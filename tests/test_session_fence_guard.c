/* K129 round 3 (review gh3, question 3): the session fence against the shared exact-value guard
 * the append owner image uses, on the REAL session row, through the REAL apply entry
 * (efs_txn_apply_prepare, EFS_TXN_GUARD_VALUE) and the REAL fence (efs_session_fence_local):
 * (a) the fence is BUSY until every guard holder has RESOLVED (also decided but unresolved);
 * (b) a PREPARE that arrives after the fence is STALE and leaves no record. */
#include "efs/txn.h"
#include "efs/session.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/common.h"
#include <stdio.h>
#include <string.h>
static int failures;
#define CHECK(c,m) do{ if(!(c)){printf("FAIL line %d: %s\n",__LINE__,m);failures++;} }while(0)
#define SH 7u
static struct efs_txn_parts parts(void){struct efs_txn_parts p;memset(&p,0,sizeof(p));p.n=2;p.shard[0]=SH;p.shard[1]=9;return p;}
static void tid(struct efs_txid *t,uint8_t n){memset(t,0,sizeof(*t));t->bytes[0]=n;}
static int guard(struct efs_kv *kv,const struct efs_txid *t,const uint8_t *key,uint32_t kl,const uint8_t row[EFS_SESS_LOCAL_VAL])
{
    struct efs_txn_parts p=parts();uint8_t wire[4+EFS_SESS_LOCAL_VAL]={0,0,0,EFS_SESS_LOCAL_VAL};memcpy(wire+4,row,EFS_SESS_LOCAL_VAL);
    return efs_txn_apply_prepare(kv,EFS_TXN_GUARD_VALUE,t,&p,key,kl,wire,sizeof(wire));
}
static int end(struct efs_kv *kv,const struct efs_txid *t,int d)
{
    struct efs_txn_parts p=parts();
    int rc=efs_txn_decide(kv,efs_txn_coordinator(t,&p),t,d);
    for(unsigned i=0;i<p.n && rc==EFS_OK;i++)rc=efs_txn_resolve(kv,t,p.shard[i],d);
    return rc;
}
static struct efs_kv *fresh(uint8_t uuid[16],uint8_t *key,uint32_t *kl,uint8_t row[EFS_SESS_LOCAL_VAL])
{
    struct efs_kv *kv=efs_kv_mem_create();uint32_t n=EFS_SESS_LOCAL_VAL;
    memset(uuid,0,16);uuid[0]=42;
    CHECK(kv && efs_session_create(kv,uuid,1)==EFS_OK && efs_session_register(kv,uuid,1,SH)==EFS_OK &&
          efs_session_establish(kv,SH,uuid,1)==EFS_OK,"setup: session epoch 1 established on the shard");
    CHECK(efs_kv_key_sess_local(SH,uuid,key,kl)==EFS_OK && efs_kv_get(kv,key,*kl,row,&n)==EFS_OK && n==EFS_SESS_LOCAL_VAL,"setup: row read");
    return kv;
}
int main(void)
{
    uint8_t uuid[16],key[EFS_KV_KEY_MAX],row[EFS_SESS_LOCAL_VAL],now[EFS_SESS_LOCAL_VAL];uint32_t kl=0,n;struct efs_txid a,b,c;struct efs_kv *kv;
    tid(&a,1);tid(&b,2);tid(&c,3);
    puts("# == (a) fence arrives while append/REPORT transactions hold the guard, undecided");
    kv=fresh(uuid,key,&kl,row);
    CHECK(guard(kv,&a,key,kl,row)==EFS_OK,"A (append) prepares the guard");
    CHECK(guard(kv,&b,key,kl,row)==EFS_OK,"B (REPORT) prepares the guard at the same time");
    CHECK(efs_session_fence_local(kv,SH,uuid,2)==EFS_ERR_BUSY,"fence: BUSY while A and B are prepared");
    n=EFS_SESS_LOCAL_VAL;CHECK(efs_kv_get(kv,key,kl,now,&n)==EFS_OK && !memcmp(now,row,EFS_SESS_LOCAL_VAL),"row unchanged by the refused fence");
    CHECK(efs_session_establish(kv,SH,uuid,2)==EFS_ERR_BUSY,"establish of a newer epoch: BUSY while guarded");
    CHECK(efs_session_establish(kv,SH,uuid,1)==EFS_ERR_BUSY,"idempotent establish of the same epoch: BUSY while guarded");
    CHECK(end(kv,&a,EFS_TXN_COMMIT)==EFS_OK,"A commits and resolves");
    CHECK(efs_session_fence_local(kv,SH,uuid,2)==EFS_ERR_BUSY,"fence: still BUSY, B undecided");
    CHECK(efs_txn_decide(kv,efs_txn_coordinator(&b,&(struct efs_txn_parts){.n=2,.shard={SH,9}}),&b,EFS_TXN_COMMIT)==EFS_OK,"B decided COMMIT, not resolved");
    CHECK(efs_session_fence_local(kv,SH,uuid,2)==EFS_ERR_BUSY,"fence: still BUSY, B decided but unresolved");
    CHECK(efs_txn_resolve(kv,&b,SH,EFS_TXN_COMMIT)==EFS_OK,"B resolved on the session shard");
    CHECK(efs_txn_key_guarded(kv,key,kl)==EFS_OK,"no guard record left");
    CHECK(efs_session_fence_local(kv,SH,uuid,2)==EFS_OK,"fence: passes once every holder resolved");
    CHECK(efs_session_accept(kv,SH,uuid,1)==EFS_ERR_FENCED,"old epoch is FENCED afterwards");
    CHECK(guard(kv,&c,key,kl,row)==EFS_ERR_STALE,"a transaction with the pre-fence image: STALE");
    CHECK(efs_txn_key_guarded(kv,key,kl)==EFS_OK,"the refused PREPARE left no guard record");
    efs_kv_mem_free(kv);
    puts("# == (b) append captures the row, the fence commits, then the PREPARE arrives");
    kv=fresh(uuid,key,&kl,row);
    CHECK(efs_session_fence_local(kv,SH,uuid,2)==EFS_OK,"fence commits first");
    CHECK(guard(kv,&a,key,kl,row)==EFS_ERR_STALE,"late PREPARE with the captured image: STALE");
    CHECK(efs_txn_key_guarded(kv,key,kl)==EFS_OK,"no guard record left");
    CHECK(efs_session_establish(kv,SH,uuid,2)==EFS_OK,"the new epoch establishes");
    CHECK(guard(kv,&a,key,kl,row)==EFS_ERR_STALE,"old image still STALE after the new epoch is established");
    efs_kv_mem_free(kv);
    puts("# == abort holder, repeated PREPARE, drop, pending scan");
    kv=fresh(uuid,key,&kl,row);
    CHECK(guard(kv,&a,key,kl,row)==EFS_OK && guard(kv,&a,key,kl,row)==EFS_OK,"same txid prepared twice: OK both times");
    {struct efs_txn_pending_rec rec[4];uint32_t cnt=0;
     CHECK(efs_txn_scan_pending(kv,SH,rec,4,&cnt)==EFS_OK && cnt==1 && !memcmp(rec[0].t.bytes,a.bytes,16) && rec[0].parts.n==2,
           "pending scan (the decision sweeper's input) sees the guard-only participant once, with its parts");}
    CHECK(end(kv,&a,EFS_TXN_ABORT)==EFS_OK && efs_txn_key_guarded(kv,key,kl)==EFS_OK,"ABORT + RESOLVE removes the guard");
    CHECK(guard(kv,&b,key,kl,row)==EFS_OK && efs_txn_drop(kv,&b,SH)==EFS_OK && efs_txn_key_guarded(kv,key,kl)==EFS_OK,"DROP removes the guard");
    CHECK(efs_session_fence_local(kv,SH,uuid,2)==EFS_OK,"fence passes");
    efs_kv_mem_free(kv);
    puts("# == guard against an exclusive intent on the session row, both orders");
    kv=fresh(uuid,key,&kl,row);
    {struct efs_txn_parts p=parts();
     CHECK(guard(kv,&a,key,kl,row)==EFS_OK,"guard held by A");
     CHECK(efs_txn_prepare_excl_value(kv,&b,&p,key,kl,row,EFS_SESS_LOCAL_VAL,EFS_TXN_PUT,row,EFS_SESS_LOCAL_VAL)==EFS_ERR_BUSY,"exclusive same-bytes image (utimens / pending CREATE owner) of B: BUSY");
     CHECK(end(kv,&a,EFS_TXN_COMMIT)==EFS_OK,"A ends");
     CHECK(efs_txn_prepare_excl_value(kv,&b,&p,key,kl,row,EFS_SESS_LOCAL_VAL,EFS_TXN_PUT,row,EFS_SESS_LOCAL_VAL)==EFS_OK,"exclusive image of B: OK");
     CHECK(guard(kv,&c,key,kl,row)==EFS_ERR_BUSY,"guard of C: BUSY under B's exclusive intent");
     CHECK(efs_session_fence_local(kv,SH,uuid,2)==EFS_ERR_BUSY,"fence: BUSY under B's exclusive intent");
     CHECK(end(kv,&b,EFS_TXN_COMMIT)==EFS_OK && guard(kv,&c,key,kl,row)==EFS_OK,"B commits (same bytes): C's guard with the old image still OK");
     CHECK(end(kv,&c,EFS_TXN_COMMIT)==EFS_OK,"C ends");}
    efs_kv_mem_free(kv);
    printf("test_session_fence_guard: %d failure(s)\n",failures);
    return failures!=0;
}
