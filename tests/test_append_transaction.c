/* APPEND chooses one offset, then freezes all EOF inputs and durable output
 * through exact-image transactions. No hosted-view recomputation at apply. */
#include "efs/meta_apply.h"
#include "efs/kv_lsm.h"
#include "efs/session.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include "test_tmpdir.h"
static unsigned append_wait; /* K42 wait reason of the last cleanup step */
static int decision(void *ctx,const struct efs_txid *t,uint32_t sh,int *d)
{ return efs_txn_decision_get(ctx,sh,t,d); }
/* The session owner image is prepared as the host does it (K129 round 3):
 * an unchanged SESS_LOCAL row is a shared exact-value guard. */
static int prepare(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                   const struct efs_meta_append_image *q)
{
 if(q->klen>2&&q->key[2]==EFS_KV_KIND_SESS_LOCAL&&q->op==EFS_TXN_PUT&&q->expected_len&&
    q->expected_len!=EFS_TXN_ABSENT&&q->expected_len==q->new_len&&!memcmp(q->expected,q->value,q->new_len))
  return efs_txn_prepare_guard_value(ctx,t,p,q->key,q->klen,q->expected,q->expected_len);
 return efs_txn_prepare_excl_value(ctx,t,p,q->key,q->klen,q->expected,q->expected_len,
                                    q->op,q->value,q->new_len);
}
static int decide(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{ return efs_txn_decide(ctx,efs_txn_coordinator(t,p),t,d); }
static int resolve(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{
 for(unsigned i=0;i<p->n;++i){int rc=efs_txn_resolve(ctx,t,p->shard[i],d);if(rc){fprintf(stderr,"resolve shard=%u rc=%d\n",p->shard[i],rc);return rc;}}
 return EFS_OK;
}
static const struct efs_meta_append_ops ops={prepare,decide,resolve};
static struct efs_opid_req identity(unsigned seq,unsigned ack)
{struct efs_opid_req q={0};q.id.client_uuid[0]=42;q.id.session_epoch=1;q.id.seq=seq;q.ack=ack;return q;}
/* D25: one logical TRUNCATE entry, classified as the host does it. */
static int trunc_to(struct efs_kv *kv,efs_ino_t ino,uint64_t size)
{
 static uint64_t seq;struct efs_meta_row row;struct efs_meta_stat st;
 struct efs_meta_truncate_lazy t={0};uint64_t e;
 int rc=efs_meta_apply_get_inode(kv,ino,&row);
 if(!rc)rc=efs_meta_apply_getattr(kv,ino,decision,kv,&st);
 if(rc)return rc;
 t.ino=ino;t.inode_gen=row.generation;t.expect_epoch=row.content_epoch;
 t.expect_base_size=row.base_size;t.size=size;t.mtime_ns=400000000000ull;
 t.kind=size>=st.size&&size>=row.base_size?EFS_META_TRUNCATE_EXTEND:EFS_META_TRUNCATE_SHRINK;
 t.q.id.client_uuid[0]=43;t.q.id.session_epoch=1;t.q.id.seq=++seq;t.q.ack=seq-1;
 return efs_meta_apply_truncate_lazy(kv,&t,&e);
}
static struct efs_meta_pub publication(efs_ino_t ino,uint64_t gen,unsigned ci,uint64_t end,unsigned candidate)
{
 struct efs_meta_pub p={0};p.ino=ino;p.inode_gen=gen;p.chunk_index=ci;
 p.new_size=end;p.now=100;p.candidate_gen=candidate;
 p.coding_profile_id=EFS_META_PROFILE_K2F1;
 for(unsigned i=0;i<EFS_NUM_FRAGMENTS;++i)p.ch.nodes[i]=i+1;
 return p;
}
static void fixture(struct efs_kv *kv,efs_ino_t *ino,uint64_t *gen)
{
 struct efs_meta_attrs a={1,1,1};struct efs_meta_row row;
 assert(efs_meta_apply_init(kv,1)==EFS_OK);
 assert(efs_meta_apply_create_file(kv,&a,EFS_ROOT_INO,S_IFREG|0644,"file",ino)==EFS_OK);
 assert(efs_meta_apply_get_inode(kv,*ino,&row)==EFS_OK);*gen=row.generation;
 assert(efs_meta_apply_activate_lanes(kv,*ino,3)==EFS_OK);
 struct efs_meta_pub p=publication(*ino,*gen,0,100,10);
 assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
 p=publication(*ino,*gen,1,200,20);assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
 /* K5: the appenders (uuid 42 and the competing/truncating 43, epoch 1)
  * are admitted on the inode shard. */
 struct efs_opid_req q=identity(1,0);
 assert(efs_session_establish(kv,efs_kv_inode_shard(*ino),q.id.client_uuid,1)==EFS_OK);
 q.id.client_uuid[0]=43;
 assert(efs_session_establish(kv,efs_kv_inode_shard(*ino),q.id.client_uuid,1)==EFS_OK);
}
static struct efs_txn_parts last_parts;
static int lost_decision(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{last_parts=*p;assert(decide(ctx,t,p,d)==EFS_OK);return EFS_ERR_IO;}
static void unit(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen,off=999;
 fixture(kv,&ino,&gen);struct efs_opid_req q=identity(1,0);
 struct efs_meta_append_plan *a=malloc(sizeof(*a)),*b=malloc(sizeof(*b));assert(a&&b);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK && a->offset==200 && a->count==6);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_NOT_FOUND); /* capture never mutates */
 /* Full-image CAS rejects a non-append extension racing the snapshot. */
 struct efs_meta_pub p=publication(ino,gen,65,300,30);
 assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
 struct efs_txid t={{1}};
 assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_ERR_STALE);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_NOT_FOUND);
 uint64_t wm,frontier;uint32_t open;
 assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && !open);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK && a->offset==300);
 /* Same operation and competing stream choose the same snapshot. Only one
  * can own the inode; a loser must recapture, never reserve the same extent. */
 struct efs_opid_req competing=q;competing.id.client_uuid[0]=43;
 assert(efs_meta_capture_append(kv,ino,8,&competing,decision,kv,b)==EFS_OK);
 t.bytes[0]=2;assert(prepare(kv,&t,&a->parts,&a->images[0])==EFS_OK);
 struct efs_txid other={{3}};
 assert(efs_meta_execute_append(b,&other,&ops,kv)==EFS_ERR_BUSY);
 /* Inode freeze blocks new-lane activation and legacy cursor mutation. */
 assert(efs_meta_apply_activate_lane(kv,ino,2)==EFS_ERR_BUSY);
 assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,decision,kv,&off)==EFS_ERR_BUSY);
 for(unsigned i=1;i<a->count;++i)assert(prepare(kv,&t,&a->parts,&a->images[i])==EFS_OK);
 p=publication(ino,gen,129,301,40);assert(efs_meta_apply_publish(kv,&p)==EFS_ERR_BUSY);
 assert(decide(kv,&t,&a->parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_NOT_FOUND);
 assert(resolve(kv,&t,&a->parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_OK && off==300);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_OK && !b->count && b->offset==300);
 assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && wm==308 && open==1);
 /* A lost COMMIT reply preserves its decision; recovery installs one next
  * reservation and the same durable result, never an abort/rebase. */
 q=identity(2,1);assert(efs_meta_capture_append(kv,ino,9,&q,decision,kv,a)==EFS_OK && a->offset==308);
 struct efs_meta_append_ops lost={prepare,lost_decision,resolve};t.bytes[0]=4;
 assert(efs_meta_execute_append(a,&t,&lost,kv)==EFS_ERR_IO);
 int d=0;assert(decision(kv,&t,efs_txn_coordinator(&t,&a->parts),&d)==EFS_OK && d==EFS_TXN_COMMIT);
 assert(resolve(kv,&t,&a->parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(efs_meta_capture_append(kv,ino,9,&q,decision,kv,b)==EFS_OK && !b->count && b->offset==308);
 q=identity(3,2);assert(efs_meta_capture_append(kv,ino,10,&q,decision,kv,a)==EFS_OK);
 unsigned count=a->count;a->count=4;t.bytes[0]=5;
 assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_ERR_INVAL);a->count=count;
 a->parts.n--;assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_ERR_INVAL);a->parts.n++;
 a->offset++;assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_ERR_INVAL);a->offset--;
 a->images[4].value[48]^=1;assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_ERR_INVAL);a->images[4].value[48]^=1;
 assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_OK);
 q=identity(1,0);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_ERR_STALE);
 assert(efs_meta_apply_check(kv)==EFS_OK);
 free(a);free(b);efs_kv_mem_free(kv);
}
/* Two dual-host handlers have independent striped locks. Materialize a peer's
 * exact transaction after our first receipt miss, before our EOF capture. */
static struct {
 struct efs_kv *kv;
 const struct efs_kv_ops *original;
 struct efs_kv_ops intercepted;
 struct efs_meta_append_plan *peer;
 struct efs_txid tx;
 unsigned fired;
} receipt_race;
static int receipt_race_get(void *ctx,const uint8_t *key,uint32_t kl,uint8_t *value,uint32_t *vl)
{
 if(!receipt_race.fired && kl>=3 && key[2]==EFS_KV_KIND_INODE) {
  receipt_race.fired=1;
  receipt_race.kv->ops=receipt_race.original;
  assert(efs_meta_execute_append(receipt_race.peer,&receipt_race.tx,&ops,receipt_race.kv)==EFS_OK);
  receipt_race.kv->ops=&receipt_race.intercepted;
 }
 return receipt_race.original->get(ctx,key,kl,value,vl);
}
static void receipt_capture_race(unsigned variant, int direct)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen;
 fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *first=malloc(sizeof(*first)),*peer=malloc(sizeof(*peer));assert(first&&peer);
 struct efs_opid_req q=identity(1,0);struct efs_txid tx={{221}};
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,first)==EFS_OK);
 assert(efs_meta_execute_append(first,&tx,&ops,kv)==EFS_OK);
 q=identity(2,1);struct efs_opid_req competitor=variant==2?identity(3,2):q;
 assert(efs_meta_capture_append(kv,ino,8,&competitor,decision,kv,peer)==EFS_OK && peer->offset==208);
 memset(&receipt_race,0,sizeof(receipt_race));receipt_race.kv=kv;
 receipt_race.original=kv->ops;receipt_race.intercepted=*kv->ops;
 receipt_race.intercepted.get=receipt_race_get;receipt_race.peer=peer;receipt_race.tx.bytes[0]=222;
 kv->ops=&receipt_race.intercepted;
 uint64_t direct_offset=999;
 int rc=direct?efs_meta_apply_append_reserve_durable(kv,ino,variant==1?9:8,&q,decision,kv,&direct_offset):
                efs_meta_capture_append(kv,ino,variant==1?9:8,&q,decision,kv,first);
 kv->ops=receipt_race.original;
 assert(receipt_race.fired);
 if(variant==0) {
  assert(rc==EFS_OK);
  if(direct)assert(direct_offset==208);
  else {
   assert(!first->count && first->offset==208);
   tx.bytes[0]=223;assert(efs_meta_execute_append(first,&tx,&ops,kv)==EFS_OK);
  }
 }else assert(rc==(variant==1?EFS_ERR_INVAL:EFS_ERR_STALE));
 uint64_t wm;uint32_t open;
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==216 && open==2);
 uint64_t off=999;
 assert(efs_meta_append_result(kv,ino,8,&competitor,&off)==EFS_OK && off==208);
 assert(efs_meta_apply_check(kv)==EFS_OK);
 free(first);free(peer);efs_kv_mem_free(kv);
}
static void bounds_and_pending(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen,off=999;
 fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *a=malloc(sizeof(*a)),*b=malloc(sizeof(*b));assert(a&&b);
 struct efs_opid_req q=identity(1,0),foreign=q;foreign.id.client_uuid[0]=43;
 assert(efs_meta_capture_append(kv,ino,8,&foreign,decision,kv,a)==EFS_OK);
 struct efs_txid t={{60}};
 for(unsigned i=0;i<a->count;++i)assert(prepare(kv,&t,&a->parts,&a->images[i])==EFS_OK);
 assert(decide(kv,&t,&a->parts,EFS_TXN_COMMIT)==EFS_OK);
 /* A committed overlay cursor must not be combined with an old raw scan
  * and then accepted after its foreign reservation materializes. */
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_OK);
 assert(resolve(kv,&t,&a->parts,EFS_TXN_COMMIT)==EFS_OK);
 struct efs_txid later={{61}};
 assert(efs_meta_execute_append(b,&later,&ops,kv)==EFS_ERR_STALE);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_ERR_FOREIGN_OPEN);
 assert(efs_meta_apply_append_resolve(kv,ino,200,EFS_META_APPEND_COMPLETED)==EFS_OK);
 /* All 64 active lanes participate, including absent stamps. The inode
  * guard and absent lane CAS close first-publication races. */
 assert(efs_meta_apply_activate_lanes(kv,ino,UINT64_MAX)==EFS_OK);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK && a->count==EFS_META_LANES+4);
 t.bytes[0]=62;assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_apply_append_resolve(kv,ino,a->offset,EFS_META_APPEND_COMPLETED)==EFS_OK);
 for(unsigned seq=2;seq<=EFS_OPID_REPLY_CACHE;++seq){
  q=identity(seq,0);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK);
  t.bytes[0]=62+seq;assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_OK);
  assert(efs_meta_apply_append_resolve(kv,ino,a->offset,EFS_META_APPEND_COMPLETED)==EFS_OK);
 }
 q=identity(EFS_OPID_REPLY_CACHE+1,0);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_ERR_BUSY);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_NOT_FOUND);
 q=identity(EFS_OPID_REPLY_CACHE+1,EFS_OPID_REPLY_CACHE);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK);
 q=identity(EFS_OPID_REPLY_CACHE+2,EFS_OPID_REPLY_CACHE+2);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_ERR_INVAL);
 q=identity(EFS_OPID_REPLY_CACHE+2,EFS_OPID_REPLY_CACHE+1);assert(efs_meta_capture_append(kv,ino,UINT64_MAX,&q,decision,kv,b)==EFS_ERR_INVAL);
 assert(efs_meta_apply_check(kv)==EFS_OK);free(a);free(b);efs_kv_mem_free(kv);
}
struct visit_source {struct efs_kv *base;unsigned rows;};
struct visit_callback {struct visit_source *source;int (*cb)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t);void *user;};
static int visit_row(void *ctx,const uint8_t *key,uint32_t kl,const uint8_t *value,uint32_t vl)
{struct visit_callback *v=ctx;++v->source->rows;return v->cb(v->user,key,kl,value,vl);}
static int visit_get(void *ctx,const uint8_t *key,uint32_t kl,uint8_t *value,uint32_t *vl)
{struct visit_source *s=ctx;return efs_kv_get(s->base,key,kl,value,vl);}
static int visit_from(void *ctx,const uint8_t *prefix,uint32_t pl,const uint8_t *start,uint32_t sl,
                         int (*cb)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t),void *user)
{struct visit_source *s=ctx;struct visit_callback v={s,cb,user};return efs_kv_scan_from(s->base,prefix,pl,start,sl,visit_row,&v);}
static void completion(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen;
 fixture(kv,&ino,&gen);struct efs_meta_append_plan *a=malloc(sizeof(*a));assert(a);
 struct efs_txid t={{100}};struct efs_opid_req q;
 for(unsigned i=1;i<=200;++i){
  q=identity(i,i-1);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK);
  t.bytes[0]=i;t.bytes[1]=1;assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_OK);
 }
 struct visit_source source={kv,0};
 const struct efs_kv_ops view_ops={.get=visit_get,.scan_from=visit_from};
 struct efs_kv view={.ops=&view_ops,.ctx=&source};
 uint64_t offsets[8],lengths[8];uint32_t n=8;
 assert(efs_meta_apply_append_open(&view,ino,offsets,lengths,&n)==EFS_OK && n==8 && source.rows==8);
 for(unsigned i=0;i<8;++i)assert(offsets[i]==200+i*8 && lengths[i]==8);
 source.rows=0;n=0;
 assert(efs_meta_apply_append_open(&view,ino,NULL,NULL,&n)==EFS_OK && n==200 && !source.rows);
 /* Reverse completion retains frontier dependencies, then the final
  * transaction retains DONE rows and clears BOTH groups. */
 for(unsigned i=200;i>1;--i){
  t.bytes[0]=i;t.bytes[1]=2;
  assert(efs_meta_finish_append(&view,ino,200+(i-1)*8,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 }
 unsigned removed=999;t.bytes[0]=222;t.bytes[1]=6;
 assert(efs_meta_append_prune_pending(kv,ino)==0);
 assert(efs_meta_prune_append(kv,ino,&t,&ops,kv,&removed)==EFS_OK && removed==0);
 uint64_t wm,frontier;uint32_t open;
 assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && open==1 && frontier==200);
 struct efs_meta_append_ops lost={prepare,lost_decision,resolve};t.bytes[0]=1;
 assert(efs_meta_finish_append(&view,ino,200,EFS_META_APPEND_ABORTED_HOLE,&t,&lost,kv)==EFS_ERR_IO);
 assert(source.rows==399); /* 199 single-row stops + one 200-row frontier pass */
 assert(efs_meta_finish_append(&view,ino,200,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_ERR_BUSY);
 assert(source.rows==399); /* prepared inode refuses before rescanning */
 assert(resolve(kv,&t,&last_parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && !open && !wm);
 struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.size==1800);
 /* No stale foreign-lane append_bar can block an ordinary extension. */
 struct efs_meta_pub p=publication(ino,gen,65,1900,77);p.lane_local=1;
 assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
 q=identity(201,200);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_ERR_BUSY);
 unsigned total=0,pages=0;
 while(efs_meta_append_prune_pending(kv,ino)==1) {
  unsigned removed=0;t.bytes[0]=++pages;t.bytes[1]=5;
  assert(efs_meta_prune_append(kv,ino,&t,&ops,kv,&removed)==EFS_OK && removed>0 && removed<=8);
  total+=removed;
 }
 assert(total==200 && pages==25);
 q=identity(201,200);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK && a->offset==1900);
 t.bytes[0]=201;t.bytes[1]=3;assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_OK);
 t.bytes[1]=4;assert(efs_meta_finish_append(kv,ino,1900,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 /* Lost reply replay of a completed reservation is an exact no-op. */
 assert(efs_meta_finish_append(kv,ino,1900,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_apply_check(kv)==EFS_OK);free(a);efs_kv_mem_free(kv);
}
static void recovery(int committed)
{
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-append-txn-XXXXXX");assert(efs_test_mkdtemp(dir));
 struct efs_kv *kv=efs_kv_lsm_open(dir,NULL);assert(kv);efs_ino_t ino;uint64_t gen,off=999;
 fixture(kv,&ino,&gen);efs_kv_lsm_close(kv);
 struct efs_txid t={{90}};struct efs_opid_req q=identity(1,0);
 pid_t child=fork();assert(child>=0);
 if(!child){
  kv=efs_kv_lsm_open(dir,NULL);assert(kv);struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
  assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan)==EFS_OK && plan->offset==200);
  for(unsigned i=0;i<plan->count;++i)assert(prepare(kv,&t,&plan->parts,&plan->images[i])==EFS_OK);
  if(committed)assert(decide(kv,&t,&plan->parts,EFS_TXN_COMMIT)==EFS_OK);
  _exit(0);
 }
 int status;assert(waitpid(child,&status,0)==child && WIFEXITED(status) && !WEXITSTATUS(status));
 kv=efs_kv_lsm_open(dir,NULL);assert(kv);
 struct efs_txn_parts parts={0};parts.shard[parts.n++]=efs_kv_inode_shard(ino);
 for(unsigned lane=0;lane<2;++lane){unsigned sh=efs_kv_lane_shard(ino,lane);int exists=0;for(unsigned i=0;i<parts.n;++i)exists|=parts.shard[i]==sh;if(!exists)parts.shard[parts.n++]=sh;}
 if(!committed)assert(decide(kv,&t,&parts,EFS_TXN_ABORT)==EFS_OK);
 int verdict=committed?EFS_TXN_COMMIT:EFS_TXN_ABORT;
 /* Resolve the foreign lane, then crash/reopen before the inode participant. */
 assert(efs_txn_resolve(kv,&t,efs_kv_lane_shard(ino,1),verdict)==EFS_OK);
 efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);
 assert(resolve(kv,&t,&parts,verdict)==EFS_OK);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==(committed?EFS_OK:EFS_ERR_NOT_FOUND));
 if(committed)assert(off==200);
 uint64_t wm,frontier;uint32_t open;
 assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && open==(unsigned)committed);
 if(committed) {
  struct efs_meta_append_ops lost={prepare,lost_decision,resolve};
  t.bytes[0]=91;
  assert(efs_meta_finish_append(kv,ino,200,EFS_META_APPEND_ABORTED_HOLE,&t,&lost,kv)==EFS_ERR_IO);
  efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);
  assert(efs_txn_resolve(kv,&t,efs_kv_lane_shard(ino,1),EFS_TXN_COMMIT)==EFS_OK);
  efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);
  assert(resolve(kv,&t,&last_parts,EFS_TXN_COMMIT)==EFS_OK);
  assert(efs_meta_append_prune_pending(kv,ino)==1);
  unsigned removed=99;t.bytes[0]=92;
  assert(efs_meta_prune_append(kv,ino,&t,&lost,kv,&removed)==EFS_ERR_IO && !removed);
  efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);
  assert(resolve(kv,&t,&last_parts,EFS_TXN_COMMIT)==EFS_OK);
  assert(efs_meta_append_prune_pending(kv,ino)==0);
  assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_OK && off==200);
  struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.size==208);
 }
 efs_kv_lsm_close(kv);DIR *d=opendir(dir);assert(d);struct dirent *e;
 while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
 closedir(d);assert(!rmdir(dir));
}
struct close_context {struct efs_kv *kv;efs_ino_t ino;uint64_t gen;struct efs_opid_req reopen;unsigned fenced;};
static int close_prepare(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *parts,
                           const struct efs_meta_append_image *image)
{
 struct close_context *c=ctx;int rc=prepare(c->kv,t,parts,image);
 if(!rc && image->key[2]==EFS_KV_KIND_CLOSE_STEP) {
  assert(efs_lease_guarded_edge_deferred(c->kv,c->ino,c->gen,&c->reopen,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_BUSY);
  uint8_t legacy[16]={119};
  assert(efs_lease_open(c->kv,c->ino,c->gen,legacy,1)==EFS_ERR_BUSY);
  assert(efs_lease_guarded_edge(c->kv,c->ino,c->gen,&c->reopen,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_BUSY);
  c->fenced++;
 }
 return rc;
}
static int close_decide(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{return decide(((struct close_context *)ctx)->kv,t,p,d);}
static int close_resolve(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{return resolve(((struct close_context *)ctx)->kv,t,p,d);}
static void close_completion(void)
{
 struct efs_kv *kv=efs_kv_mem_create();efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 struct efs_opid_req reservation=identity(1,0);struct efs_txid tx={{91}};
 for(unsigned i=0;i<2;i++) {
  reservation.id.seq=i+1;reservation.ack=i;
  assert(efs_meta_capture_append(kv,ino,8,&reservation,decision,kv,plan)==EFS_OK);
  tx.bytes[1]=i+1;assert(efs_meta_execute_append(plan,&tx,&ops,kv)==EFS_OK);
 }
 struct efs_opid_req close=identity(1,0);close.id.client_uuid[0]=99;
 uint32_t shard=efs_kv_inode_shard(ino);
 assert(efs_session_create(kv,close.id.client_uuid,1)==EFS_OK);
 assert(efs_session_register(kv,close.id.client_uuid,1,shard)==EFS_OK);
 assert(efs_session_establish(kv,shard,close.id.client_uuid,1)==EFS_OK);
 /* The plain-OPEN probe in close_prepare (uuid 119) is an admitted session,
  * so it reaches the prepared-close guard (K5 refuses unadmitted OPENs). */
 {uint8_t plain[16]={119};assert(efs_session_establish(kv,shard,plain,1)==EFS_OK);}
 assert(efs_lease_guarded_edge_deferred(kv,ino,gen,&close,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK);
 uint8_t key[EFS_KV_KEY_MAX],first[EFS_CLOSE_STEP_VALUE],latest[EFS_CLOSE_STEP_VALUE];uint32_t kl,vl=sizeof(first);
 assert(efs_kv_key_reap(efs_kv_anchor_shard(shard),ino,key,&kl)==EFS_OK);key[2]=EFS_KV_KIND_CLOSE_STEP;
 assert(efs_kv_get(kv,key,kl,first,&vl)==EFS_OK && vl==sizeof(first));
 close.id.seq=2;
 assert(efs_lease_guarded_edge_deferred(kv,ino,gen,&close,EFS_LEASE_EDGE_OPEN,0)==EFS_OK);
 tx.bytes[1]=10;
 assert(efs_meta_finish_append_close(kv,ino,200,first,&tx,&ops,kv)==EFS_ERR_BUSY);
 uint32_t open;assert(efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)==EFS_OK && open==2);
 close.id.seq=3;close.ack=2;
 assert(efs_lease_guarded_edge_deferred(kv,ino,gen,&close,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK);
 tx.bytes[1]=11;
 assert(efs_meta_finish_append_close(kv,ino,200,first,&tx,&ops,kv)==EFS_ERR_STALE);
 vl=sizeof(latest);assert(efs_kv_get(kv,key,kl,latest,&vl)==EFS_OK);
 assert(efs_close_step_apply(kv,ino,latest,EFS_CLOSE_STEP_RETIRE)==EFS_ERR_BUSY);
 struct close_context context={.kv=kv,.ino=ino,.gen=gen,.reopen=close};context.reopen.id.seq=4;
 const struct efs_meta_append_ops closed_ops={close_prepare,close_decide,close_resolve};
 for(unsigned i=0;i<2;i++) {
  tx.bytes[1]=20+i;
  assert(efs_meta_finish_append_close(kv,ino,200+8*i,latest,&tx,&closed_ops,&context)==EFS_OK);
 }
 assert(context.fenced==2);
 assert(efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)==EFS_OK && !open);
 unsigned removed=0;tx.bytes[1]=30;
 assert(efs_meta_prune_append_close(kv,ino,latest,&tx,&closed_ops,&context,&removed)==EFS_OK && removed==2);
 assert(context.fenced==3 && !efs_meta_append_prune_pending(kv,ino));
 assert(efs_close_step_apply(kv,ino,latest,EFS_CLOSE_STEP_LOCKS)==EFS_OK);
 assert(efs_close_step_apply(kv,ino,latest,EFS_CLOSE_STEP_RETIRE)==EFS_OK);
 struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.size==216);
 assert(efs_kv_get(kv,key,kl,first,&vl)==EFS_ERR_NOT_FOUND);
 free(plan);efs_kv_mem_free(kv);
}
static void fenced_completion(void)
{
 struct efs_kv *kv=efs_kv_mem_create();efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 struct efs_opid_req q=identity(1,0);struct efs_txid t={{121}};
 for(unsigned i=0;i<3;i++) {
  q.id.seq=i+1;q.ack=i;
  assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan)==EFS_OK);
  t.bytes[1]=i+1;assert(efs_meta_execute_append(plan,&t,&ops,kv)==EFS_OK);
 }
 uint32_t shard=efs_kv_inode_shard(ino);efs_ino_t selected=0;uint64_t generation=0,off=0;unsigned found=99;
 assert(efs_meta_append_session_next(kv,shard,q.id.client_uuid,1,&selected,&generation,&off,&found)==EFS_ERR_BUSY && !found);
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_OK);
 assert(efs_meta_append_session_next(kv,shard,q.id.client_uuid,1,&selected,&generation,&off,&found)==EFS_OK && found && selected==ino && generation==gen && off==216); /* the highest first (K191) */
 t.bytes[1]=10;
 assert(efs_meta_finish_append_fenced(kv,ino,gen+1,off,q.id.client_uuid,1,&t,&ops,kv,&append_wait)==EFS_ERR_STALE);
 uint8_t inode_key[EFS_KV_KEY_MAX],inode_value[EFS_META_INO_BYTES];uint32_t il,iv=sizeof(inode_value);
 assert(efs_kv_key_inode(shard,ino,inode_key,&il)==EFS_OK && efs_kv_get(kv,inode_key,il,inode_value,&iv)==EFS_OK);
 struct efs_txid held={{122}};struct efs_txn_parts held_parts={.n=1,.shard={shard}};
 assert(efs_txn_prepare_excl_value(kv,&held,&held_parts,inode_key,il,inode_value,iv,EFS_TXN_PUT,inode_value,iv)==EFS_OK);
 assert(efs_meta_finish_append_fenced(kv,ino,gen,off,q.id.client_uuid,1,&t,&ops,kv,&append_wait)==EFS_ERR_BUSY);
 assert(efs_txn_resolve(kv,&held,shard,EFS_TXN_ABORT)==EFS_OK);
 t.bytes[1]=12; /* each attempted transaction keeps a distinct identity */
 uint8_t key[EFS_KV_KEY_MAX],value[48];uint32_t kl,vl=sizeof(value);
 assert(efs_kv_key_append_rsv(shard,ino,gen,208,key,&kl)==EFS_OK);
 assert(efs_kv_get(kv,key,kl,value,&vl)==EFS_OK);value[16]=43;
 assert(efs_kv_put(kv,key,kl,value,vl)==EFS_OK); /* independent surviving owner */
 uint8_t other[16]={43};assert(efs_session_fence_local(kv,shard,other,2)==EFS_OK);
 assert(efs_meta_finish_append_fenced(kv,ino,gen,200,other,1,&t,&ops,kv,&append_wait)==EFS_ERR_STALE);
 const struct efs_meta_append_ops lost={prepare,lost_decision,resolve};
 assert(efs_meta_finish_append_fenced(kv,ino,gen,200,q.id.client_uuid,1,&t,&lost,kv,&append_wait)==EFS_ERR_IO);
 assert(resolve(kv,&t,&last_parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(efs_meta_finish_append_fenced(kv,ino,gen,200,q.id.client_uuid,1,&t,&ops,kv,&append_wait)==EFS_OK);
 assert(efs_meta_append_session_next(kv,shard,q.id.client_uuid,1,&selected,&generation,&off,&found)==EFS_OK && found && off==216);
 t.bytes[1]=11;assert(efs_meta_finish_append_fenced(kv,ino,gen,off,q.id.client_uuid,1,&t,&ops,kv,&append_wait)==EFS_OK);
 assert(efs_meta_append_session_next(kv,shard,q.id.client_uuid,1,&selected,&generation,&off,&found)==EFS_OK && !found);
 uint32_t open;uint64_t watermark,frontier;
  /* 200 had reservations above it: a hole. 216 was the tail: released. */
 assert(efs_meta_apply_append_state(kv,ino,&watermark,&frontier,&open)==EFS_OK && open==1 && watermark==216 && frontier==208);
 /* Corrupt evidence cannot become false empty-phase proof. */
 assert(efs_kv_put(kv,key,kl,value,2)==EFS_OK);
 assert(efs_meta_append_session_next(kv,shard,q.id.client_uuid,1,&selected,&generation,&off,&found)==EFS_ERR_PROTO && !found);
 assert(efs_kv_put(kv,key,kl,value,vl)==EFS_OK);
 free(plan);efs_kv_mem_free(kv);
}
static int owner_prepare(void *kv,const struct efs_txid *t,const struct efs_txn_parts *parts,
    const struct efs_meta_append_image *image)
{
 int rc=prepare(kv,t,parts,image);
 if(rc==EFS_OK && image->key[2]==EFS_KV_KIND_SESS_LOCAL) {
  uint32_t shard=(uint32_t)image->key[0]<<8|image->key[1];
  assert(efs_session_fence_local(kv,shard,image->key+3,2)==EFS_ERR_BUSY);
 }
 return rc;
}
static void session_owned_append(int cold)
{
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-owned-append-XXXXXX");
 if(cold)assert(efs_test_mkdtemp(dir));
 struct efs_kv *kv=cold?efs_kv_lsm_open(dir,NULL):efs_kv_mem_create();assert(kv);
 efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_opid_req q=identity(1,0);uint32_t shard=efs_kv_inode_shard(ino);
 assert(efs_session_create(kv,q.id.client_uuid,1)==EFS_OK &&
        efs_session_register(kv,q.id.client_uuid,1,shard)==EFS_OK &&
        efs_session_establish(kv,shard,q.id.client_uuid,1)==EFS_OK);
 struct efs_meta_append_plan *p=malloc(sizeof(*p));assert(p);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,p)==EFS_OK);
 struct efs_txid tx={{199}};const struct efs_meta_append_ops lost={owner_prepare,lost_decision,resolve};
 assert(efs_meta_execute_append_owned(kv,p,&q,&tx,&lost,kv)==EFS_ERR_IO);
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_ERR_BUSY);
 if(cold){
  assert(efs_txn_resolve(kv,&tx,efs_kv_lane_shard(ino,1),EFS_TXN_COMMIT)==EFS_OK);
  efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);
  assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_ERR_BUSY);
 }
 assert(resolve(kv,&tx,&last_parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_OK);
 q.id.seq=2;q.ack=1;tx.bytes[1]=2;
 assert(efs_meta_execute_append_owned(kv,p,&q,&tx,&ops,kv)==EFS_ERR_FENCED);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,p)==EFS_ERR_FENCED);
 uint32_t open;assert(efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)==EFS_OK && open==1);
 free(p);
 if(cold){
  efs_kv_lsm_close(kv);DIR *d=opendir(dir);assert(d);struct dirent *e;
  while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
  closedir(d);assert(!rmdir(dir));
 }else efs_kv_mem_free(kv);
}
static void retired_append_receipts(int cold)
{
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-retired-append-XXXXXX");if(cold)assert(efs_test_mkdtemp(dir));
 struct efs_kv *kv=cold?efs_kv_lsm_open(dir,NULL):efs_kv_mem_create();assert(kv);
 efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 struct efs_opid_req q=identity(1,0);struct efs_txid tx={{211}};
 for(unsigned i=1;i<=20;i++) {
  q.id.seq=i;q.ack=i-1;
  assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan)==EFS_OK);
  tx.bytes[1]=i;assert(efs_meta_execute_append(plan,&tx,&ops,kv)==EFS_OK);
 }
 unsigned progress=99;uint32_t shard=efs_kv_inode_shard(ino);
 assert(efs_meta_retire_append_session(kv,shard,q.id.client_uuid,1,&tx,&ops,kv,&progress,&append_wait)==EFS_ERR_BUSY && !progress);
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_OK);
 /* Any OPEN reservation defers retirement; neither result nor frontier is lost. */
 tx.bytes[1]=30;
 assert(efs_meta_retire_append_session(kv,shard,q.id.client_uuid,1,&tx,&ops,kv,&progress,&append_wait)==EFS_ERR_BUSY && !progress);
 for(unsigned i=20;i;i--) {
  tx.bytes[1]=40+i;
  assert(efs_meta_finish_append(kv,ino,200+(i-1)*8,EFS_META_APPEND_COMPLETED,&tx,&ops,kv)==EFS_OK);
 }
 uint8_t key[EFS_KV_KEY_MAX],value[EFS_OPID_VAL_MAX];uint32_t kl,vl=sizeof(value);
 assert(efs_kv_key_inode(shard,ino,key,&kl)==EFS_OK);key[2]=EFS_KV_KIND_APPEND_RECEIPT;
 memcpy(key+kl,q.id.client_uuid,16);kl+=16;key[kl++]=0;key[kl++]=0;key[kl++]=0;key[kl++]=1;
 assert(efs_kv_get(kv,key,kl,value,&vl)==EFS_OK);
 uint8_t foreign[EFS_KV_KEY_MAX];memcpy(foreign,key,kl);foreign[11]=43;
 struct efs_opid_window window;assert(efs_opid_window_unpack(&window,value,vl)==EFS_OK);
 window.client_uuid[0]=43;uint8_t foreign_value[EFS_OPID_VAL_MAX];uint32_t foreign_len=sizeof(foreign_value);
 assert(efs_opid_window_pack(&window,foreign_value,&foreign_len)==EFS_OK);
 assert(efs_kv_put(kv,foreign,kl,foreign_value,foreign_len)==EFS_OK);
 uint8_t newer[EFS_KV_KEY_MAX],newer_value[EFS_OPID_VAL_MAX];uint32_t newer_len=sizeof(newer_value);
 memcpy(newer,key,kl);newer[kl-1]=2;window.client_uuid[0]=42;window.session_epoch=2;
 assert(efs_opid_window_pack(&window,newer_value,&newer_len)==EFS_OK && efs_kv_put(kv,newer,kl,newer_value,newer_len)==EFS_OK);
 /* Corrupt matching evidence is not empty proof. */
 assert(efs_kv_put(kv,key,kl,value,2)==EFS_OK);tx.bytes[1]=70;
 assert(efs_meta_retire_append_session(kv,shard,q.id.client_uuid,1,&tx,&ops,kv,&progress,&append_wait)==EFS_ERR_PROTO && !progress);
 assert(efs_kv_put(kv,key,kl,value,vl)==EFS_OK);
 uint8_t reservation[EFS_KV_KEY_MAX],body[48];uint32_t rl,bl=sizeof(body);
 assert(efs_kv_key_append_rsv(shard,ino,gen,200,reservation,&rl)==EFS_OK && efs_kv_get(kv,reservation,rl,body,&bl)==EFS_OK);
 body[0]^=1;assert(efs_kv_put(kv,reservation,rl,body,bl)==EFS_OK);
 assert(efs_meta_retire_append_session(kv,shard,q.id.client_uuid,1,&tx,&ops,kv,&progress,&append_wait)==EFS_ERR_PROTO && !progress);
 body[0]^=1;assert(efs_kv_put(kv,reservation,rl,body,bl)==EFS_OK);
 const struct efs_meta_append_ops lost={prepare,lost_decision,resolve};tx.bytes[1]=71;
 assert(efs_meta_retire_append_session(kv,shard,q.id.client_uuid,1,&tx,&lost,kv,&progress,&append_wait)==EFS_ERR_IO && !progress);
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 assert(resolve(kv,&tx,&last_parts,EFS_TXN_COMMIT)==EFS_OK);
 unsigned total=8,pages=1;
 do {
  tx.bytes[1]=71+pages++;
  if(total==20) {
   struct efs_txid held={{214}};struct efs_txn_parts part={.n=1,.shard={shard}};
   assert(efs_txn_prepare_excl_value(kv,&held,&part,key,kl,value,vl,EFS_TXN_PUT,value,vl)==EFS_OK);
   assert(efs_meta_retire_append_session(kv,shard,q.id.client_uuid,1,&tx,&ops,kv,&progress,&append_wait)==EFS_ERR_BUSY && !progress);
   assert(efs_txn_resolve(kv,&held,shard,EFS_TXN_ABORT)==EFS_OK);
   tx.bytes[2]=1;
   assert(efs_meta_retire_append_session(kv,shard,q.id.client_uuid,1,&tx,&lost,kv,&progress,&append_wait)==EFS_ERR_IO && !progress);
   if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
   assert(resolve(kv,&tx,&last_parts,EFS_TXN_COMMIT)==EFS_OK);progress=1;
  }else assert(efs_meta_retire_append_session(kv,shard,q.id.client_uuid,1,&tx,&ops,kv,&progress,&append_wait)==EFS_OK && progress<=8);
  total+=progress;
 }while(progress);
 assert(total==21 && pages==5); /* 20 DONE rows plus one receipt, then empty */
 vl=sizeof(value);assert(efs_kv_get(kv,key,kl,value,&vl)==EFS_ERR_NOT_FOUND);
 vl=sizeof(value);assert(efs_kv_get(kv,foreign,kl,value,&vl)==EFS_OK && vl==foreign_len && !memcmp(value,foreign_value,vl));
 vl=sizeof(value);assert(efs_kv_get(kv,newer,kl,value,&vl)==EFS_OK && vl==newer_len && !memcmp(value,newer_value,vl));
 assert(efs_session_accept(kv,shard,q.id.client_uuid,1)==EFS_ERR_FENCED);
 uint64_t rejected=999;
 assert(efs_meta_apply_append_reserve(kv,ino,8,&q.id,decision,kv,&rejected)==EFS_ERR_FENCED && rejected==999);
 assert(efs_lease_open(kv,ino,gen,q.id.client_uuid,1)==EFS_ERR_FENCED);
 /* Historical seq0 reservations have no append receipt but must not be
  * mistaken for an empty cleanup phase. */
 struct efs_opid legacy=q.id;legacy.client_uuid[0]=45;legacy.seq=0;uint64_t off=0;
 /* K5: even a receipt-less reservation needs an established session. */
 assert(efs_meta_apply_append_reserve(kv,ino,8,&legacy,decision,kv,&off)==EFS_ERR_UNREGISTERED);
 assert(efs_session_establish(kv,shard,legacy.client_uuid,1)==EFS_OK);
 assert(efs_meta_apply_append_reserve(kv,ino,8,&legacy,decision,kv,&off)==EFS_OK);
 tx.bytes[1]=90;
 assert(efs_meta_finish_append(kv,ino,off,EFS_META_APPEND_COMPLETED,&tx,&ops,kv)==EFS_OK);
 assert(efs_session_fence_local(kv,shard,legacy.client_uuid,2)==EFS_OK);
 tx.bytes[1]=91;
 assert(efs_meta_retire_append_session(kv,shard,legacy.client_uuid,1,&tx,&ops,kv,&progress,&append_wait)==EFS_OK && progress==1);
 assert(efs_meta_apply_append_reserve(kv,ino,8,&legacy,decision,kv,&off)==EFS_ERR_FENCED);
 tx.bytes[1]=92;
 assert(efs_meta_retire_append_session(kv,shard,legacy.client_uuid,1,&tx,&ops,kv,&progress,&append_wait)==EFS_OK && !progress);
 free(plan);
 if(cold){
  efs_kv_lsm_close(kv);DIR *d=opendir(dir);assert(d);struct dirent *e;
  while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
  closedir(d);assert(!rmdir(dir));
 }else efs_kv_mem_free(kv);
}
static void session_owned_completion(int cold)
{
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-owned-completion-XXXXXX");
 if(cold)assert(efs_test_mkdtemp(dir));
 struct efs_kv *kv=cold?efs_kv_lsm_open(dir,NULL):efs_kv_mem_create();assert(kv);
 efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_opid_req q=identity(1,0);uint32_t shard=efs_kv_inode_shard(ino);
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan)==EFS_OK);
 struct efs_txid reserve={{201}};
 assert(efs_meta_execute_append(plan,&reserve,&ops,kv)==EFS_OK);
 struct efs_txid complete={{202}};
 /* K5: an identity not admitted on the shard cannot complete. */
 struct efs_opid stranger=q.id;stranger.client_uuid[0]=0x77;
 assert(efs_meta_finish_append_owned(kv,ino,plan->offset,EFS_META_APPEND_COMPLETED,
                                    &stranger,&complete,&ops,kv)==EFS_ERR_UNREGISTERED);
 assert(efs_session_create(kv,q.id.client_uuid,1)==EFS_OK &&
        efs_session_register(kv,q.id.client_uuid,1,shard)==EFS_OK &&
        efs_session_establish(kv,shard,q.id.client_uuid,1)==EFS_OK);
 const struct efs_meta_append_ops lost={owner_prepare,lost_decision,resolve};
 assert(efs_meta_finish_append_owned(kv,ino,plan->offset,EFS_META_APPEND_COMPLETED,
                                    &q.id,&complete,&lost,kv)==EFS_ERR_IO);
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_ERR_BUSY);
 /* A partial lane resolution cannot release the reporting session guard. */
 assert(efs_txn_resolve(kv,&complete,efs_kv_lane_shard(ino,1),EFS_TXN_COMMIT)==EFS_OK);
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_ERR_BUSY);
 assert(resolve(kv,&complete,&last_parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_OK);
 complete.bytes[1]=1;
 assert(efs_meta_finish_append_owned(kv,ino,plan->offset,EFS_META_APPEND_COMPLETED,
                                    &q.id,&complete,&ops,kv)==EFS_ERR_FENCED);
 uint32_t open=99;assert(efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)==EFS_OK && !open);
 free(plan);
 if(cold){
  efs_kv_lsm_close(kv);DIR *d=opendir(dir);assert(d);struct dirent *e;
  while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
  closedir(d);assert(!rmdir(dir));
 }else efs_kv_mem_free(kv);
}

static void completion_batch(int cold,int owned,int reverse,int wide)
{
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-batch-completion-XXXXXX");if(cold)assert(efs_test_mkdtemp(dir));
 struct efs_kv *kv=cold?efs_kv_lsm_open(dir,NULL):efs_kv_mem_create();assert(kv);
 efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 if(wide)assert(efs_meta_apply_activate_lanes(kv,ino,UINT64_MAX)==EFS_OK);
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 struct efs_opid_req q=identity(1,0);struct efs_txid tx={{231}};
 uint64_t offsets[EFS_META_APPEND_COMPLETE_MAX];
 for(unsigned i=0;i<EFS_META_APPEND_COMPLETE_MAX;i++) {
  q.id.seq=i+1;q.ack=i;
  assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan)==EFS_OK);
  offsets[i]=plan->offset;tx.bytes[1]=i+1;
  assert(efs_meta_execute_append(plan,&tx,&ops,kv)==EFS_OK);
 }
 uint32_t open,shard=efs_kv_inode_shard(ino);uint64_t watermark,frontier;
 tx.bytes[1]=30;
 assert(efs_meta_finish_append_batch(kv,ino,offsets,0,EFS_META_APPEND_COMPLETED,&tx,&ops,kv)==EFS_ERR_INVAL);
 assert(efs_meta_finish_append_batch(kv,ino,offsets,EFS_META_APPEND_COMPLETE_MAX+1,EFS_META_APPEND_COMPLETED,&tx,&ops,kv)==EFS_ERR_INVAL);
 /* Failed collection after a valid first range must leave ALL rows untouched. */
 uint64_t bad[2]={offsets[0],999999};
 assert(efs_meta_finish_append_batch(kv,ino,bad,2,EFS_META_APPEND_COMPLETED,&tx,&ops,kv)==EFS_ERR_NOT_FOUND);
 assert(efs_meta_apply_append_state(kv,ino,&watermark,&frontier,&open)==EFS_OK && open==EFS_META_APPEND_COMPLETE_MAX && frontier==200);
 if(owned) {
  /* K5: an identity not admitted on the shard cannot complete (the fixture
   * admitted the appender itself, so probe with another identity). */
  struct efs_opid stranger=q.id;stranger.client_uuid[0]=0x77;
  assert(efs_meta_finish_append_batch_owned(kv,ino,offsets,EFS_META_APPEND_COMPLETE_MAX,EFS_META_APPEND_COMPLETED,&stranger,&tx,&ops,kv)==EFS_ERR_UNREGISTERED);
  assert(efs_session_create(kv,q.id.client_uuid,1)==EFS_OK);
  assert(efs_session_register(kv,q.id.client_uuid,1,shard)==EFS_OK);
  assert(efs_session_establish(kv,shard,q.id.client_uuid,1)==EFS_OK);
 }
 /* Reverse order exercises a scan whose backend rows are OPEN but whose
  * captured overlay contains DONE ranges. Final EOF must include all eight. */
 for(unsigned i=0;reverse && i<EFS_META_APPEND_COMPLETE_MAX/2;i++) {
  uint64_t a=offsets[i];offsets[i]=offsets[EFS_META_APPEND_COMPLETE_MAX-1-i];
  offsets[EFS_META_APPEND_COMPLETE_MAX-1-i]=a;
 }
 const struct efs_meta_append_ops lost={owner_prepare,lost_decision,resolve};
 int rc=owned?efs_meta_finish_append_batch_owned(kv,ino,offsets,EFS_META_APPEND_COMPLETE_MAX,EFS_META_APPEND_COMPLETED,&q.id,&tx,&lost,kv):
              efs_meta_finish_append_batch(kv,ino,offsets,EFS_META_APPEND_COMPLETE_MAX,EFS_META_APPEND_COMPLETED,&tx,&lost,kv);
 assert(rc==EFS_ERR_IO);
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 if(owned)assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_ERR_BUSY);
 assert(resolve(kv,&tx,&last_parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(efs_meta_apply_append_state(kv,ino,&watermark,&frontier,&open)==EFS_OK && !open && !watermark);
 struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.size==200+8*EFS_META_APPEND_COMPLETE_MAX);
 tx.bytes[1]=31;
 assert(efs_meta_finish_append_batch(kv,ino,offsets,EFS_META_APPEND_COMPLETE_MAX,EFS_META_APPEND_COMPLETED,&tx,&ops,kv)==EFS_OK);
 if(owned) {
  assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_OK);
  assert(efs_meta_finish_append_batch_owned(kv,ino,offsets,EFS_META_APPEND_COMPLETE_MAX,EFS_META_APPEND_COMPLETED,&q.id,&tx,&ops,kv)==EFS_ERR_FENCED);
 }
 free(plan);
 if(cold) {
  efs_kv_lsm_close(kv);DIR *d=opendir(dir);assert(d);struct dirent *e;
  while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
  closedir(d);assert(!rmdir(dir));
 }else efs_kv_mem_free(kv);
}
static void completion_batch_gaps(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen;
 fixture(kv,&ino,&gen);struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 struct efs_txid tx={{241}};uint64_t even[4],odd[4];
 for(unsigned i=0;i<8;i++) {
  struct efs_opid_req q=identity(i+1,i);
  assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan)==EFS_OK);
  if(i&1)odd[i/2]=plan->offset;else even[i/2]=plan->offset;
  tx.bytes[1]=i+1;assert(efs_meta_execute_append(plan,&tx,&ops,kv)==EFS_OK);
 }
 tx.bytes[1]=20;
 assert(efs_meta_finish_append_batch(kv,ino,odd,4,EFS_META_APPEND_COMPLETED,&tx,&ops,kv)==EFS_OK);
 uint64_t watermark,frontier;uint32_t open;
 assert(efs_meta_apply_append_state(kv,ino,&watermark,&frontier,&open)==EFS_OK && open==4 && frontier==200 && watermark==264);
 tx.bytes[1]=21;
 assert(efs_meta_finish_append_batch(kv,ino,even,4,EFS_META_APPEND_COMPLETED,&tx,&ops,kv)==EFS_OK);
 assert(efs_meta_apply_append_state(kv,ino,&watermark,&frontier,&open)==EFS_OK && !open && !watermark);
 struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK && st.size==264);
 free(plan);efs_kv_mem_free(kv);
}

static void catchup_be64(uint8_t *p,uint64_t v)
{for(unsigned i=0;i<8;i++)p[i]=(uint8_t)(v>>(56-8*i));}
static void catchup_be32(uint8_t *p,uint32_t v)
{for(unsigned i=0;i<4;i++)p[i]=(uint8_t)(v>>(24-8*i));}
static const struct efs_kv_ops *catchup_original;
static int catchup_fault;
static int catchup_fault_batch(void *ctx,const struct efs_kv_item *items,uint32_t count)
{return catchup_fault?catchup_fault:catchup_original->batch(ctx,items,count);}
static void caught_up(unsigned count,int cold)
{
 char directory[EFS_TEST_PATH];efs_test_path(directory,sizeof(directory),"efs-catchup-XXXXXX");
 struct efs_kv *kv;
 if(cold){assert(efs_test_mkdtemp(directory));kv=efs_kv_lsm_open(directory,NULL);}
 else kv=efs_kv_mem_create();
 assert(kv);efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 assert(efs_meta_apply_activate_lanes(kv,ino,UINT64_MAX)==EFS_OK);
 struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,ino,&row));
 struct efs_opid_req q=identity(1,0);uint32_t shard=efs_kv_inode_shard(ino);
 assert(!efs_session_create(kv,q.id.client_uuid,1));
 assert(!efs_session_register(kv,q.id.client_uuid,1,shard));
 assert(!efs_session_establish(kv,shard,q.id.client_uuid,1));
 struct catchup_fixture_row {uint8_t key[64],value[48];};
 struct catchup_fixture_row *rows=calloc(count,sizeof(*rows));
 struct efs_kv_item *items=calloc(count,sizeof(*items));assert(rows&&items);
 uint64_t end=200+8ull*count;
 for(unsigned i=0;i<count;i++) {
  uint32_t kl=0;assert(!efs_kv_key_append_rsv(shard,ino,gen,200+8ull*i,rows[i].key,&kl));
  catchup_be64(rows[i].value,200+8ull*i);catchup_be64(rows[i].value+8,8);
  memcpy(rows[i].value+16,q.id.client_uuid,16);catchup_be32(rows[i].value+32,1);
  catchup_be64(rows[i].value+36,i+1);
  items[i]=(struct efs_kv_item){EFS_KV_PUT,rows[i].key,kl,rows[i].value,48};
 }
 assert(!efs_kv_batch(kv,items,count));free(items);free(rows);
 uint8_t key[64],value[24]={0};uint32_t kl=0;
 assert(!efs_kv_key_append_cur(shard,ino,gen,key,&kl));
 catchup_be64(value,end);catchup_be64(value+8,200);catchup_be32(value+16,count);
 assert(!efs_kv_put(kv,key,kl,value,24));
 for(unsigned lane=0;lane<64;lane++) {
  uint8_t lk[64],lv[EFS_META_LANE_BYTES]={0};uint32_t lkl=0,len=sizeof(lv);
  assert(!efs_kv_key_lane(efs_kv_lane_shard(ino,lane),ino,gen,lane,lk,&lkl));
  int rc=efs_kv_get(kv,lk,lkl,lv,&len);
  assert(rc==EFS_OK || rc==EFS_ERR_NOT_FOUND);
  if(rc==EFS_ERR_NOT_FOUND){len=sizeof(lv);catchup_be64(lv+32,row.content_epoch);catchup_be64(lv+40,row.mtime_gen);}
  catchup_be64(lv+48,end);
  assert(!efs_kv_put(kv,lk,lkl,lv,len));
 }
 uint64_t wm,frontier;uint32_t open;
 assert(efs_meta_apply_append_catchup(kv,ino,gen+1,row.content_epoch,end,count,&q.id)==EFS_ERR_STALE);
 assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch+1,end,count,&q.id)==EFS_ERR_STALE);
 struct efs_opid unknown=q.id;unknown.client_uuid[0]=0x77; /* never admitted */
 assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&unknown)==EFS_ERR_UNREGISTERED);
 /* Capacity rejection precedes allocation/mutation. */
 catchup_be32(value+16,EFS_META_APPEND_CATCHUP_MAX+1);
 assert(!efs_kv_put(kv,key,kl,value,24));
 assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id)==EFS_ERR_OVERFLOW);
 catchup_be32(value+16,count);assert(!efs_kv_put(kv,key,kl,value,24));
 /* A malformed late row must reject before even the first eligible row changes. */
 uint8_t late_key[64],late_value[48];uint32_t late_kl=0,late_vl=sizeof(late_value);
 assert(!efs_kv_key_append_rsv(shard,ino,gen,end-8,late_key,&late_kl));
 assert(!efs_kv_get(kv,late_key,late_kl,late_value,&late_vl));
 late_value[44]=2;assert(!efs_kv_put(kv,late_key,late_kl,late_value,late_vl));
 assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id)==EFS_ERR_PROTO);
 assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&frontier==200&&open==count);
 late_value[44]=0;assert(!efs_kv_put(kv,late_key,late_kl,late_value,late_vl));
 assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count-1,&q.id)==EFS_ERR_BUSY);
 /* A single atomic batch failure cannot mark a prefix DONE without its cursor. */
 catchup_original=kv->ops;struct efs_kv_ops faulty=*kv->ops;faulty.batch=catchup_fault_batch;
 for(unsigned i=0;i<2;i++) {
  catchup_fault=i?EFS_ERR_NOMEM:EFS_ERR_IO;kv->ops=&faulty;
  assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id)==catchup_fault);
  kv->ops=catchup_original;
  assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&wm==end&&frontier==200&&open==count);
 }
 catchup_fault=0;
 struct efs_txid guard={{230}};struct efs_txn_parts parts={.n=1,.shard={shard}};
 uint8_t ik[64],iv[EFS_META_INO_BYTES];uint32_t ikl=0,ivl=sizeof(iv);
 assert(!efs_kv_key_inode(shard,ino,ik,&ikl));assert(!efs_kv_get(kv,ik,ikl,iv,&ivl));
 assert(!efs_txn_prepare_excl_value(kv,&guard,&parts,ik,ikl,iv,ivl,EFS_TXN_PUT,iv,ivl));
 assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id)==EFS_ERR_BUSY);
 assert(!efs_txn_drop(kv,&guard,shard));
 if(cold) {
  /* Production Raft apply stages effects; abandoning its applied marker must
   * discard ALL 20k rows and the frontier, not just fail the returned ACK. */
  assert(!efs_kv_lsm_apply_begin(kv));
  assert(!efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id));
  assert(!efs_kv_lsm_apply_end(kv,NULL));
  assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&frontier==200&&open==count);
 }
 /* Half a reservation must stay OPEN; frontier advances over whole ranges. */
 /* K194: only the requester's rows complete: another session completes none of them, and a request without one is
  * refused. */
 struct efs_opid other={.client_uuid={43},.session_epoch=1};
 assert(!efs_session_create(kv,other.client_uuid,1));
 assert(!efs_session_register(kv,other.client_uuid,1,shard));
 assert(!efs_session_establish(kv,shard,other.client_uuid,1));
 assert(efs_meta_apply_append_owns(kv,ino,&q.id)==1&&efs_meta_apply_append_owns(kv,ino,&other)==0);
 struct efs_opid later=q.id;later.session_epoch++;
 assert(efs_meta_apply_append_owns(kv,ino,&later)==0&&efs_meta_apply_append_owns(kv,ino,NULL)==EFS_ERR_INVAL);
 assert(!efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&other));
 assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,NULL)==EFS_ERR_INVAL);
 assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&frontier==200&&open==count);
 assert(!efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,211,count,&q.id));
 assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&frontier==208&&open==count-1);
 struct efs_txid tx={{231}};
 assert(efs_meta_retire_append_barriers(kv,ino,&q.id,&tx,&ops,kv)==EFS_ERR_BUSY);
 if(cold)assert(!efs_kv_lsm_apply_begin(kv));
 assert(!efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id));
 if(cold) {
  uint8_t marker_key[7]={0xff,0xff,0xfe,0,0,0,2},marker_value[16]={1};
  struct efs_kv_item marker={EFS_KV_PUT,marker_key,sizeof(marker_key),marker_value,sizeof(marker_value)};
  assert(!efs_kv_lsm_apply_end(kv,&marker));
 }
 assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&!open&&wm==end&&frontier==end);
 assert(!efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,200,count,&q.id)); /* replay cannot undo */
 /* K205, an apply-contract case (it passes on devel too): the command is sent again when the member that took it
  * stops leading, so both copies reach the apply: the second, identical one answers OK and changes nothing. */
 assert(!efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id));
 assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&!open&&wm==end&&frontier==end);
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(directory,NULL);assert(kv);}
 /* Completion survives cold reopen BEFORE lane retirement. */
 assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&!open&&frontier==end);
 for(unsigned i=0;i<count;i+=count>64?count/64:1) {
  uint8_t rk[64],rv[48];uint32_t rkl=0,rvl=sizeof(rv);
  assert(!efs_kv_key_append_rsv(shard,ino,gen,200+8ull*i,rk,&rkl));
  assert(!efs_kv_get(kv,rk,rkl,rv,&rvl)&&rv[44]==1);
 }
 const struct efs_meta_append_ops lost={prepare,lost_decision,resolve};
 assert(efs_meta_retire_append_barriers(kv,ino,&q.id,&tx,&lost,kv)==EFS_ERR_IO);
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(directory,NULL);assert(kv);}
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_ERR_BUSY);
 assert(!resolve(kv,&tx,&last_parts,EFS_TXN_COMMIT));
 assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&!wm&&!open);
 struct efs_meta_stat st;assert(!efs_meta_apply_getattr(kv,ino,decision,kv,&st)&&st.size==end);
 tx.bytes[1]=1;assert(!efs_meta_retire_append_barriers(kv,ino,&q.id,&tx,&ops,kv));
 /* K205, apply-contract case, as above: the barriers are retired (cursor gone) before the second copy applies */
 assert(!efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id));
 assert(!efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)&&!wm&&!open);
 assert(!efs_session_fence_local(kv,shard,q.id.client_uuid,2));
 assert(efs_meta_apply_append_catchup(kv,ino,gen,row.content_epoch,end,count,&q.id)==EFS_ERR_FENCED);
 assert(!efs_meta_apply_check(kv));
 if(cold) {
  efs_kv_lsm_close(kv);DIR *d=opendir(directory);assert(d);struct dirent *e;
  while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",directory,e->d_name);assert(!unlink(path));}
  closedir(d);assert(!rmdir(directory));
 }else efs_kv_mem_free(kv);
}
static void bounded_completed_bursts(int cold,int atomic)
{
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-append-bursts-XXXXXX");
 struct efs_kv *kv;
 if(cold){assert(efs_test_mkdtemp(dir));kv=efs_kv_lsm_open(dir,NULL);}else kv=efs_kv_mem_create();
 assert(kv);efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 struct efs_txid tx={{0}};struct efs_opid_req q;uint64_t off;
 for(unsigned seq=1;seq<=8;seq++){
  assert(!efs_meta_append_prune_due(kv,ino));q=identity(seq,seq-1);
  assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan));
  assert(plan->offset==200+8*(seq-1));tx.bytes[0]=seq;tx.bytes[1]=1;
  assert(!efs_meta_execute_append(plan,&tx,&ops,kv));
  tx.bytes[1]=2;assert(!efs_meta_finish_append(kv,ino,plan->offset,EFS_META_APPEND_COMPLETED,&tx,&ops,kv));
  if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
  assert(efs_meta_append_prune_pending(kv,ino)==1);
  assert(efs_meta_append_prune_due(kv,ino)==(seq==8));
  assert(!efs_meta_append_result(kv,ino,8,&q,&off) && off==200+8*(seq-1));
 }
 q=identity(9,8);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan)==EFS_ERR_BUSY);
 unsigned removed=0;tx.bytes[0]=30;tx.bytes[1]=0;
 if(atomic) {
  struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,ino,&row));
  assert(efs_meta_apply_append_prune_atomic(kv,ino,gen+1,row.content_epoch)==EFS_ERR_STALE);
  assert(efs_meta_apply_append_prune_atomic(kv,ino,gen,row.content_epoch+1)==EFS_ERR_STALE);
  uint8_t key[EFS_KV_KEY_MAX];uint32_t kl;uint64_t version;
  assert(!efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,gen,200,key,&kl));
  assert(!efs_txn_ver_get(kv,key,kl,&version));
  struct efs_txn_parts parts={.n=1,.shard={efs_kv_inode_shard(ino)}};
  assert(!efs_txn_prepare_guard(kv,&tx,&parts,key,kl,version));
  assert(efs_meta_apply_append_prune_atomic(kv,ino,gen,row.content_epoch)==EFS_ERR_BUSY);
  assert(!efs_txn_resolve(kv,&tx,parts.shard[0],EFS_TXN_ABORT));
  if(!cold){assert(!efs_kv_mem_fail_next_batch(kv));assert(efs_meta_apply_append_prune_atomic(kv,ino,gen,row.content_epoch)==EFS_ERR_IO);}
  assert(efs_meta_append_prune_due(kv,ino)==1);
  assert(!efs_meta_apply_append_prune_atomic(kv,ino,gen,row.content_epoch));
  if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
  assert(!efs_meta_append_prune_pending(kv,ino));
  assert(!efs_meta_apply_append_prune_atomic(kv,ino,gen,row.content_epoch));
  uint64_t after;assert(!efs_txn_ver_get(kv,key,kl,&after) && after==version+1);
  /* Reservation receipt remains canonical after cleanup. */
  struct efs_opid_req old=identity(8,7);assert(!efs_meta_append_result(kv,ino,8,&old,&off)&&off==256);
 } else { assert(!efs_meta_prune_append(kv,ino,&tx,&ops,kv,&removed) && removed==8); }
 assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan) && plan->offset==264);
 tx.bytes[0]=31;assert(!efs_meta_execute_append(plan,&tx,&ops,kv));
 if(atomic) {struct efs_meta_row row;uint32_t open;assert(!efs_meta_apply_get_inode(kv,ino,&row));
  assert(!efs_meta_apply_append_prune_atomic(kv,ino,gen,row.content_epoch));
  assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)&&open==1);}

 tx.bytes[1]=1;assert(!efs_meta_finish_append(kv,ino,264,EFS_META_APPEND_COMPLETED,&tx,&ops,kv));
 assert(!efs_meta_append_prune_due(kv,ino));
 assert(!trunc_to(kv,ino,0));
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 assert(efs_meta_append_prune_due(kv,ino)==1);
 q=identity(10,9);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan)==EFS_ERR_BUSY);
 tx.bytes[0]=32;assert(!efs_meta_prune_append(kv,ino,&tx,&ops,kv,&removed) && removed==1);
 assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,plan) && plan->offset==0);
 free(plan);
 if(cold){
  efs_kv_lsm_close(kv);DIR *d=opendir(dir);assert(d);struct dirent *e;
  while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
  closedir(d);assert(!rmdir(dir));
 }else efs_kv_mem_free(kv);
 puts("bounded append bursts: eight DONE records, canonical replay, cold cuts, page retirement and truncate/reset cleanup PASS");
}

static void atomic_reservation(int cold)
{
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-atomic-append-XXXXXX");if(cold)assert(efs_test_mkdtemp(dir));
 struct efs_kv *kv=cold?efs_kv_lsm_open(dir,NULL):efs_kv_mem_create();assert(kv);
 efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,ino,&row));
 row.active_lanes=1;row.base_size=200;
 uint8_t ik[EFS_KV_KEY_MAX],iv[EFS_META_INO_BYTES];uint32_t ikl;
 assert(!efs_kv_key_inode(efs_kv_inode_shard(ino),ino,ik,&ikl));
 assert(!efs_meta_pack_inode(&row,iv,sizeof(iv)) && !efs_kv_put(kv,ik,ikl,iv,sizeof(iv)));
 struct efs_opid_req q=identity(1,0);uint32_t shard=efs_kv_inode_shard(ino);
 assert(!efs_session_create(kv,q.id.client_uuid,1) && !efs_session_register(kv,q.id.client_uuid,1,shard) &&
        !efs_session_establish(kv,shard,q.id.client_uuid,1));
 struct efs_meta_append_plan *p=malloc(sizeof(*p)),*decoded=malloc(sizeof(*decoded));assert(p && decoded);
 assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p) && p->parts.n==1 && p->offset==200);
 uint8_t *wire=malloc(EFS_META_APPEND_ATOMIC_MAX+1);assert(wire);uint32_t length=0;
 assert(efs_meta_append_atomic_encode(p,&q,wire,1,&length)==EFS_ERR_INVAL && length>1);
 assert(!efs_meta_append_atomic_encode(p,&q,wire,EFS_META_APPEND_ATOMIC_MAX,&length));
 struct efs_opid_req decoded_q;
 for(unsigned n=0;n<length;n++)assert(efs_meta_append_atomic_decode(wire,n,decoded,&decoded_q)==EFS_ERR_INVAL);
 assert(efs_meta_append_atomic_decode(wire,length+1,decoded,&decoded_q)==EFS_ERR_INVAL);
 assert(!efs_meta_append_atomic_decode(wire,length,decoded,&decoded_q));
 assert(decoded->offset==200 && decoded->count==p->count && !memcmp(&q,&decoded_q,sizeof(q)));
 /* Shared predicates and exact intents on every input refuse the entire batch. */
 struct efs_txid tx={{222}};
 for(unsigned i=0;i<p->count;i++) {
  uint64_t version;assert(!efs_txn_ver_get(kv,p->images[i].key,p->images[i].klen,&version));
  assert(!efs_txn_prepare_guard(kv,&tx,&p->parts,p->images[i].key,p->images[i].klen,version));
  assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_BUSY);
  assert(!efs_txn_decide(kv,shard,&tx,EFS_TXN_ABORT) && !efs_txn_resolve(kv,&tx,shard,EFS_TXN_ABORT));tx.bytes[1]++;
 }
 uint32_t open=99;assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open) && !open);
 assert(!efs_kv_put(kv,p->images[0].key,p->images[0].klen,p->images[0].expected,1));
 assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_STALE);
 assert(!efs_kv_put(kv,p->images[0].key,p->images[0].klen,p->images[0].expected,p->images[0].expected_len));
 if(!cold){assert(!efs_kv_mem_fail_next_batch(kv));assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_IO);}
 assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open) && !open);
 uint64_t off=999;assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_NOT_FOUND && off==999);
 struct efs_opid_req wrong=q;wrong.id.seq=2;
 assert(efs_meta_apply_append_atomic(kv,p,&wrong)==EFS_ERR_INVAL);
 uint64_t before_version=0,after_version=0;
 assert(!efs_txn_ver_get(kv,p->images[1].key,p->images[1].klen,&before_version));
 assert(!efs_meta_apply_append_atomic(kv,decoded,&decoded_q));
 assert(!efs_txn_ver_get(kv,p->images[1].key,p->images[1].klen,&after_version) && after_version==before_version+1);
 tx.bytes[0]=221;
 assert(efs_txn_prepare_guard(kv,&tx,&p->parts,p->images[1].key,p->images[1].klen,before_version)==EFS_ERR_STALE);
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 assert(!efs_meta_apply_append_atomic(kv,p,&q));
 assert(!efs_txn_ver_get(kv,p->images[1].key,p->images[1].klen,&after_version) && after_version==before_version+1);
 assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open) && open==1);
 assert(!efs_meta_append_result(kv,ino,8,&q,&off) && off==200);
 tx.bytes[0]=223;assert(!efs_meta_finish_append(kv,ino,200,EFS_META_APPEND_COMPLETED,&tx,&ops,kv));
 /* A delayed old image retains its canonical result after completion/cold cuts. */
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 assert(!efs_meta_apply_append_atomic(kv,p,&q));
 assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open) && !open);
 q=identity(2,1);assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p) && p->offset==208);
 assert(!efs_session_fence_local(kv,shard,q.id.client_uuid,2));
 assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_FENCED);
 free(wire);free(decoded);free(p);
 if(cold){efs_kv_lsm_close(kv);DIR *d=opendir(dir);assert(d);struct dirent *e;
  while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
  closedir(d);assert(!rmdir(dir));
 }else efs_kv_mem_free(kv);
 puts("atomic append: exact single-shard images, guarded conflict/no partial batch, canonical cold replay and revoked floors PASS");
}

static int completion_apply(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off,const struct efs_opid *id)
{
 struct efs_meta_row row;int rc=efs_meta_apply_get_inode(kv,ino,&row);if(rc)return rc;
 uint8_t key[EFS_KV_KEY_MAX],value[48];uint32_t kl,n=sizeof(value);
 rc=efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,row.generation,off,key,&kl);
 if(!rc)rc=efs_kv_get(kv,key,kl,value,&n);
 if(rc)return rc;
 assert(n==48);
 return efs_meta_apply_append_complete_atomic(kv,ino,gen,off,id,row.content_epoch,value);
}
static void atomic_completion(int cold)
{
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-complete-atomic-XXXXXX");if(cold)assert(efs_test_mkdtemp(dir));
 struct efs_kv *kv=cold?efs_kv_lsm_open(dir,NULL):efs_kv_mem_create();assert(kv);
 efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,ino,&row));
 row.active_lanes=1;row.base_size=200;
 uint8_t ik[EFS_KV_KEY_MAX],iv[EFS_META_INO_BYTES];uint32_t ikl;
 assert(!efs_kv_key_inode(efs_kv_inode_shard(ino),ino,ik,&ikl));
 assert(!efs_meta_pack_inode(&row,iv,sizeof(iv)) && !efs_kv_put(kv,ik,ikl,iv,sizeof(iv)));
 struct efs_opid_req q=identity(1,0);uint32_t shard=efs_kv_inode_shard(ino);
 assert(!efs_session_create(kv,q.id.client_uuid,1) && !efs_session_register(kv,q.id.client_uuid,1,shard) &&
        !efs_session_establish(kv,shard,q.id.client_uuid,1));
 struct efs_meta_append_plan *p=malloc(sizeof(*p));assert(p);
 for(unsigned i=0;i<2;i++) {
  q.id.seq=i+1;q.ack=i;
  assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
  assert(!efs_meta_apply_append_atomic(kv,p,&q));
 }
 uint8_t lane_key[EFS_KV_KEY_MAX],lane_value[EFS_OPID_VAL_MAX];uint32_t lane_kl,lane_vl=sizeof(lane_value);
 assert(!efs_kv_key_lane(shard,ino,gen,0,lane_key,&lane_kl));
 assert(!efs_kv_get(kv,lane_key,lane_kl,lane_value,&lane_vl));
 assert(!efs_kv_del(kv,lane_key,lane_kl));
 assert(efs_meta_append_completion_atomic_eligible(kv,ino,208)==EFS_ERR_BUSY);
 assert(completion_apply(kv,ino,gen,208,&q.id)==EFS_ERR_BUSY);
 assert(!efs_kv_put(kv,lane_key,lane_kl,lane_value,lane_vl));
 assert(efs_meta_append_completion_atomic_eligible(kv,ino,208)==1);
 assert(completion_apply(kv,ino,gen+1,208,&q.id)==EFS_ERR_STALE);
 struct efs_txid tx={{229}};struct efs_txn_parts parts={.n=1,.shard={shard}};
 uint64_t version;assert(!efs_txn_ver_get(kv,ik,ikl,&version));
 assert(!efs_txn_prepare_guard(kv,&tx,&parts,ik,ikl,version));
 assert(completion_apply(kv,ino,gen,208,&q.id)==EFS_ERR_BUSY);
 assert(!efs_txn_resolve(kv,&tx,shard,EFS_TXN_ABORT));
 uint8_t owner[EFS_KV_KEY_MAX],ov[EFS_SESS_LOCAL_VAL];uint32_t ol,vl=sizeof(ov);
 assert(!efs_kv_key_sess_local(shard,q.id.client_uuid,owner,&ol));
 assert(!efs_kv_get(kv,owner,ol,ov,&vl));tx.bytes[1]=1;
 assert(!efs_txn_prepare_excl_value(kv,&tx,&parts,owner,ol,ov,vl,EFS_TXN_PUT,ov,vl));
 assert(completion_apply(kv,ino,gen,208,&q.id)==EFS_ERR_BUSY);
 assert(!efs_txn_resolve(kv,&tx,shard,EFS_TXN_ABORT));
 if(!cold){assert(!efs_kv_mem_fail_next_batch(kv));assert(completion_apply(kv,ino,gen,208,&q.id)==EFS_ERR_IO);}
 uint32_t open;uint64_t frontier;
 assert(!efs_meta_apply_append_state(kv,ino,NULL,&frontier,&open) && open==2 && frontier==200);
 uint8_t binding_key[EFS_KV_KEY_MAX],binding[48];uint32_t binding_kl,binding_n=48;
 assert(!efs_kv_key_append_rsv(shard,ino,gen,200,binding_key,&binding_kl));
 assert(!efs_kv_get(kv,binding_key,binding_kl,binding,&binding_n));
 uint64_t binding_epoch=row.content_epoch;
 uint8_t wrong[48];memcpy(wrong,binding,48);wrong[43]^=1;
 assert(efs_meta_apply_append_complete_atomic(kv,ino,gen,200,&q.id,binding_epoch,wrong)==EFS_ERR_STALE);
 assert(efs_meta_apply_append_complete_atomic(kv,ino,gen,200,&q.id,binding_epoch+1,binding)==EFS_ERR_STALE);
 /* Out-of-order completion cannot advance over an unresolved reservation. */
 assert(!completion_apply(kv,ino,gen,208,&q.id));
 assert(!efs_meta_apply_append_state(kv,ino,NULL,&frontier,&open) && open==1 && frontier==200);
 /* A completed range still participates in an unresolved frontier. Atomic
  * cleanup must retain it while any reservation is OPEN. */
 assert(!efs_meta_apply_append_prune_atomic(kv,ino,gen,binding_epoch));
 assert(!completion_apply(kv,ino,gen,208,&q.id));
 assert(!efs_meta_apply_append_state(kv,ino,NULL,&frontier,&open) && open==1 && frontier==200);

 assert(!efs_txn_ver_get(kv,ik,ikl,&version));
 if(cold){efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);}
 assert(!completion_apply(kv,ino,gen,208,&q.id));
 uint64_t after;assert(!efs_txn_ver_get(kv,ik,ikl,&after));
 assert(after==version);
 assert(!completion_apply(kv,ino,gen,200,&q.id));
 assert(!efs_meta_apply_append_state(kv,ino,NULL,&frontier,&open) && !open);
 assert(!efs_meta_apply_get_inode(kv,ino,&row) && row.base_size==216);
 assert(!efs_txn_ver_get(kv,ik,ikl,&after) && after>version);
 tx.bytes[1]=2;assert(efs_txn_prepare_guard(kv,&tx,&parts,ik,ikl,version)==EFS_ERR_STALE);
 /* A queued old completion cannot consume a new reservation at the same offset. */
 assert(!efs_meta_apply_append_complete_atomic(kv,ino,gen,200,&q.id,binding_epoch,binding));
 assert(!trunc_to(kv,ino,200));
 unsigned removed;tx.bytes[1]=8;assert(!efs_meta_prune_append(kv,ino,&tx,&ops,kv,&removed) && removed==2);
 q.id.seq=3;q.ack=2;assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p) && p->offset==200);
 assert(!efs_meta_apply_append_atomic(kv,p,&q));
 assert(efs_meta_append_completion_atomic_eligible(kv,ino,200)==1);
 assert(efs_meta_apply_append_complete_atomic(kv,ino,gen,200,&q.id,binding_epoch,binding)==EFS_ERR_STALE);
 assert(!efs_meta_apply_get_inode(kv,ino,&row));
 assert(efs_meta_apply_append_complete_atomic(kv,ino,gen,200,&q.id,row.content_epoch,binding)==EFS_ERR_STALE);
 assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open) && open==1);
 assert(!completion_apply(kv,ino,gen,200,&q.id));
 /* A lane activation between routing and apply falls back without changes. */
 q.id.seq=4;q.ack=3;
 assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
 assert(!efs_meta_apply_append_atomic(kv,p,&q));
 assert(efs_meta_append_completion_atomic_eligible(kv,ino,208)==1);
 assert(!efs_meta_apply_activate_lanes(kv,ino,3));
 assert(efs_meta_append_completion_atomic_eligible(kv,ino,208)==0);
 assert(completion_apply(kv,ino,gen,208,&q.id)==EFS_ERR_BUSY);
 assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open) && open==1);
 tx.bytes[1]=3;assert(!efs_meta_finish_append_owned(kv,ino,208,EFS_META_APPEND_COMPLETED,&q.id,&tx,&ops,kv));
 assert(!efs_session_fence_local(kv,shard,q.id.client_uuid,2));
 assert(completion_apply(kv,ino,gen,208,&q.id)==EFS_ERR_FENCED);
 free(p);
 if(cold){efs_kv_lsm_close(kv);DIR*d=opendir(dir);assert(d);struct dirent*e;
  while((e=readdir(d))){if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
  closedir(d);assert(!rmdir(dir));
 }else efs_kv_mem_free(kv);
 puts("atomic completion: guarded session/generation, no partial failure, out-of-order frontier, cold replay, versions and cross-shard fallback PASS");
}


/* K132: the ATOMIC append entry rewrites the session row with its own bytes (the owner image).
 * Guards standing on that row protect those bytes and their version; an entry that changes
 * neither applies under them. An exclusive intent and a guard on any other input still refuse
 * it. A namespace version guard keeps its verdict. The image is captured from the row inside
 * the same apply (append_plan.c session_owner_capture), so "image differs from the row" cannot
 * be built through the public entry: the exact-bytes compare in append_atomic_prepare is
 * defence in depth, and the mutant that drops it is equivalent. */
static void atomic_owner_guard(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);
 efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,ino,&row));
 row.active_lanes=1;row.base_size=200;
 uint8_t ik[EFS_KV_KEY_MAX],iv[EFS_META_INO_BYTES];uint32_t ikl;
 assert(!efs_kv_key_inode(efs_kv_inode_shard(ino),ino,ik,&ikl));
 assert(!efs_meta_pack_inode(&row,iv,sizeof(iv)) && !efs_kv_put(kv,ik,ikl,iv,sizeof(iv)));
 struct efs_opid_req q=identity(1,0);uint32_t shard=efs_kv_inode_shard(ino);
 assert(!efs_session_create(kv,q.id.client_uuid,1) && !efs_session_register(kv,q.id.client_uuid,1,shard) &&
        !efs_session_establish(kv,shard,q.id.client_uuid,1));
 uint8_t ok[EFS_KV_KEY_MAX],ov[EFS_SESS_LOCAL_VAL];uint32_t okl,ovl=sizeof(ov);
 assert(!efs_kv_key_sess_local(shard,q.id.client_uuid,ok,&okl) && !efs_kv_get(kv,ok,okl,ov,&ovl) && ovl==sizeof(ov));
 struct efs_txn_parts parts={.n=1,.shard={shard}};
 struct efs_meta_append_plan *p=malloc(sizeof(*p));assert(p);
 uint64_t v0,v1;struct efs_txid a={{231}},b={{232}};

 /* 1. the session's own VALUE guards (appends, REPORT retires of other files) stand: the entry applies, and the
  *    row's version and the guards are untouched. */
 assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
 assert(!efs_txn_prepare_guard_value(kv,&a,&parts,ok,okl,ov,ovl) && !efs_txn_prepare_guard_value(kv,&b,&parts,ok,okl,ov,ovl));
 assert(!efs_txn_ver_get(kv,ok,okl,&v0));
 assert(!efs_meta_apply_append_atomic(kv,p,&q));
 assert(!efs_txn_ver_get(kv,ok,okl,&v1) && v1==v0);
 assert(efs_txn_key_guarded(kv,ok,okl)==EFS_ERR_BUSY); /* both guard records still stand */
 uint32_t open=0;assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open) && open==1);
 assert(!efs_txn_decide(kv,shard,&a,EFS_TXN_ABORT) && !efs_txn_resolve(kv,&a,shard,EFS_TXN_ABORT));
 assert(efs_txn_key_guarded(kv,ok,okl)==EFS_ERR_BUSY);
 assert(!efs_txn_decide(kv,shard,&b,EFS_TXN_ABORT) && !efs_txn_resolve(kv,&b,shard,EFS_TXN_ABORT));
 assert(!efs_txn_key_guarded(kv,ok,okl));

 /* 2. a namespace VERSION guard on the row, observed before the entry: the entry applies without a version bump,
  *    so the guard's predicate (version unchanged) still holds and its transaction commits as it would have. */
 q.id.seq=2;q.ack=1;assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
 a.bytes[1]=9;assert(!efs_txn_ver_get(kv,ok,okl,&v0));
 assert(!efs_txn_prepare_guard(kv,&a,&parts,ok,okl,v0));
 assert(!efs_meta_apply_append_atomic(kv,p,&q));
 assert(!efs_txn_ver_get(kv,ok,okl,&v1) && v1==v0);
 assert(!efs_txn_decide(kv,shard,&a,EFS_TXN_COMMIT) && !efs_txn_resolve(kv,&a,shard,EFS_TXN_COMMIT));
 assert(!efs_txn_key_guarded(kv,ok,okl));

 /* 3. nothing guards the row: the entry bumps its version exactly as before the change (a guard that observed the
  *    version earlier and is prepared later is STALE). */
 q.id.seq=3;q.ack=2;assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
 assert(!efs_txn_ver_get(kv,ok,okl,&v0));
 assert(!efs_meta_apply_append_atomic(kv,p,&q));
 assert(!efs_txn_ver_get(kv,ok,okl,&v1) && v1==v0+1);
 b.bytes[1]=1;assert(efs_txn_prepare_guard(kv,&b,&parts,ok,okl,v0)==EFS_ERR_STALE);

 /* 4. an exclusive intent on the row (utimens, CREATE with a pending lease in an older build, a foreign owner image) refuses. */
 q.id.seq=4;q.ack=3;assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
 a.bytes[1]=2;assert(!efs_txn_prepare_excl_value(kv,&a,&parts,ok,okl,ov,ovl,EFS_TXN_PUT,ov,ovl));
 assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_BUSY);
 /* the same transaction also holds a version guard on the row (CREATE: intent + namespace guard):
  * the guard must not hide the intent. */
 assert(!efs_txn_ver_get(kv,ok,okl,&v0) && !efs_txn_prepare_guard(kv,&a,&parts,ok,okl,v0));
 assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_BUSY);
 assert(!efs_txn_decide(kv,shard,&a,EFS_TXN_ABORT) && !efs_txn_resolve(kv,&a,shard,EFS_TXN_ABORT));

 /* 5. a guard on any OTHER input (inode row) still refuses, also while the session's own guard stands; a guard
  *    on ANOTHER session's row does not touch this row. */
 uint64_t iver;assert(!efs_txn_ver_get(kv,ik,ikl,&iver));
 a.bytes[1]=3;assert(!efs_txn_prepare_guard(kv,&a,&parts,ik,ikl,iver));
 assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_BUSY);
 assert(!efs_txn_decide(kv,shard,&a,EFS_TXN_ABORT) && !efs_txn_resolve(kv,&a,shard,EFS_TXN_ABORT));
 {struct efs_opid_req other=identity(1,0);other.id.client_uuid[0]=44;
  uint8_t xk[EFS_KV_KEY_MAX],xv[EFS_SESS_LOCAL_VAL];uint32_t xkl,xvl=sizeof(xv);
  assert(!efs_session_create(kv,other.id.client_uuid,1) && !efs_session_register(kv,other.id.client_uuid,1,shard) &&
         !efs_session_establish(kv,shard,other.id.client_uuid,1));
  assert(!efs_kv_key_sess_local(shard,other.id.client_uuid,xk,&xkl) && !efs_kv_get(kv,xk,xkl,xv,&xvl));
  a.bytes[1]=4;assert(!efs_txn_prepare_guard_value(kv,&a,&parts,xk,xkl,xv,xvl));
  assert(!efs_meta_apply_append_atomic(kv,p,&q));
  assert(!efs_txn_decide(kv,shard,&a,EFS_TXN_ABORT) && !efs_txn_resolve(kv,&a,shard,EFS_TXN_ABORT));}

 /* 6. a value guard stands first: the fence waits (BUSY), the entry applies, the fence still waits; a second
  *    entry under the same guard and the replay of one identity change neither the row nor the version. */
 struct efs_txid c={{233}};uint32_t open0,open1;
 q.id.seq=5;q.ack=4;assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
 assert(!efs_txn_prepare_guard_value(kv,&c,&parts,ok,okl,ov,ovl) && !efs_txn_ver_get(kv,ok,okl,&v0));
 assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open0));
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_ERR_BUSY);
 assert(!efs_meta_apply_append_atomic(kv,p,&q));
 assert(efs_session_fence_local(kv,shard,q.id.client_uuid,2)==EFS_ERR_BUSY);
 q.id.seq=6;q.ack=5;assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
 assert(!efs_meta_apply_append_atomic(kv,p,&q) && !efs_meta_apply_append_atomic(kv,p,&q));
 assert(!efs_txn_ver_get(kv,ok,okl,&v1) && v1==v0);
 assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open1) && open1==open0+2);
 assert(!efs_txn_decide(kv,shard,&c,EFS_TXN_ABORT) && !efs_txn_resolve(kv,&c,shard,EFS_TXN_ABORT));

 /* 7. a fence that lands first is FENCED for the entry, as before, also for a plan captured before it, and a
  *    guard on the post-fence bytes does not let the fenced epoch through. */
 q.id.seq=7;q.ack=6;assert(!efs_meta_capture_append(kv,ino,8,&q,decision,kv,p));
 assert(!efs_session_fence_local(kv,shard,q.id.client_uuid,2));
 c.bytes[1]=1;assert(efs_txn_prepare_guard_value(kv,&c,&parts,ok,okl,ov,ovl)==EFS_ERR_STALE);
 assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_FENCED);
 {uint8_t nv[EFS_SESS_LOCAL_VAL];uint32_t nvl=sizeof(nv);
  assert(!efs_kv_get(kv,ok,okl,nv,&nvl) && nvl==sizeof(nv));
  c.bytes[1]=2;assert(!efs_txn_prepare_guard_value(kv,&c,&parts,ok,okl,nv,nvl));
  assert(efs_meta_apply_append_atomic(kv,p,&q)==EFS_ERR_FENCED);
  assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open1) && open1==open0+2);}
 free(p);efs_kv_mem_free(kv);
 puts("atomic append owner image: applies under the session's own guards without a version bump, refuses exclusive intents and other inputs' guards, fenced sessions stay FENCED, keeps the bump when unguarded PASS");
}

/* D25: after a lazy shrink every lane lags the inode epoch. O_APPEND must
 * adopt them in its exact-image plan, place the reservation at the new EOF
 * and not count their superseded EOF claims. */
static void lagging_lanes(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen,e=0;
 fixture(kv,&ino,&gen);
 struct efs_meta_truncate_lazy t={0};struct efs_meta_row row;
 assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK);
 t.ino=ino;t.inode_gen=gen;t.expect_epoch=row.content_epoch;t.expect_base_size=row.base_size;
 t.size=50;t.kind=EFS_META_TRUNCATE_SHRINK;t.q=identity(7,0);
 assert(efs_meta_apply_truncate_lazy(kv,&t,&e)==EFS_OK && e==1);
 struct efs_meta_append_plan *a=malloc(sizeof(*a));assert(a);
 struct efs_opid_req q=identity(8,7);
 {int rc=efs_meta_capture_append(kv,ino,8,&q,decision,kv,a);if(rc||a->offset!=50)fprintf(stderr,"lagging capture rc=%d off=%llu\n",rc,(unsigned long long)a->offset);assert(rc==EFS_OK && a->offset==50);}
 struct efs_txid x={{0}};x.bytes[0]=77;
 assert(efs_meta_execute_append(a,&x,&ops,kv)==EFS_OK);
 uint64_t lane_epoch=0;
 assert(efs_meta_get_lane_epoch(kv,ino,gen,0,&lane_epoch)==EFS_OK && lane_epoch==1);
 assert(efs_meta_get_lane_epoch(kv,ino,gen,1,&lane_epoch)==EFS_OK && lane_epoch==1);
 free(a);efs_kv_mem_free(kv);
}
/* K205: every lane image of a reservation raises the row's append-bar counter, so the "once" PREPARE takes it in
 * either group, and a lane whose bar was set and cleared never returns to the captured bytes. */
static void k205_lane_counter(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen;
 fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *a=malloc(sizeof(*a)),*b=malloc(sizeof(*b));assert(a&&b);
 struct efs_opid_req q=identity(1,0);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK && a->count>4);
 for(unsigned i=4;i<a->count;i++) {
  struct efs_meta_append_image *m=&a->images[i];
  assert(m->expected_len==EFS_META_LANE_BYTES); /* the fixture's publications made both rows */
  assert(efs_meta_lane_value_raises(m->key,m->klen,m->expected,m->expected_len,m->value,m->new_len)==1);
 }
 /* The apply check refuses a counter that would wrap. */
 struct efs_txid t={{232}};
 *b=*a;memset(b->images[4].expected+88,0xff,8);memset(b->images[4].value+88,0,8);
 assert(efs_meta_execute_append(b,&t,&ops,kv)==EFS_ERR_INVAL);
 assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_OK);
 t.bytes[1]=1;assert(efs_meta_finish_append(kv,ino,200,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 for(unsigned i=4;i<a->count;i++) {
  struct efs_meta_append_image *m=&a->images[i];
  uint8_t now[EFS_META_LANE_BYTES];uint32_t n=sizeof(now);
  assert(!efs_kv_get(kv,m->key,m->klen,now,&n) && n==EFS_META_LANE_BYTES);
  assert(!memcmp(now,m->expected,88) && memcmp(now+88,m->expected+88,8)); /* only the counter moved */
  assert(memcmp(now+88,m->value+88,8)); /* the clear raised it too, past the reservation's own image */
  struct efs_txid late={{233}};late.bytes[1]=(uint8_t)i;
  assert(efs_txn_prepare_excl_value(kv,&late,&a->parts,m->key,m->klen,m->expected,m->expected_len,
                                    m->op,m->value,m->new_len)==EFS_ERR_STALE);
 }
 /* Capture refuses at the counter's end, and refuses a row of the old length. */
 struct efs_meta_append_image *m=&a->images[4];
 uint8_t now[EFS_META_LANE_BYTES];uint32_t n=sizeof(now);
 assert(!efs_kv_get(kv,m->key,m->klen,now,&n));
 q=identity(2,1);
 uint8_t full[EFS_META_LANE_BYTES];memcpy(full,now,sizeof(full));memset(full+88,0xff,8);
 assert(!efs_kv_put(kv,m->key,m->klen,full,sizeof(full)));
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_ERR_OVERFLOW);
 assert(!efs_kv_put(kv,m->key,m->klen,now,88));
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_ERR_PROTO);
 assert(!efs_kv_put(kv,m->key,m->klen,now,n));
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_OK);
 free(a);free(b);efs_kv_mem_free(kv);
 puts("append transaction: K205 lane bar counter PASS");
}
/* K114 fix 1: an APPEND (reserve or abandon) sent twice under one identity has
 * one effect, in every order a false cut can produce. The client maps the
 * repeat's EFS_OK to the first start offset (efs_client_rpc_append_reserve). */
static void k114_append_identity(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen,off=999,wm;uint32_t open;
 fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *a=malloc(sizeof(*a)),*b=malloc(sizeof(*b));assert(a&&b);
 struct efs_opid_req q=identity(1,0),other=identity(1,0);other.id.client_uuid[0]=43;
 struct efs_txid t={{231}};
 /* (iii) two copies of one reservation planned from the same state; the repeat
  * is applied first, the original plan is stale and does nothing. */
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK && a->offset==200 && a->count);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_OK && b->offset==200 && b->count);
 assert(efs_meta_execute_append(b,&t,&ops,kv)==EFS_OK);
 t.bytes[1]=1;assert(efs_meta_execute_append(a,&t,&ops,kv)!=EFS_OK);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==208 && open==1);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK && !a->count && a->offset==200);
 /* (i) the second copy after the first was applied: same offset, no effect. */
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_OK && off==200);
 /* (ii) the first reservation completes, another client appends between the
  * copies; the repeat still answers 200 and adds no extent. */
 t.bytes[1]=7;assert(efs_meta_finish_append(kv,ino,200,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_capture_append(kv,ino,8,&other,decision,kv,b)==EFS_OK && b->offset==208);
 t.bytes[1]=2;assert(efs_meta_execute_append(b,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_OK && !a->count && a->offset==200);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_OK && off==200);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==216 && open==1);
 /* The same identity with another length is refused, never a second extent. */
 assert(efs_meta_capture_append(kv,ino,9,&q,decision,kv,a)==EFS_ERR_INVAL);
 /* (iii) the client goes on and acknowledges seq 1: the late original is STALE. */
 t.bytes[1]=8;assert(efs_meta_finish_append(kv,ino,208,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 q=identity(2,1);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_OK && b->offset==216);
 t.bytes[1]=3;assert(efs_meta_execute_append(b,&t,&ops,kv)==EFS_OK);
 struct efs_opid_req late=identity(1,0);
 assert(efs_meta_capture_append(kv,ino,8,&late,decision,kv,a)==EFS_ERR_STALE);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==224 && open==1);
 /* Abandon: first copy retires, the repeat answers OK without retiring again,
  * a late reserve copy is STALE. */
 q=identity(3,2);assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_OK && b->offset==224);
 t.bytes[1]=4;assert(efs_meta_execute_append(b,&t,&ops,kv)==EFS_OK);
 unsigned retired=9;
 t.bytes[1]=5;assert(efs_meta_abandon_append(kv,ino,8,&q,&t,&ops,kv,&retired)==EFS_OK && retired==1);
 retired=9;t.bytes[1]=6;
 assert(efs_meta_abandon_append(kv,ino,8,&q,&t,&ops,kv,&retired)==EFS_OK && !retired);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,a)==EFS_ERR_STALE);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_STALE);
 assert(efs_meta_apply_check(kv)==EFS_OK);
 free(a);free(b);efs_kv_mem_free(kv);
}
/* K137: a foreign OPEN reservation is refused with its own code before any
 * receipt or reservation exists; the identity is then fenced by an abandon, so
 * a copy of the request that was planned or arrives later allocates nothing,
 * and a new identity allocates normally. Plain BUSY stays BUSY. */
/* K137 round 2: a probe is capture alone and leaves no trace; a repeated
 * abandon is idempotent; a copy applied before the fence becomes a hole. */
static void k137_probe_and_copies(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen,off=999,wm;uint32_t open;
 fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *a=malloc(sizeof(*a)),*b=malloc(sizeof(*b));assert(a&&b);
 struct efs_opid_req q=identity(1,0),foreign=identity(1,0);foreign.id.client_uuid[0]=43;
 struct efs_txid t={{241}};unsigned retired=9;
 assert(efs_meta_capture_append(kv,ino,8,&foreign,decision,kv,a)==EFS_OK);
 assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_OK);
 /* Polling under the hold: refused every time, no receipt, no state change. */
 for(unsigned i=0;i<50;i++) {
  struct efs_opid_req p=identity(10+i,0);
  assert(efs_meta_capture_append(kv,ino,8,&p,decision,kv,b)==EFS_ERR_FOREIGN_OPEN);
  assert(efs_meta_append_result(kv,ino,8,&p,&off)==EFS_ERR_NOT_FOUND);
 }
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==208 && open==1);
 /* Abandon replay (the first one applied, its reply was lost): OK again. */
 t.bytes[1]=1;assert(efs_meta_fence_append(kv,ino,8,&q,&t,&ops,kv,&retired)==EFS_OK && !retired);
 t.bytes[1]=2;assert(efs_meta_fence_append(kv,ino,8,&q,&t,&ops,kv,&retired)==EFS_OK && !retired);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_STALE);
 /* Copy 1 of r was refused; the other mount closes; copy 2 applies; only then
  * the fence arrives (review N2). Devel has no fence: the identity is kept and
  * the replay below returns the applied offset, no hole. The fence keeps the
  * copy too (retired=2, nothing changes) and the replay learns the same offset. */
 struct efs_opid_req r=identity(2,0);
 assert(efs_meta_capture_append(kv,ino,8,&r,decision,kv,b)==EFS_ERR_FOREIGN_OPEN);
 t.bytes[1]=3;assert(efs_meta_finish_append(kv,ino,200,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_capture_append(kv,ino,8,&r,decision,kv,b)==EFS_OK && b->offset==208);
 t.bytes[1]=4;assert(efs_meta_execute_append(b,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==216 && open==1);
 t.bytes[1]=5;assert(efs_meta_fence_append(kv,ino,8,&r,&t,&ops,kv,&retired)==EFS_OK && retired==2);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==216 && open==1); /* untouched */
 assert(efs_meta_append_result(kv,ino,8,&r,&off)==EFS_OK && off==208);
 assert(efs_meta_capture_append(kv,ino,8,&r,decision,kv,b)==EFS_OK && !b->count && b->offset==208); /* replay */
 t.bytes[1]=6;assert(efs_meta_fence_append(kv,ino,8,&r,&t,&ops,kv,&retired)==EFS_OK && retired==2); /* repeatable */
 /* The write completes in that region: nothing is a hole. */
 t.bytes[1]=7;assert(efs_meta_finish_append(kv,ino,208,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && !open);
 struct efs_opid_req n=identity(3,0);
 assert(efs_meta_capture_append(kv,ino,8,&n,decision,kv,b)==EFS_OK && b->offset==216);
 /* The final abandon of a failed write (no KEEP) still retires an applied copy. */
 t.bytes[1]=8;assert(efs_meta_execute_append(b,&t,&ops,kv)==EFS_OK);
 t.bytes[1]=9;assert(efs_meta_abandon_append(kv,ino,8,&n,&t,&ops,kv,&retired)==EFS_OK && retired==1);
 assert(efs_meta_apply_check(kv)==EFS_OK);
 free(a);free(b);efs_kv_mem_free(kv);
}
static void k137_foreign_open_fence(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino;uint64_t gen,off=999,wm;uint32_t open;
 fixture(kv,&ino,&gen);
 struct efs_meta_append_plan *a=malloc(sizeof(*a)),*b=malloc(sizeof(*b));assert(a&&b);
 struct efs_opid_req q=identity(1,0),foreign=identity(1,0);foreign.id.client_uuid[0]=43;
 struct efs_txid t={{241}};unsigned retired=9;
 assert(efs_meta_capture_append(kv,ino,8,&foreign,decision,kv,a)==EFS_OK && a->offset==200);
 assert(efs_meta_execute_append(a,&t,&ops,kv)==EFS_OK);
 /* Refused with the distinct code; nothing is stored for the identity. */
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_ERR_FOREIGN_OPEN);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_NOT_FOUND);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==208 && open==1);
 /* The other mount closes; a copy of q is planned from the free file... */
 t.bytes[1]=1;assert(efs_meta_finish_append(kv,ino,200,EFS_META_APPEND_COMPLETED,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_OK && b->offset==208);
 /* ...the client fences the identity before moving on... */
 t.bytes[1]=2;assert(efs_meta_fence_append(kv,ino,8,&q,&t,&ops,kv,&retired)==EFS_OK && !retired);
 /* ...so the planned copy cannot apply and a later one is STALE. */
 t.bytes[1]=3;assert(efs_meta_execute_append(b,&t,&ops,kv)!=EFS_OK);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_ERR_STALE);
 assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_STALE);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK);assert(!wm && !open); /* all closed: no reservation was allocated for q */
 /* The next identity allocates exactly once. */
 q=identity(2,0);
 assert(efs_meta_capture_append(kv,ino,8,&q,decision,kv,b)==EFS_OK && b->offset==208);
 t.bytes[1]=4;assert(efs_meta_execute_append(b,&t,&ops,kv)==EFS_OK);
 assert(efs_meta_apply_append_state(kv,ino,&wm,NULL,&open)==EFS_OK && wm==216 && open==1);
 assert(efs_meta_apply_check(kv)==EFS_OK);
 free(a);free(b);efs_kv_mem_free(kv);
}

/* K205: the append catch-up is sent again, so a copy can reach the apply after other things happened. These cases show
 * what a late copy does, with the REPORT it names already applied (the copy is built after it): rows, frontier, nopen,
 * watermark and the inode size read as before it. */
struct late_snap {uint64_t wm,frontier,size;uint32_t open;int state[4];};
static void late_snap(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,const uint64_t *offs,unsigned n,struct late_snap *s)
{
 struct efs_meta_stat st;memset(s,0,sizeof(*s));
 assert(!efs_meta_apply_append_state(kv,ino,&s->wm,&s->frontier,&s->open));
 assert(!efs_meta_apply_getattr(kv,ino,decision,kv,&st));s->size=st.size;
 for(unsigned i=0;i<n;i++) {
  uint8_t k[64],v[48];uint32_t kl=0,vl=sizeof(v);
  assert(!efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,gen,offs[i],k,&kl));
  int rc=efs_kv_get(kv,k,kl,v,&vl);
  s->state[i]=rc==EFS_ERR_NOT_FOUND?-1:v[44];assert(rc==EFS_OK||rc==EFS_ERR_NOT_FOUND);
 }
}
static struct efs_kv *late_kv(efs_ino_t *ino,uint64_t *gen)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);fixture(kv,ino,gen);
 struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,*ino,&row));
 row.active_lanes=1;row.base_size=200;
 uint8_t ik[EFS_KV_KEY_MAX],iv[EFS_META_INO_BYTES];uint32_t ikl;
 assert(!efs_kv_key_inode(efs_kv_inode_shard(*ino),*ino,ik,&ikl));
 assert(!efs_meta_pack_inode(&row,iv,sizeof(iv)) && !efs_kv_put(kv,ik,ikl,iv,sizeof(iv)));
 return kv;
}
static int late_open(struct efs_kv *kv,efs_ino_t ino,unsigned who,unsigned seq,uint64_t *off)
{
 static unsigned n;struct efs_txid t={{(uint8_t)(100+(++n&127)),1}};
 struct efs_opid_req q=identity(seq,seq-1);q.id.client_uuid[0]=(uint8_t)who;
 struct efs_meta_append_plan *p=malloc(sizeof(*p));assert(p);
 int rc=efs_meta_capture_append(kv,ino,8,&q,decision,kv,p);
 if(!rc)rc=efs_meta_execute_append(p,&t,&ops,kv);
 *off=rc?0:p->offset;free(p);return rc;
}
static int late_copy_as(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t epoch,uint64_t published,uint32_t limit,uint32_t session_epoch)
{
 struct efs_opid id={0};id.client_uuid[0]=42;id.session_epoch=session_epoch;
 return efs_meta_apply_append_catchup(kv,ino,gen,epoch,published,limit,&id);
}
static int late_copy(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t epoch,uint64_t published,uint32_t limit)
{
 return late_copy_as(kv,ino,gen,epoch,published,limit,1);
}
static void late_report(struct efs_kv *kv,efs_ino_t ino,uint64_t gen)
{
 struct efs_meta_pub pub=publication(ino,gen,2,208,30);assert(!efs_meta_apply_publish(kv,&pub));
}
static void late_finish(struct efs_kv *kv,efs_ino_t ino,uint64_t off,unsigned n)
{
 struct efs_txid t={{(uint8_t)(230+n)}};
 assert(!efs_meta_finish_append(kv,ino,off,EFS_META_APPEND_COMPLETED,&t,&ops,kv));
}
static void late_retire(struct efs_kv *kv,efs_ino_t ino,unsigned n)
{
 struct efs_opid id={0};id.client_uuid[0]=42;id.session_epoch=1;struct efs_txid t={{(uint8_t)(250+n)}};
 assert(!efs_meta_retire_append_barriers(kv,ino,&id,&t,&ops,kv));
}
static void late_catchup(void)
{
 efs_ino_t ino;uint64_t gen,a,b,c;struct late_snap x,y;struct efs_meta_row row;
 uint64_t offs[3];struct efs_txid t={{240}};
 /* (b) the same requester opens another append after the first copy: the REPORT put the lane at 208, so the new row
  * starts there, and the late copy, counted for 208, leaves it OPEN */
 struct efs_kv *kv=late_kv(&ino,&gen);assert(!efs_meta_apply_get_inode(kv,ino,&row));
 assert(!late_open(kv,ino,42,1,&a) && a==200);late_report(kv,ino,gen);
 assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));late_retire(kv,ino,1);late_finish(kv,ino,a,1);
 assert(!late_open(kv,ino,42,2,&b) && b==208);
 offs[0]=a;offs[1]=b;late_snap(kv,ino,gen,offs,2,&x);
 assert(x.state[0]==1 && x.state[1]==0 && x.open==1 && x.wm==216 && x.frontier==208);
 assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));
 late_snap(kv,ino,gen,offs,2,&y);assert(!memcmp(&x,&y,sizeof(x)));
 efs_kv_mem_free(kv);
 /* the other order: the second append is already OPEN when the copy, counted for one row, applies: BUSY, nothing changes */
 kv=late_kv(&ino,&gen);assert(!late_open(kv,ino,42,1,&a));late_report(kv,ino,gen);
 assert(!late_open(kv,ino,42,2,&b) && b==208);
 late_snap(kv,ino,gen,offs,2,&x);assert(x.state[0]==0 && x.state[1]==0 && x.open==2);
 assert(late_copy(kv,ino,gen,row.content_epoch,208,1)==EFS_ERR_BUSY);
 late_snap(kv,ino,gen,offs,2,&y);assert(!memcmp(&x,&y,sizeof(x)));
 efs_kv_mem_free(kv);
 /* (c) another client's append: refused (FOREIGN_OPEN) while the requester's row is OPEN; after the first copy and the retirement it
  * starts at 208, and the late copy leaves it OPEN */
 kv=late_kv(&ino,&gen);assert(!late_open(kv,ino,42,1,&a));late_report(kv,ino,gen);
 assert(late_open(kv,ino,43,1,&c)==EFS_ERR_FOREIGN_OPEN);
 assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));late_retire(kv,ino,2);
 assert(!late_open(kv,ino,43,1,&c) && c==208);
 offs[1]=c;late_snap(kv,ino,gen,offs,2,&x);assert(x.state[0]==1 && x.state[1]==0 && x.open==1 && x.wm==216);
 assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));
 late_snap(kv,ino,gen,offs,2,&y);assert(!memcmp(&x,&y,sizeof(x)));
 /* a copy counted past the other client's end completes none of its rows: they are not the requester's */
 assert(!late_copy(kv,ino,gen,row.content_epoch,216,1));
 late_snap(kv,ino,gen,offs,2,&y);assert(!memcmp(&x,&y,sizeof(x)));
 efs_kv_mem_free(kv);
 /* the same client's next session: its copy completes none of the rows of the earlier epoch */
 kv=late_kv(&ino,&gen);assert(!late_open(kv,ino,42,1,&a));late_report(kv,ino,gen);
 {uint32_t sh=efs_kv_inode_shard(ino);uint8_t u[16]={42};
  assert(!efs_session_create(kv,u,2) && !efs_session_register(kv,u,2,sh) && !efs_session_establish(kv,sh,u,2));}
 offs[0]=a;late_snap(kv,ino,gen,offs,1,&x);assert(x.state[0]==0 && x.open==1);
 assert(!late_copy_as(kv,ino,gen,row.content_epoch,208,1,2));
 late_snap(kv,ino,gen,offs,1,&y);assert(!memcmp(&x,&y,sizeof(x)));
 efs_kv_mem_free(kv);
 /* (d) a shrinking truncate after the first copy moves the content epoch: the late copy is STALE and changes nothing */
 kv=late_kv(&ino,&gen);assert(!late_open(kv,ino,42,1,&a));late_report(kv,ino,gen);
 assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));late_retire(kv,ino,3);
 assert(!trunc_to(kv,ino,100));
 offs[0]=a;late_snap(kv,ino,gen,offs,1,&x);
 assert(late_copy(kv,ino,gen,row.content_epoch,208,1)==EFS_ERR_STALE);
 late_snap(kv,ino,gen,offs,1,&y);assert(!memcmp(&x,&y,sizeof(x)));
 efs_kv_mem_free(kv);
 /* (f) the old leader's and the new leader's copy are the same bytes: applied twice, before and after the barriers
  * retire, the second leaves what the first did */
 for(int again=0;again<3;again++) {
  kv=late_kv(&ino,&gen);assert(!late_open(kv,ino,42,1,&a));late_report(kv,ino,gen);offs[0]=a;
  assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));late_snap(kv,ino,gen,offs,1,&x);
  assert(x.state[0]==1 && !x.open && x.frontier==208 && x.wm==208);
  if(again==1){assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));late_snap(kv,ino,gen,offs,1,&y);assert(!memcmp(&x,&y,sizeof(x)));}
  if(again==2){late_retire(kv,ino,4);late_snap(kv,ino,gen,offs,1,&x);
   assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));late_snap(kv,ino,gen,offs,1,&y);assert(!memcmp(&x,&y,sizeof(x)) && !y.wm);}
  efs_kv_mem_free(kv);
 }
 /* K191: the lane is at 208, so the release of the row at 200 is refused (a lane claims bytes past it): the row
  * becomes a hole, the next append starts at 208, and the late copy cannot complete it */
 kv=late_kv(&ino,&gen);assert(!late_open(kv,ino,42,1,&a));late_report(kv,ino,gen);
 assert(!efs_meta_finish_append(kv,ino,200,EFS_META_APPEND_ABORTED_HOLE,&t,&ops,kv));
 late_retire(kv,ino,5);
 assert(!late_open(kv,ino,42,2,&b) && b==208);
 offs[0]=a;offs[1]=b;late_snap(kv,ino,gen,offs,2,&x);assert(x.state[0]==1 && x.state[1]==0);
 assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));
 late_snap(kv,ino,gen,offs,2,&y);assert(!memcmp(&x,&y,sizeof(x)) && y.state[1]==0);
 efs_kv_mem_free(kv);
 /* The precondition, at the apply: with the lane still at 200 (the REPORT not published), a K191 release (abandon) and a
  * reopen at 200, a copy counted for 208 completes the new row. The host builds a copy only when every record of the
  * file in the REPORT is published, each of which raised the lane to the same host_size_claim (raft_host.c
  * host_report_resolve, host_report_file_held, host_pub_pack), so the lane is at the copy's end and the release above is
  * refused. The rule that keeps this unreachable: a K191 release cannot roll the watermark below a published end
  * (lanes_reach_past). If the apply ever refuses this copy, delete the case. */
 kv=late_kv(&ino,&gen);assert(!late_open(kv,ino,42,1,&a) && a==200);
 {unsigned retired=0;struct efs_opid_req fq=identity(1,0);
  assert(!efs_meta_abandon_append(kv,ino,8,&fq,&t,&ops,kv,&retired) && retired==1);}
 offs[0]=a;late_snap(kv,ino,gen,offs,1,&x);assert(x.state[0]==-1 && !x.open && !x.wm);
 assert(!late_open(kv,ino,42,2,&b) && b==200);
 late_snap(kv,ino,gen,offs,1,&x);assert(x.state[0]==0 && x.open==1);
 assert(!late_copy(kv,ino,gen,row.content_epoch,208,1));
 late_snap(kv,ino,gen,offs,1,&y);assert(y.state[0]==1 && !y.open);
 efs_kv_mem_free(kv);
 puts("append catch-up: a late or second copy leaves rows, frontier, nopen, watermark and size as they were PASS");
}
int main(int argc,char **argv)
{if(argc==2&&!strcmp(argv[1],"k114")){k114_append_identity();puts("append transaction: K114 identity sent twice, three orders PASS");return 0;}late_catchup();k114_append_identity();k137_foreign_open_fence();k137_probe_and_copies();atomic_owner_guard();atomic_completion(0);atomic_completion(1);bounded_completed_bursts(0,0);bounded_completed_bursts(1,0);bounded_completed_bursts(0,1);bounded_completed_bursts(1,1);atomic_reservation(0);atomic_reservation(1);caught_up(20000,0);caught_up(20000,1);caught_up(EFS_META_APPEND_CATCHUP_MAX,1);completion_batch_gaps();for(int cold=0;cold<2;cold++)for(int owned=0;owned<2;owned++)for(int reverse=0;reverse<2;reverse++)completion_batch(cold,owned,reverse,0);for(int cold=0;cold<2;cold++)completion_batch(cold,1,1,1);for(unsigned v=0;v<3;v++){receipt_capture_race(v,0);receipt_capture_race(v,1);}session_owned_completion(0);session_owned_completion(1);retired_append_receipts(0);retired_append_receipts(1);session_owned_append(0);session_owned_append(1);fenced_completion();lagging_lanes();k205_lane_counter();unit();bounds_and_pending();completion();close_completion();recovery(0);recovery(1);puts("append transaction: fixed EOF, exact lane/inode guards, conflict abort, lost COMMIT and partial resolution recovery PASS");return 0;}
