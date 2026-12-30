/* K15/W64 cleanup-append: a reservation granted with a lost reply is retired
 * through the real transaction apply path, decide-once. Fenced owner:
 * FENCED_HOLE through session cleanup. Live owner: explicit abandon of the
 * exact identity. The frontier advances, later appends proceed, a late
 * completion or replay is refused, and a completion already in the log is
 * never overtaken. */
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "efs/put_ticket.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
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
 for(unsigned i=0;i<p->n;++i){int rc=efs_txn_resolve(ctx,t,p->shard[i],d);if(rc)return rc;}
 return EFS_OK;
}
static const struct efs_meta_append_ops ops={prepare,decide,resolve};
/* COMMIT decided, participants not yet resolved: a completion in the log. */
static struct efs_txn_parts pending_parts;
static int decide_only(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{pending_parts=*p;assert(decide(ctx,t,p,d)==EFS_OK);return EFS_ERR_IO;}
static const struct efs_meta_append_ops lost_resolve={prepare,decide_only,resolve};

static struct efs_opid_req identity(unsigned char owner,unsigned seq,unsigned ack)
{struct efs_opid_req q={0};q.id.client_uuid[0]=owner;q.id.session_epoch=1;q.id.seq=seq;q.ack=ack;return q;}
static struct efs_meta_pub publication(efs_ino_t ino,uint64_t gen,unsigned ci,uint64_t end,unsigned candidate)
{
 struct efs_meta_pub p={0};p.ino=ino;p.inode_gen=gen;p.chunk_index=ci;
 p.new_size=end;p.now=100;p.candidate_gen=candidate;
 p.coding_profile_id=EFS_META_PROFILE_K2F1;
 for(unsigned i=0;i<EFS_NUM_FRAGMENTS;++i)p.ch.nodes[i]=i+1;
 return p;
}
/* EOF 200 on three active lanes; owners 42 and 43 established (K5). */
static struct efs_kv *fixture(efs_ino_t *ino,uint64_t *gen)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);
 struct efs_meta_attrs a={1,1,1};struct efs_meta_row row;
 assert(efs_meta_apply_init(kv,1)==EFS_OK);
 assert(efs_meta_apply_create_file(kv,&a,EFS_ROOT_INO,S_IFREG|0644,"file",ino)==EFS_OK);
 assert(efs_meta_apply_get_inode(kv,*ino,&row)==EFS_OK);*gen=row.generation;
 assert(efs_meta_apply_activate_lanes(kv,*ino,3)==EFS_OK);
 struct efs_meta_pub p=publication(*ino,*gen,0,100,10);
 assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
 p=publication(*ino,*gen,1,200,20);assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
 uint8_t uuid[16]={42};
 assert(efs_session_establish(kv,efs_kv_inode_shard(*ino),uuid,1)==EFS_OK);
 uuid[0]=43;assert(efs_session_establish(kv,efs_kv_inode_shard(*ino),uuid,1)==EFS_OK);
 return kv;
}
static uint8_t txn_seq;
static struct efs_txid next_tx(void){struct efs_txid t={{0}};t.bytes[0]=77;t.bytes[1]=++txn_seq;return t;}
/* Grant: the reservation commits; the caller drops the reply (lost). */
static uint64_t grant(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid_req *q)
{
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 assert(efs_meta_capture_append(kv,ino,8,q,decision,kv,plan)==EFS_OK);
 struct efs_txid t=next_tx();
 assert(efs_meta_execute_append_owned(kv,plan,q,&t,&ops,kv)==EFS_OK);
 uint64_t off=plan->offset;free(plan);return off;
}
static int try_reserve(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid_req *q,uint64_t *off)
{
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 int rc=efs_meta_capture_append(kv,ino,8,q,decision,kv,plan);
 if(rc==EFS_OK && plan->count) {
  struct efs_txid t=next_tx();rc=efs_meta_execute_append_owned(kv,plan,q,&t,&ops,kv);
 }
 if(off)*off=plan->offset;
 free(plan);return rc;
}
static void state(struct efs_kv *kv,efs_ino_t ino,uint32_t *open,uint64_t *size)
{
 uint64_t watermark=0,frontier=0;*open=0;
 int rc=efs_meta_apply_append_state(kv,ino,&watermark,&frontier,open);
 assert(rc==EFS_OK || rc==EFS_ERR_NOT_FOUND);
 struct efs_meta_stat st;assert(efs_meta_apply_getattr(kv,ino,decision,kv,&st)==EFS_OK);
 *size=st.size;
}
static int complete(struct efs_kv *kv,efs_ino_t ino,uint64_t off,const struct efs_opid_req *q)
{struct efs_txid t=next_tx();return efs_meta_finish_append_owned(kv,ino,off,EFS_META_APPEND_COMPLETED,&q->id,&t,&ops,kv);}
static int abandon(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid_req *q,unsigned *retired)
{struct efs_txid t=next_tx();return efs_meta_abandon_append(kv,ino,8,q,&t,&ops,kv,retired);}
static uint8_t row_outcome(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off)
{
 uint8_t key[EFS_KV_KEY_MAX],value[48];uint32_t kl,vl=sizeof(value);
 assert(efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,gen,off,key,&kl)==EFS_OK);
 assert(efs_kv_get(kv,key,kl,value,&vl)==EFS_OK && vl==48 && value[44]==1);
 return value[45];
}

/* The row at off, DONE or OPEN, is there. */
static int row_there(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off)
{
 uint8_t key[EFS_KV_KEY_MAX],value[48];uint32_t kl,vl=sizeof(value);
 assert(efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,gen,off,key,&kl)==EFS_OK);
 return efs_kv_get(kv,key,kl,value,&vl)==EFS_OK;
}
static void row_body(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off,uint8_t body[48])
{
 uint8_t key[EFS_KV_KEY_MAX];uint32_t kl,vl=48;
 assert(efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,gen,off,key,&kl)==EFS_OK);
 assert(efs_kv_get(kv,key,kl,body,&vl)==EFS_OK && vl==48);
}
static uint64_t watermark_of(struct efs_kv *kv,efs_ino_t ino)
{
 uint64_t watermark=0,frontier=0;uint32_t open=0;
 int rc=efs_meta_apply_append_state(kv,ino,&watermark,&frontier,&open);
 assert(rc==EFS_OK || rc==EFS_ERR_NOT_FOUND);return watermark;
}
static int fenced_step(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off,const struct efs_opid_req *q)
{struct efs_txid t=next_tx();return efs_meta_finish_append_fenced(kv,ino,gen,off,q->id.client_uuid,1,&t,&ops,kv,&append_wait);}
/* The row the session cleanup would finish next (0: none). */
static uint64_t next_row(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid_req *q)
{
 efs_ino_t sel;uint64_t sgen,soff=0;unsigned found=0;
 assert(efs_meta_append_session_next(kv,efs_kv_inode_shard(ino),q->id.client_uuid,1,&sel,&sgen,&soff,&found)==EFS_OK);
 assert(!found || sel==ino);return found?soff:0;
}

/* K625/D256: at the last close() on a full store the mount gives its OPEN reservations back. One call takes the
 * highest one of this session and this file granted before the CLOSE (seq below the CLOSE's), while the session is
 * ACTIVE at that epoch; NOT_FOUND: none left. */
static int give_back(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,const struct efs_opid_req *close_q)
{struct efs_txid t=next_tx();uint64_t last=UINT64_MAX;return efs_meta_give_back_append(kv,ino,gen,&close_q->id,&last,&t,&ops,kv,&append_wait);}
static void given_back(void)
{
 efs_ino_t ino,other;uint64_t gen,size;uint32_t open;struct efs_kv *kv=fixture(&ino,&gen);
 struct efs_opid_req a=identity(42,1,0),a2=identity(42,2,0),a3=identity(42,3,0),b=identity(43,4,0);
 struct efs_opid_req close_a=identity(42,5,0),later=identity(42,9,0);
 /* No open reservation: nothing to do. */
 assert(give_back(kv,ino,gen,&close_a)==EFS_ERR_NOT_FOUND);
 uint64_t low=grant(kv,ino,&a),high=grant(kv,ino,&a2);assert(low==200 && high==208);
 /* Another session's CLOSE touches none of them. */
 assert(give_back(kv,ino,gen,&b)==EFS_ERR_NOT_FOUND && row_there(kv,ino,gen,high));
 /* Highest first, and the size never grows. */
 assert(give_back(kv,ino,gen,&close_a)==EFS_OK && !row_there(kv,ino,gen,high) && row_there(kv,ino,gen,low));
 assert(give_back(kv,ino,gen,&close_a)==EFS_OK && !row_there(kv,ino,gen,low));
 state(kv,ino,&open,&size);assert(!open && size==200 && !watermark_of(kv,ino));
 /* The same CLOSE again. */
 assert(give_back(kv,ino,gen,&close_a)==EFS_ERR_NOT_FOUND);
 /* A reservation made after a reopen, past the CLOSE's sequence, stays. */
 uint64_t off=grant(kv,ino,&later);
 assert(give_back(kv,ino,gen,&close_a)==EFS_ERR_NOT_FOUND && row_there(kv,ino,gen,off));
 /* Another file of the same session stays. */
 struct efs_meta_attrs at={1,1,1};struct efs_meta_row row;
 assert(efs_meta_apply_create_file(kv,&at,EFS_ROOT_INO,S_IFREG|0644,"other",&other)==EFS_OK);
 assert(efs_meta_apply_get_inode(kv,other,&row)==EFS_OK);
 assert(efs_session_establish(kv,efs_kv_inode_shard(other),a3.id.client_uuid,1)!=EFS_ERR_PROTO);
 uint64_t there=grant(kv,other,&a3);
 assert(give_back(kv,ino,gen,&close_a)==EFS_ERR_NOT_FOUND && row_there(kv,other,row.generation,there));
 /* A superseded epoch gets no give-back: the fence's way, as before. */
 assert(efs_session_fence_local(kv,efs_kv_inode_shard(other),a3.id.client_uuid,2)==EFS_OK);
 int rc=give_back(kv,other,row.generation,&close_a);
 assert(rc!=EFS_OK && rc!=EFS_ERR_NOT_FOUND && row_there(kv,other,row.generation,there));
 assert(efs_meta_apply_check(kv)==EFS_OK);
 efs_kv_mem_free(kv);
}
/* K625: a take-back that answers OK and leaves the row OPEN ends the caller's loop with BUSY. */
static int no_prepare(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                      const struct efs_meta_append_image *q){(void)ctx;(void)t;(void)p;(void)q;return EFS_OK;}
static int no_end(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{(void)ctx;(void)t;(void)p;(void)d;return EFS_OK;}
static void given_back_no_progress(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 struct efs_opid_req a=identity(42,1,0),close_a=identity(42,5,0);
 const struct efs_meta_append_ops nothing={no_prepare,no_end,no_end};
 assert(grant(kv,ino,&a)==200);
 int rc=EFS_OK,calls=0;uint64_t last=UINT64_MAX;
 while(rc==EFS_OK && calls<8) { /* the server's loop, bounded here */
  struct efs_txid t=next_tx();calls++;
  rc=efs_meta_give_back_append(kv,ino,gen,&close_a.id,&last,&t,&nothing,kv,&append_wait);
 }
 if(rc!=EFS_ERR_BUSY){fprintf(stderr,"give_back_no_progress: rc=%d after %d calls\n",rc,calls);abort();}
 assert(calls==2 && row_there(kv,ino,gen,200));
 efs_kv_mem_free(kv);
}
/* K625 h: a copy of a REPORT of the appended bytes, answered BUSY by the append bar, arrives after the give-back.
 * The mount rejects the ticket first (reject 1), or finds it already retired (2): STALE, nothing stored. Without
 * that it is stored (the red). */
static void late_copy(int reject)
{
 efs_ino_t ino;uint64_t gen,size;uint32_t open;struct efs_kv *kv=fixture(&ino,&gen);
 struct efs_opid_req a=identity(42,1,0),close_a=identity(42,5,0);
 assert(grant(kv,ino,&a)==200);assert(grant(kv,ino,&(struct efs_opid_req){.id={.client_uuid={42},.session_epoch=1,.seq=2}})==208);
 struct efs_meta_pub p=publication(ino,gen,0,224,0);p.expected_gen=10; /* the chunk that holds the appended bytes */
 p.ticketed=1;p.fresh_object=1;p.put_fragment_len=32;p.put_member_mask=(1u<<EFS_NUM_FRAGMENTS)-1;
 p.put_id.client_uuid[0]=42;p.put_id.session_epoch=1;p.put_id.seq=3;p.publication_id=p.put_id;
 p.candidate_gen=efs_meta_candidate_gen(p.put_id.client_uuid,1,3,0,0);
 for(unsigned i=0;i<EFS_NUM_FRAGMENTS;i++)memset(p.ch.checksums[i],i+1,EFS_SUM_SIZE);
 struct efs_put_ticket t;
 int est=efs_session_establish(kv,efs_kv_lane_shard(ino,0),a.id.client_uuid,1);assert(est==EFS_OK || est==EFS_ERR_EXIST);
 assert(efs_put_ticket_from_pub(&p,&t)==EFS_OK);
 int admitted=efs_put_ticket_admit(kv,&t);
 if(admitted!=EFS_OK){fprintf(stderr,"late_copy: admit rc=%d\n",admitted);abort();}
 int bar=efs_meta_apply_publish(kv,&p); /* claims past the bar: BUSY, no receipt, the ticket stays admitted */
 if(bar!=EFS_ERR_BUSY){fprintf(stderr,"late_copy: first publish rc=%d\n",bar);abort();}
 if(reject)assert(efs_put_ticket_reject_only(kv,&t)==EFS_OK);
 if(reject==2){uint32_t st=0;assert(efs_put_ticket_settle(kv,&t)==EFS_OK && efs_put_ticket_get(kv,&t,&st)==EFS_ERR_STALE);}
 while(give_back(kv,ino,gen,&close_a)==EFS_OK){}
 state(kv,ino,&open,&size);assert(!open && size==200);
 int rc=efs_meta_apply_publish(kv,&p);
 state(kv,ino,&open,&size);
 if(reject)assert(rc==EFS_ERR_STALE && size==200);
 else assert(rc==EFS_OK && size==224);
 efs_kv_mem_free(kv);
}

/* Grant, lose the reply, fence the session: the owner can never publish, so the
 * unpublished tail is released (K191): size unchanged, the offset granted again. */
static void fenced_lost_reply(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t shard=efs_kv_inode_shard(ino),open;uint64_t size,off2;
 struct efs_opid_req a=identity(42,1,0),b=identity(43,1,0);
 uint64_t off=grant(kv,ino,&a);assert(off==200);
 state(kv,ino,&open,&size);assert(open==1 && size==200);
 /* The stranded reservation blocks every other appender. */
 assert(try_reserve(kv,ino,&b,NULL)==EFS_ERR_FOREIGN_OPEN);
 /* Session still established: no cleanup authority yet. */
 assert(fenced_step(kv,ino,gen,off,&a)==EFS_ERR_BUSY);
 uint8_t body[48];row_body(kv,ino,gen,off,body); /* the OPEN image the owner captured */
 assert(efs_session_fence_local(kv,shard,a.id.client_uuid,2)==EFS_OK);
 assert(next_row(kv,ino,&a)==off);
 assert(fenced_step(kv,ino,gen,off,&a)==EFS_OK);
 assert(!row_there(kv,ino,gen,off) && !watermark_of(kv,ino));
 state(kv,ino,&open,&size);assert(!open && size==200);
 assert(!next_row(kv,ino,&a));
 /* A repeated step finds no row and changes nothing. */
 assert(fenced_step(kv,ino,gen,off,&a)==EFS_ERR_NOT_FOUND);
 /* The range is granted again; the fenced owner never touches the new row. */
 assert(try_reserve(kv,ino,&b,&off2)==EFS_OK && off2==200);
 assert(efs_meta_apply_append_complete_atomic(kv,ino,gen,off,&a.id,0,body)==EFS_ERR_FENCED);
 assert(fenced_step(kv,ino,gen,off,&a)==EFS_ERR_STALE);
 assert(complete(kv,ino,off2,&b)==EFS_OK);
 state(kv,ino,&open,&size);assert(!open && size==208);
 assert(efs_meta_apply_check(kv)==EFS_OK);
 efs_kv_mem_free(kv);
}

/* Several rows of a fenced owner: highest first, so each is the tail in turn.
 * One with something published in its range stays a hole, as do those below. */
static void fenced_rows_highest_first(void)
{
 for(int published=0;published<2;++published) {
  efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
  uint32_t shard=efs_kv_inode_shard(ino),open;uint64_t size;
  struct efs_opid_req a=identity(42,1,0),a2=identity(42,2,0),a3=identity(42,3,0);
  assert(grant(kv,ino,&a)==200 && grant(kv,ino,&a2)==208 && grant(kv,ino,&a3)==216);
  if(published) { /* bytes of the lowest range reach the file */
   struct efs_meta_pub p=publication(ino,gen,2,204,30);assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
  }
  assert(efs_session_fence_local(kv,shard,a.id.client_uuid,2)==EFS_OK);
  assert(next_row(kv,ino,&a)==216 && fenced_step(kv,ino,gen,216,&a)==EFS_OK);
  assert(watermark_of(kv,ino)==216);
  assert(next_row(kv,ino,&a)==208 && fenced_step(kv,ino,gen,208,&a)==EFS_OK);
  assert(watermark_of(kv,ino)==208 && !row_there(kv,ino,gen,208));
  assert(next_row(kv,ino,&a)==200 && fenced_step(kv,ino,gen,200,&a)==EFS_OK);
  if(published) assert(row_outcome(kv,ino,gen,200)==EFS_META_APPEND_FENCED_HOLE);
  else assert(!row_there(kv,ino,gen,200));
  state(kv,ino,&open,&size);assert(!open && size==(published?208:200));
  assert(!next_row(kv,ino,&a) && efs_meta_apply_check(kv)==EFS_OK);
  efs_kv_mem_free(kv);
 }
}

/* Grant, lose the reply, the live owner abandons the exact identity: the
 * unpublished tail is released (K191). */
static void abandoned_lost_reply(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t open;uint64_t size,off2=0;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0),b=identity(43,1,0);
 uint64_t off=grant(kv,ino,&a);assert(off==200);
 assert(try_reserve(kv,ino,&b,NULL)==EFS_ERR_FOREIGN_OPEN);
 /* Wrong length names a different operation. */
 struct efs_txid t=next_tx();
 assert(efs_meta_abandon_append(kv,ino,9,&a,&t,&ops,kv,&retired)==EFS_ERR_INVAL && !retired);
 uint8_t body[48];row_body(kv,ino,gen,off,body);
 assert(abandon(kv,ino,&a,&retired)==EFS_OK && retired==1);
 assert(!row_there(kv,ino,gen,off) && !watermark_of(kv,ino));
 state(kv,ino,&open,&size);assert(!open && size==200);
 /* A completion captured before the release finds no row. */
 assert(efs_meta_apply_append_complete_atomic(kv,ino,gen,off,&a.id,0,body)==EFS_ERR_STALE);
 assert(try_reserve(kv,ino,&b,&off2)==EFS_OK && off2==200);
 assert(efs_meta_apply_append_complete_atomic(kv,ino,gen,off,&a.id,0,body)==EFS_ERR_STALE);
 /* The receipt says retired: a late copy of the reserve never learns an offset
  * and never allocates again, and a replayed abandon leaves b's row alone. */
 uint64_t got=999;
 assert(efs_meta_append_result(kv,ino,8,&a,&got)==EFS_ERR_STALE && got==999);
 assert(try_reserve(kv,ino,&a,NULL)==EFS_ERR_STALE);
 assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&a,decision,kv,&got)==EFS_ERR_STALE && got==999);
 assert(abandon(kv,ino,&a,&retired)==EFS_OK && !retired); /* exact replay */
 /* Delayed reserve: the abandon lands first, the reserve can never apply. */
 struct efs_opid_req late=identity(42,2,1);
 assert(abandon(kv,ino,&late,&retired)==EFS_OK && !retired);
 assert(try_reserve(kv,ino,&late,NULL)==EFS_ERR_STALE);
 assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&late,decision,kv,&got)==EFS_ERR_STALE);
 state(kv,ino,&open,&size);assert(open==1 && size==200); /* only b's reservation */
 /* The owner's next identity still appends normally. */
 struct efs_opid_req next=identity(42,3,2);
 assert(complete(kv,ino,off2,&b)==EFS_OK);
 uint64_t off3=0;assert(try_reserve(kv,ino,&next,&off3)==EFS_OK && off3==208);
 assert(complete(kv,ino,off3,&next)==EFS_OK);
 state(kv,ino,&open,&size);assert(!open && size==216);
 /* A fenced owner is cleaned by session cleanup, not by abandon. */
 assert(efs_session_fence_local(kv,efs_kv_inode_shard(ino),a.id.client_uuid,2)==EFS_OK);
 struct efs_opid_req fenced=identity(42,4,3);
 assert(abandon(kv,ino,&fenced,&retired)==EFS_ERR_FENCED && !retired);
 efs_kv_mem_free(kv);
}

/* A reservation behind the abandoned one: the first stays a hole. In order from
 * the top, both go. A release lowers the lane bars to the new watermark. */
static void abandon_order(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t open;uint64_t size;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0),a2=identity(42,2,0);
 assert(grant(kv,ino,&a)==200 && grant(kv,ino,&a2)==208);
 assert(abandon(kv,ino,&a,&retired)==EFS_OK && retired==1);
 assert(row_outcome(kv,ino,gen,200)==EFS_META_APPEND_ABORTED_HOLE);
 state(kv,ino,&open,&size);assert(open==1 && size==208 && watermark_of(kv,ino)==216);
 assert(abandon(kv,ino,&a2,&retired)==EFS_OK && retired==1);
 state(kv,ino,&open,&size);assert(!open && size==208 && !row_there(kv,ino,gen,208));
 efs_kv_mem_free(kv);

 kv=fixture(&ino,&gen);
 a=identity(42,1,0);a2=identity(42,2,0);
 assert(grant(kv,ino,&a)==200 && grant(kv,ino,&a2)==208);
 assert(abandon(kv,ino,&a2,&retired)==EFS_OK && retired==1);
 state(kv,ino,&open,&size);assert(open==1 && size==200 && watermark_of(kv,ino)==208);
 struct efs_meta_pub p=publication(ino,gen,2,212,30);
 assert(efs_meta_apply_publish(kv,&p)==EFS_ERR_BUSY); /* past the new watermark */
 assert(abandon(kv,ino,&a,&retired)==EFS_OK && retired==1);
 state(kv,ino,&open,&size);assert(!open && size==200 && !watermark_of(kv,ino));
 assert(efs_meta_apply_check(kv)==EFS_OK);
 efs_kv_mem_free(kv);
}

/* Anything published in the range: never taken back. */
static void published_range_stays(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t open;uint64_t size,off2=0;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0),b=identity(43,1,0);
 assert(grant(kv,ino,&a)==200);
 struct efs_meta_pub p=publication(ino,gen,2,201,30);assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
 assert(abandon(kv,ino,&a,&retired)==EFS_OK && retired==1);
 assert(row_outcome(kv,ino,gen,200)==EFS_META_APPEND_ABORTED_HOLE);
 state(kv,ino,&open,&size);assert(!open && size==208);
 assert(try_reserve(kv,ino,&b,&off2)==EFS_OK && off2==208);
 efs_kv_mem_free(kv);
}

/* A tail that cannot be released stays a hole, and with an earlier row open that hole takes no lane row: another
 * writer's REPORT is not held up by it. */
static unsigned lane_images;
static int prepare_count_lanes(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                               const struct efs_meta_append_image *q)
{
 lane_images+=q->klen>2&&q->key[2]==EFS_KV_KIND_LANE;
 return prepare(ctx,t,p,q);
}
static void published_tail_hole_takes_no_lane(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t open;uint64_t size;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0),b=identity(42,2,0);
 assert(grant(kv,ino,&a)==200 && grant(kv,ino,&b)==208);
 struct efs_meta_pub p=publication(ino,gen,2,209,30);assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
 const struct efs_meta_append_ops counting={prepare_count_lanes,decide,resolve};
 struct efs_txid t=next_tx();
 assert(efs_meta_abandon_append(kv,ino,8,&b,&t,&counting,kv,&retired)==EFS_OK && retired==1);
 assert(row_outcome(kv,ino,gen,208)==EFS_META_APPEND_ABORTED_HOLE);
 state(kv,ino,&open,&size);assert(open==1 && size==200 && watermark_of(kv,ino)==216); /* a is still open below */
 assert(!lane_images);
 efs_kv_mem_free(kv);
}

/* A publication into the range between the plan and its PREPARE aborts the
 * release; the retry sees it and leaves a hole. */
static struct efs_meta_pub race_pub;static int race_armed;
static int prepare_after_publish(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                                 const struct efs_meta_append_image *q)
{
 if(race_armed){race_armed=0;assert(efs_meta_apply_publish(ctx,&race_pub)==EFS_OK);}
 return prepare(ctx,t,p,q);
}
static void publish_races_release(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t open;uint64_t size;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0);
 assert(grant(kv,ino,&a)==200);
 race_pub=publication(ino,gen,2,204,30);race_armed=1;
 const struct efs_meta_append_ops racing={prepare_after_publish,decide,resolve};
 struct efs_txid t=next_tx();
 int rc=efs_meta_abandon_append(kv,ino,8,&a,&t,&racing,kv,&retired);
 assert(rc!=EFS_OK && !retired && !race_armed);
 state(kv,ino,&open,&size);assert(open==1 && watermark_of(kv,ino)==208);
 assert(abandon(kv,ino,&a,&retired)==EFS_OK && retired==1);
 state(kv,ino,&open,&size);assert(!open && size==208);
 efs_kv_mem_free(kv);
}

/* A chunk publication of owner 42 with its PUT ticket admitted; end is the size it would publish. try_stage stages
 * it on its lane shard, undecided, and answers what that PREPARE answers. */
static struct efs_txid stage_tx;static uint32_t stage_shard;
static struct efs_opid stage_session;static struct efs_meta_pub stage_pub;
static void admit_stage(struct efs_kv *kv,efs_ino_t ino,uint64_t end)
{
 struct efs_meta_row row;struct efs_meta_chunk old;struct efs_put_ticket ticket;
 struct efs_opid session={0};
 session.client_uuid[0]=42;session.session_epoch=1;session.seq=9;
 assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK && efs_meta_apply_get_chunk(kv,ino,1,&old)==EFS_OK);
 struct efs_meta_pub p=publication(ino,row.generation,1,end,0);
 p.candidate_gen=efs_meta_candidate_gen(session.client_uuid,1,session.seq,1,0);p.expected_gen=old.generation;
 p.content_epoch=row.content_epoch;p.mtime_gen=row.mtime_gen;p.lane_local=1;p.fresh_object=1;
 p.ticketed=1;p.put_id=session;p.publication_id=session;p.put_fragment_len=EFS_DEFAULT_CHUNK_SIZE/2;
 p.put_member_mask=7;
 stage_shard=efs_kv_lane_shard(ino,1);
 assert(efs_session_establish(kv,stage_shard,session.client_uuid,1)==EFS_OK);
 assert(efs_put_ticket_from_pub(&p,&ticket)==EFS_OK && efs_put_ticket_admit(kv,&ticket)==EFS_OK);
 stage_session=session;stage_pub=p;
}
static int try_stage(struct efs_kv *kv)
{
 uint8_t key[EFS_KV_KEY_MAX],pay[EFS_PUB_STAGE_PREPARE_LEN]={0};uint32_t kl;
 efs_ino_t ino=stage_pub.ino;
 struct efs_txn_parts parts={.n=2,.shard={efs_kv_inode_shard(ino),stage_shard}};
 stage_tx=next_tx();
 assert(efs_meta_pub_stage_encode(&stage_pub,&stage_session,pay)==EFS_OK);
 assert(efs_kv_key_chunk(stage_shard,ino,stage_pub.inode_gen,1,1,key,&kl)==EFS_OK);
 return efs_txn_apply_prepare(kv,EFS_TXN_PUBLISH,&stage_tx,&parts,key,kl,pay,sizeof(pay));
}
static int stage_armed,stage_late;
static int prepare_after_stage(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                               const struct efs_meta_append_image *q)
{
 if(stage_armed){stage_armed=0;assert(try_stage(ctx)==EFS_OK);}
 return prepare(ctx,t,p,q);
}
static int decide_after_stage(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{
 if(stage_late){stage_late=0;assert(try_stage(ctx)==EFS_ERR_BUSY);}
 return decide(ctx,t,p,d);
}
/* A publication staged past a reservation can still apply: that range stays a hole, and its commit applies. One that
 * lands between the plan and the PREPAREs aborts the attempt; once the lanes are prepared none can be staged; one
 * that ends at the reservation or below does not matter. */
static void staged_publication_keeps_range(void)
{
 for(int c=0;c<4;c++) {
  efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
  uint32_t open;uint64_t size;unsigned retired=9;
  struct efs_opid_req a=identity(42,1,0);
  assert(grant(kv,ino,&a)==200);
  admit_stage(kv,ino,c==2?200:204);stage_armed=c==1;stage_late=c==3;
  if(c==0 || c==2)assert(try_stage(kv)==EFS_OK);
  const struct efs_meta_append_ops staging={prepare_after_stage,decide_after_stage,resolve};
  struct efs_txid t=next_tx();
  int rc=efs_meta_abandon_append(kv,ino,8,&a,&t,&staging,kv,&retired);
  if(c==1) {
   assert(rc==EFS_ERR_BUSY && !retired && !stage_armed);
   state(kv,ino,&open,&size);assert(open==1 && watermark_of(kv,ino)==208);
   rc=abandon(kv,ino,&a,&retired);
  }
  assert(rc==EFS_OK && retired==1 && !stage_late);
  state(kv,ino,&open,&size);
  if(c<2) {
   assert(!open && size==208 && row_outcome(kv,ino,gen,200)==EFS_META_APPEND_ABORTED_HOLE);
  } else assert(!open && size==200 && !row_there(kv,ino,gen,200));
  if(c!=3)assert(efs_meta_apply_txn_resolve(kv,&stage_tx,stage_shard,EFS_TXN_COMMIT)==EFS_OK);
  efs_kv_mem_free(kv);
 }
}

/* K625: a publication staged past a reservation ends by itself, so a give-back waits for it: BUSY, nothing proposed,
 * no hole. Once it is gone the reservation is taken back and the size does not grow. */
static void given_back_waits_for_stage(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t open;uint64_t size;
 struct efs_opid_req a=identity(42,1,0),close_a=identity(42,5,0);
 assert(grant(kv,ino,&a)==200);
 admit_stage(kv,ino,204);assert(try_stage(kv)==EFS_OK);
 int rc=give_back(kv,ino,gen,&close_a);
 state(kv,ino,&open,&size);
 if(rc!=EFS_ERR_BUSY || open!=1 || size!=200){
  fprintf(stderr,"given_back_waits_for_stage: rc=%d open=%u size=%llu\n",rc,open,(unsigned long long)size);abort();}
 assert(efs_meta_apply_txn_resolve(kv,&stage_tx,stage_shard,EFS_TXN_ABORT)==EFS_OK);
 assert(give_back(kv,ino,gen,&close_a)==EFS_OK && !row_there(kv,ino,gen,200));
 state(kv,ino,&open,&size);assert(!open && size==200);
 efs_kv_mem_free(kv);
}

/* The decided release applied twice (a replayed entry) changes nothing. */
static void release_applied_twice(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t open;uint64_t size,off2=0;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0),b=identity(43,1,0);
 assert(grant(kv,ino,&a)==200);
 struct efs_txid t=next_tx();
 assert(efs_meta_abandon_append(kv,ino,8,&a,&t,&lost_resolve,kv,&retired)==EFS_ERR_IO);
 assert(resolve(kv,&t,&pending_parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(try_reserve(kv,ino,&b,&off2)==EFS_OK && off2==200);
 assert(resolve(kv,&t,&pending_parts,EFS_TXN_COMMIT)==EFS_OK);
 state(kv,ino,&open,&size);assert(open==1 && size==200 && row_there(kv,ino,gen,200));
 assert(efs_meta_apply_check(kv)==EFS_OK);
 efs_kv_mem_free(kv);
}

/* The offset holds a later reservation (another seq): an old identity never
 * touches it. The row is rewritten here to stand for that later grant. */
static void old_identity_new_row(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t shard=efs_kv_inode_shard(ino),open;uint64_t size;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0);
 assert(grant(kv,ino,&a)==200);
 uint8_t body[48],key[EFS_KV_KEY_MAX];uint32_t kl;
 row_body(kv,ino,gen,200,body);assert(body[43]==1);body[43]=9;
 assert(efs_kv_key_append_rsv(shard,ino,gen,200,key,&kl)==EFS_OK && efs_kv_put(kv,key,kl,body,48)==EFS_OK);
 assert(abandon(kv,ino,&a,&retired)==EFS_OK && !retired);
 uint8_t after[48];row_body(kv,ino,gen,200,after);assert(!memcmp(after,body,48));
 state(kv,ino,&open,&size);assert(open==1 && size==200 && watermark_of(kv,ino)==208);
 uint64_t got=0;assert(efs_meta_append_result(kv,ino,8,&a,&got)==EFS_ERR_STALE);
 efs_kv_mem_free(kv);
}

/* Grant, complete, cleanup is a no-op; a completion already in the log is
 * never overtaken by a retirement. */
static void completed_then_cleanup(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t shard=efs_kv_inode_shard(ino),open;uint64_t size;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0);
 uint64_t off=grant(kv,ino,&a);
 assert(complete(kv,ino,off,&a)==EFS_OK);
 assert(row_outcome(kv,ino,gen,off)==EFS_META_APPEND_COMPLETED);
 state(kv,ino,&open,&size);assert(!open && size==208);
 assert(abandon(kv,ino,&a,&retired)==EFS_OK && !retired);
 assert(row_outcome(kv,ino,gen,off)==EFS_META_APPEND_COMPLETED);
 assert(complete(kv,ino,off,&a)==EFS_OK); /* completion replay stays OK */
 assert(efs_session_fence_local(kv,shard,a.id.client_uuid,2)==EFS_OK);
 struct efs_txid t=next_tx();
 assert(efs_meta_finish_append_fenced(kv,ino,gen,off,a.id.client_uuid,1,&t,&ops,kv,&append_wait)==EFS_OK);
 assert(row_outcome(kv,ino,gen,off)==EFS_META_APPEND_COMPLETED);
 state(kv,ino,&open,&size);assert(!open && size==208);
 efs_kv_mem_free(kv);

 /* Completion decided (in the log) but not yet resolved: the abandon and
  * the fenced cleanup both stop at its intents; after resolution the
  * completion stands and the retirement does nothing. */
 kv=fixture(&ino,&gen);shard=efs_kv_inode_shard(ino);
 struct efs_opid_req b=identity(42,1,0);
 off=grant(kv,ino,&b);
 struct efs_txid inflight=next_tx();
 assert(efs_meta_finish_append_owned(kv,ino,off,EFS_META_APPEND_COMPLETED,&b.id,&inflight,&lost_resolve,kv)==EFS_ERR_IO);
 assert(abandon(kv,ino,&b,&retired)==EFS_ERR_BUSY && !retired);
 assert(resolve(kv,&inflight,&pending_parts,EFS_TXN_COMMIT)==EFS_OK);
 assert(abandon(kv,ino,&b,&retired)==EFS_OK && !retired);
 assert(row_outcome(kv,ino,gen,off)==EFS_META_APPEND_COMPLETED);
 state(kv,ino,&open,&size);assert(!open && size==208);
 efs_kv_mem_free(kv);
}

/* Grant with the owner alive and within its deadline: no cleanup acts. */
static void live_owner_untouched(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t shard=efs_kv_inode_shard(ino),open;uint64_t size;unsigned retired=9;
 struct efs_opid_req a=identity(42,1,0);
 uint64_t off=grant(kv,ino,&a);
 struct efs_txid t=next_tx();
 assert(efs_meta_finish_append_fenced(kv,ino,gen,off,a.id.client_uuid,1,&t,&ops,kv,&append_wait)==EFS_ERR_BUSY);
 efs_ino_t sel;uint64_t sgen,soff;unsigned found=7,progress=7;
 assert(efs_meta_append_session_next(kv,shard,a.id.client_uuid,1,&sel,&sgen,&soff,&found)==EFS_ERR_BUSY && !found);
 t=next_tx();
 assert(efs_meta_retire_append_session(kv,shard,a.id.client_uuid,1,&t,&ops,kv,&progress,&append_wait)==EFS_ERR_BUSY && !progress);
 /* Abandoning another identity of the same owner leaves this one alone. */
 struct efs_opid_req other=identity(42,2,0);
 assert(abandon(kv,ino,&other,&retired)==EFS_OK && !retired);
 /* A different owner cannot abandon it (its receipt window is separate). */
 struct efs_opid_req foreign=identity(43,1,0);
 assert(abandon(kv,ino,&foreign,&retired)==EFS_OK && !retired);
 state(kv,ino,&open,&size);assert(open==1 && size==200);
 /* The owner, alive, replays and completes normally. */
 uint64_t got=0;assert(efs_meta_append_result(kv,ino,8,&a,&got)==EFS_OK && got==off);
 assert(complete(kv,ino,off,&a)==EFS_OK);
 state(kv,ino,&open,&size);assert(!open && size==208);
 efs_kv_mem_free(kv);
}

/* K42 (Task A candidate D), changed by K112: a revoked session's append
 * receipt sits on an inode another live session is appending to. Its DONE rows
 * wholly below min(base_size, frontier) are retired while that reservation is
 * OPEN; rows above the floor answer BUSY with WAIT_OPEN. A PREPARE that loses
 * its lock aborts and names ABORTED. Nothing is committed while a wait is
 * named; the foreign append is never discarded. */
static int prepare_locked(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                          const struct efs_meta_append_image *q)
{(void)ctx;(void)t;(void)p;(void)q;return EFS_ERR_BUSY;}
static const struct efs_meta_append_ops locked={prepare_locked,decide,resolve};
/* The coordinator's own DECIDE ABORT fails too (it lost its group). */
static int decide_lost(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{(void)ctx;(void)t;(void)p;assert(d==EFS_TXN_ABORT);return EFS_ERR_NOT_PRIMARY;}
static const struct efs_meta_append_ops locked_lost={prepare_locked,decide_lost,resolve};
static void foreign_open_wait(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t shard=efs_kv_inode_shard(ino),open;uint64_t size;unsigned progress=9;int idle=7;
 struct efs_opid_req a=identity(42,1,0),b=identity(43,1,0);
 uint64_t off=grant(kv,ino,&a);
 assert(complete(kv,ino,off,&a)==EFS_OK);
 uint64_t off2=grant(kv,ino,&b);assert(off2==208);
 assert(efs_session_fence_local(kv,shard,a.id.client_uuid,2)==EFS_OK);
 assert(efs_meta_append_session_idle(kv,shard,a.id.client_uuid,1,&idle)==EFS_OK && !idle);
 /* A PREPARE refused by a held lock aborts: BUSY, ABORTED, nothing applied. */
 struct efs_txid t=next_tx();append_wait=99;
 assert(efs_meta_retire_append_session(kv,shard,a.id.client_uuid,1,&t,&locked,kv,&progress,&append_wait)==EFS_ERR_BUSY);
 assert(!progress && append_wait==EFS_META_APPEND_WAIT_ABORTED);
 /* COMMIT was never proposed: still a certified no-op when ABORT's own
  * decision fails (the server's finisher decides it). */
 t=next_tx();append_wait=99;
 assert(efs_meta_retire_append_session(kv,shard,a.id.client_uuid,1,&t,&locked_lost,kv,&progress,&append_wait)==EFS_ERR_BUSY);
 assert(!progress && append_wait==EFS_META_APPEND_WAIT_ABORTED);
 assert(efs_meta_append_session_idle(kv,shard,a.id.client_uuid,1,&idle)==EFS_OK && !idle);
 /* K112: A's DONE row lies below min(base_size, frontier) = 208, so B's OPEN
  * reservation no longer holds the retirement up. */
 unsigned steps=0;
 do {
  t=next_tx();append_wait=99;
  assert(efs_meta_retire_append_session(kv,shard,a.id.client_uuid,1,&t,&ops,kv,&progress,&append_wait)==EFS_OK);
  assert(append_wait==EFS_META_APPEND_WAIT_NONE && ++steps<16);
 } while(progress);
 assert(steps>=2);
 assert(efs_meta_append_session_idle(kv,shard,a.id.client_uuid,1,&idle)==EFS_OK && idle);
 state(kv,ino,&open,&size);assert(open==1 && size==208);
 assert(complete(kv,ino,off2,&b)==EFS_OK);
 state(kv,ino,&open,&size);assert(!open && size==216);
 efs_kv_mem_free(kv);
}

/* K112 pin: R2 completed before R1 sits at/above the frontier and must stay
 * while R1 is OPEN, else R1's completion would stop the scan at 208. */
static void hole_row_kept(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t open;uint64_t size;unsigned removed=9;
 struct efs_opid_req a=identity(42,1,0),a2=identity(42,2,0);
 uint64_t r1=grant(kv,ino,&a),r2=grant(kv,ino,&a2);assert(r1==200 && r2==208);
 assert(complete(kv,ino,r2,&a2)==EFS_OK);
 struct efs_txid t=next_tx();
 assert(efs_meta_prune_append(kv,ino,&t,&ops,kv,&removed)==EFS_OK && removed==0);
 assert(efs_meta_append_prune_due(kv,ino)==0);
 assert(complete(kv,ino,r1,&a)==EFS_OK);
 state(kv,ino,&open,&size);assert(!open && size==216);
 efs_kv_mem_free(kv);
}
/* K112 floor: A's row below the frontier goes, A's row above it (B's earlier
 * reservation is still OPEN) stays and answers WAIT_OPEN until B completes. */
static void floor_split(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t shard=efs_kv_inode_shard(ino),open;uint64_t size;unsigned progress=9;int idle=7;
 struct efs_opid_req a1=identity(42,1,0),b=identity(43,1,0);
 uint64_t o1=grant(kv,ino,&a1);assert(o1==200);assert(complete(kv,ino,o1,&a1)==EFS_OK);
 uint64_t ob=grant(kv,ino,&b);assert(ob==208);
 /* A second session cannot reserve while B is OPEN, so A's row above the
  * frontier is built by copying its DONE row to offset 216. */
 uint8_t key[EFS_KV_KEY_MAX],val[48];uint32_t kl,vl=sizeof(val);
 assert(efs_kv_key_append_rsv(shard,ino,gen,o1,key,&kl)==EFS_OK && efs_kv_get(kv,key,kl,val,&vl)==EFS_OK && vl==48);
 val[7]=216;assert(efs_kv_key_append_rsv(shard,ino,gen,216,key,&kl)==EFS_OK && efs_kv_put(kv,key,kl,val,vl)==EFS_OK);
 assert(efs_session_fence_local(kv,shard,a1.id.client_uuid,2)==EFS_OK);
 struct efs_txid t=next_tx();append_wait=99;
 assert(efs_meta_retire_append_session(kv,shard,a1.id.client_uuid,1,&t,&ops,kv,&progress,&append_wait)==EFS_OK);
 assert(progress==1 && append_wait==EFS_META_APPEND_WAIT_NONE);
 t=next_tx();append_wait=99;
 assert(efs_meta_retire_append_session(kv,shard,a1.id.client_uuid,1,&t,&ops,kv,&progress,&append_wait)==EFS_ERR_BUSY);
 assert(!progress && append_wait==EFS_META_APPEND_WAIT_OPEN);
 assert(efs_meta_append_session_idle(kv,shard,a1.id.client_uuid,1,&idle)==EFS_OK && !idle);
 assert(complete(kv,ino,ob,&b)==EFS_OK);
 state(kv,ino,&open,&size);assert(!open && size==224);
 unsigned steps=0;
 do {
  t=next_tx();append_wait=99;
  assert(efs_meta_retire_append_session(kv,shard,a1.id.client_uuid,1,&t,&ops,kv,&progress,&append_wait)==EFS_OK && ++steps<16);
 } while(progress);
 assert(efs_meta_append_session_idle(kv,shard,a1.id.client_uuid,1,&idle)==EFS_OK && idle);
 state(kv,ino,&open,&size);assert(!open && size==224);
 efs_kv_mem_free(kv);
}

/* K112 floor rule. Baseline: A (uuid 42) has a DONE row at 200, B (uuid 43)
 * holds an OPEN row at 208, so base_size = frontier = 208 = the floor. A is
 * fenced (epoch 1 revoked). Rows are planted by copying A's row. */
static void plant(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,const uint8_t tmpl[48],
                  uint64_t off,uint64_t len,unsigned char owner,uint32_t epoch)
{
 uint8_t key[EFS_KV_KEY_MAX],val[48];uint32_t kl;memcpy(val,tmpl,48);
 for(unsigned i=0;i<8;i++){val[i]=(uint8_t)(off>>(56-8*i));val[8+i]=(uint8_t)(len>>(56-8*i));}
 val[16]=owner;for(unsigned i=0;i<4;i++)val[32+i]=(uint8_t)(epoch>>(24-8*i));
 assert(efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,gen,off,key,&kl)==EFS_OK);
 assert(efs_kv_put(kv,key,kl,val,48)==EFS_OK);
}
static int row_exists(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off)
{
 uint8_t key[EFS_KV_KEY_MAX],val[48];uint32_t kl,vl=sizeof(val);
 assert(efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,gen,off,key,&kl)==EFS_OK);
 int rc=efs_kv_get(kv,key,kl,val,&vl);assert(rc==EFS_OK || rc==EFS_ERR_NOT_FOUND);
 return rc==EFS_OK;
}
static void set_frontier(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t frontier)
{
 uint8_t key[EFS_KV_KEY_MAX],val[32];uint32_t kl,vl=sizeof(val);
 assert(efs_kv_key_append_cur(efs_kv_inode_shard(ino),ino,gen,key,&kl)==EFS_OK);
 assert(efs_kv_get(kv,key,kl,val,&vl)==EFS_OK && vl==24);
 for(unsigned i=0;i<8;i++)val[8+i]=(uint8_t)(frontier>>(56-8*i));
 assert(efs_kv_put(kv,key,kl,val,vl)==EFS_OK);
}
static struct efs_kv *floor_fixture(efs_ino_t *ino,uint64_t *gen,uint8_t tmpl[48])
{
 struct efs_kv *kv=fixture(ino,gen);
 uint32_t shard=efs_kv_inode_shard(*ino),vl=48;uint8_t key[EFS_KV_KEY_MAX];uint32_t kl;
 struct efs_opid_req a=identity(42,1,0),b=identity(43,1,0);
 uint64_t o1=grant(kv,*ino,&a);assert(o1==200 && complete(kv,*ino,o1,&a)==EFS_OK);
 assert(grant(kv,*ino,&b)==208);
 assert(efs_kv_key_append_rsv(shard,*ino,*gen,o1,key,&kl)==EFS_OK && efs_kv_get(kv,key,kl,tmpl,&vl)==EFS_OK && vl==48);
 assert(efs_session_fence_local(kv,shard,a.id.client_uuid,2)==EFS_OK);
 return kv;
}
/* One cleanup step of A (epoch 1): returns its rc, sets progress and wait. */
static int retire_a(struct efs_kv *kv,efs_ino_t ino,unsigned *progress)
{
 struct efs_txid t=next_tx();append_wait=99;uint8_t u[16]={42};
 return efs_meta_retire_append_session(kv,efs_kv_inode_shard(ino),u,1,&t,&ops,kv,progress,&append_wait);
}
static void drain_a(struct efs_kv *kv,efs_ino_t ino)
{
 unsigned progress=9,steps=0;int idle=7;uint8_t u[16]={42};
 do {assert(retire_a(kv,ino,&progress)==EFS_OK && ++steps<16);} while(progress);
 assert(efs_meta_append_session_idle(kv,efs_kv_inode_shard(ino),u,1,&idle)==EFS_OK && idle);
}

/* Another session's DONE row below the floor, and the same uuid at another
 * epoch, are not this session's rows: they stay. */
static void floor_owner_filter(void)
{
 efs_ino_t ino;uint64_t gen;uint8_t tmpl[48];struct efs_kv *kv=floor_fixture(&ino,&gen,tmpl);
 plant(kv,ino,gen,tmpl,184,8,44,1); /* other uuid, same epoch */
 plant(kv,ino,gen,tmpl,192,8,42,2); /* same uuid, other epoch */
 drain_a(kv,ino);
 assert(!row_exists(kv,ino,gen,200) && row_exists(kv,ino,gen,184) && row_exists(kv,ino,gen,192));
 efs_kv_mem_free(kv);
}
/* The floor is min(base_size, frontier): a row between the two stays, in both orders. */
static void floor_is_min(void)
{
 efs_ino_t ino;uint64_t gen;uint8_t tmpl[48];unsigned progress=9;
 struct efs_kv *kv=floor_fixture(&ino,&gen,tmpl);
 set_frontier(kv,ino,gen,232); /* frontier above base_size 208 */
 plant(kv,ino,gen,tmpl,216,8,42,1);
 assert(retire_a(kv,ino,&progress)==EFS_OK && progress==1 && !row_exists(kv,ino,gen,200));
 assert(retire_a(kv,ino,&progress)==EFS_ERR_BUSY && !progress && append_wait==EFS_META_APPEND_WAIT_OPEN);
 assert(row_exists(kv,ino,gen,216));
 efs_kv_mem_free(kv);
 kv=floor_fixture(&ino,&gen,tmpl);
 set_frontier(kv,ino,gen,200); /* frontier below base_size 208 */
 assert(retire_a(kv,ino,&progress)==EFS_ERR_BUSY && !progress && append_wait==EFS_META_APPEND_WAIT_OPEN);
 assert(row_exists(kv,ino,gen,200));
 efs_kv_mem_free(kv);
}
/* A row straddling the floor stays; a row ending exactly at it goes. */
static void floor_straddle(void)
{
 efs_ino_t ino;uint64_t gen;uint8_t tmpl[48];unsigned progress=9;
 struct efs_kv *kv=floor_fixture(&ino,&gen,tmpl);
 plant(kv,ino,gen,tmpl,204,8,42,1); /* 204..212 across the floor 208 */
 assert(retire_a(kv,ino,&progress)==EFS_OK && progress==1);
 assert(!row_exists(kv,ino,gen,200) && row_exists(kv,ino,gen,204));
 assert(retire_a(kv,ino,&progress)==EFS_ERR_BUSY && !progress && append_wait==EFS_META_APPEND_WAIT_OPEN);
 assert(row_exists(kv,ino,gen,204));
 efs_kv_mem_free(kv);
}
/* More rows below the floor than one page (8): each call retires one page. */
static void floor_pages(void)
{
 efs_ino_t ino;uint64_t gen;uint8_t tmpl[48];unsigned progress=9,left;
 struct efs_kv *kv=floor_fixture(&ino,&gen,tmpl);
 for(uint64_t off=0;off<96;off+=8)plant(kv,ino,gen,tmpl,off,8,42,1); /* 12 + the row at 200 */
 const unsigned got[]={8,5},after[]={5,0};
 for(unsigned call=0;call<2;call++) {
  assert(retire_a(kv,ino,&progress)==EFS_OK && progress==got[call] && append_wait==EFS_META_APPEND_WAIT_NONE);
  left=row_exists(kv,ino,gen,200);for(uint64_t off=0;off<96;off+=8)left+=row_exists(kv,ino,gen,off);
  assert(left==after[call]);
 }
 drain_a(kv,ino);
 efs_kv_mem_free(kv);
}

/* K42 (reopened Nov 10): the inode is gone and REAP_MULTI still owes its rows.
 * The revoke's own session must not wait for that reaper (one queue for all
 * dead inodes of the cluster): one cleanup step deletes all of that session's
 * rows of the dead inode (receipt and reservations) in one transaction, the
 * shard becomes idle, and the other session's rows stay for the reaper, which
 * still completes the inode (also from a list built before the step, and
 * when it runs between the step's PREPARE and its decision). */
static unsigned dead_rows(struct efs_kv *kv,efs_ino_t ino,uint64_t gen)
{
 struct efs_meta_reap_key keys[EFS_META_REAP_BATCH_MAX];uint32_t n=0;
 assert(efs_meta_reap_select(kv,ino,gen,keys,&n)==EFS_OK);return n;
}
static efs_ino_t reap_ino;static uint64_t reap_gen;static uint32_t reap_n;
static struct efs_meta_reap_key reap_list[EFS_META_REAP_BATCH_MAX];static int reap_rc=-99;
static int decide_reaping(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,int d)
{reap_rc=efs_meta_apply_reap_batch(ctx,reap_ino,reap_gen,reap_list,reap_n);return decide(ctx,t,p,d);}
static const struct efs_meta_append_ops reaping={prepare,decide_reaping,resolve};
/* Two appends of session 42 and two of 43 on one file, 42 fenced, file unlinked. */
static struct efs_kv *dead_fixture(efs_ino_t *ino,uint64_t *gen,uint64_t *first)
{
 struct efs_kv *kv=fixture(ino,gen);uint32_t shard=efs_kv_inode_shard(*ino);
 struct efs_opid_req a=identity(42,1,0),a2=identity(42,2,1),b=identity(43,1,0),b2=identity(43,2,1);
 *first=grant(kv,*ino,&a);assert(complete(kv,*ino,*first,&a)==EFS_OK);
 uint64_t o=grant(kv,*ino,&a2);assert(complete(kv,*ino,o,&a2)==EFS_OK);
 o=grant(kv,*ino,&b);assert(complete(kv,*ino,o,&b)==EFS_OK);
 o=grant(kv,*ino,&b2);assert(complete(kv,*ino,o,&b2)==EFS_OK);
 reap_ino=*ino;reap_gen=*gen;reap_n=0;
 assert(efs_meta_reap_select(kv,*ino,*gen,reap_list,&reap_n)==EFS_OK && reap_n>=6);
 assert(efs_session_fence_local(kv,shard,a.id.client_uuid,2)==EFS_OK);
 assert(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"file",3)==EFS_OK);
 struct efs_meta_row row;
 assert(efs_meta_apply_get_inode(kv,*ino,&row)==EFS_ERR_NOT_FOUND);
 return kv;
}
static void dead_inode_retired(void)
{
 efs_ino_t ino;uint64_t gen,off;struct efs_kv *kv=dead_fixture(&ino,&gen,&off);
 uint32_t shard=efs_kv_inode_shard(ino);unsigned progress=9;int idle=7;
 uint8_t uuid[16]={42};
 assert(efs_meta_append_session_idle(kv,shard,uuid,1,&idle)==EFS_OK && !idle);
 /* One step: all of session 42's rows of the inode (2 reservations, receipt). */
 struct efs_txid t=next_tx();append_wait=99;
 assert(efs_meta_retire_append_session(kv,shard,uuid,1,&t,&ops,kv,&progress,&append_wait)==EFS_OK);
 assert(append_wait==EFS_META_APPEND_WAIT_NONE && progress==3);
 assert(efs_meta_append_session_idle(kv,shard,uuid,1,&idle)==EFS_OK && idle);
 t=next_tx();
 assert(efs_meta_retire_append_session(kv,shard,uuid,1,&t,&ops,kv,&progress,&append_wait)==EFS_OK && !progress);
 /* Session 43's rows stay for the reaper; its list, built before the step,
  * still completes the inode. */
 assert(dead_rows(kv,ino,gen)==reap_n-3);
 assert(efs_meta_apply_reap_batch(kv,ino,gen,reap_list,reap_n)==EFS_OK);
 assert(!dead_rows(kv,ino,gen));
 /* Nothing left (the reaper was first): a fenced step on the gone row is OK. */
 t=next_tx();append_wait=99;
 assert(efs_meta_finish_append_fenced(kv,ino,gen,off,uuid,1,&t,&ops,kv,&append_wait)==EFS_OK);
 assert(append_wait==EFS_META_APPEND_WAIT_NONE && efs_meta_apply_check(kv)==EFS_OK);
 efs_kv_mem_free(kv);

 /* The reaper applies between PREPARE and the decision. */
 kv=dead_fixture(&ino,&gen,&off);reap_rc=-99;
 t=next_tx();append_wait=99;
 int rc=efs_meta_retire_append_session(kv,shard,uuid,1,&t,&reaping,kv,&progress,&append_wait);
 /* The prepared intents hold the keys: the reaper is refused (it keeps its marker). */
 assert(rc==EFS_OK && progress==3 && reap_rc==EFS_ERR_BUSY);
 for(unsigned i=0;i<4 && !(efs_meta_append_session_idle(kv,shard,uuid,1,&idle)==EFS_OK && idle);i++) {
  t=next_tx();
  assert(efs_meta_retire_append_session(kv,shard,uuid,1,&t,&ops,kv,&progress,&append_wait)==EFS_OK);
 }
 assert(efs_meta_append_session_idle(kv,shard,uuid,1,&idle)==EFS_OK && idle);
 assert(efs_meta_apply_reap_batch(kv,ino,gen,reap_list,reap_n)==EFS_OK);
 assert(!dead_rows(kv,ino,gen) && efs_meta_apply_check(kv)==EFS_OK);
 efs_kv_mem_free(kv);

 /* An OPEN reservation of the revoked session on a dead inode. */
 kv=fixture(&ino,&gen);shard=efs_kv_inode_shard(ino);
 struct efs_opid_req a=identity(42,1,0);
 off=grant(kv,ino,&a);
 assert(efs_session_fence_local(kv,shard,uuid,2)==EFS_OK);
 assert(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"file",3)==EFS_OK);
 struct efs_meta_row row;assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_ERR_NOT_FOUND);
 efs_ino_t sel;uint64_t sgen,soff;unsigned found=0;
 assert(efs_meta_append_session_next(kv,shard,uuid,1,&sel,&sgen,&soff,&found)==EFS_OK &&
        found && sel==ino && sgen==gen && soff==off);
 t=next_tx();append_wait=99;
 assert(efs_meta_finish_append_fenced(kv,ino,gen,off,uuid,1,&t,&ops,kv,&append_wait)==EFS_OK);
 assert(append_wait==EFS_META_APPEND_WAIT_NONE);
 assert(efs_meta_append_session_idle(kv,shard,uuid,1,&idle)==EFS_OK && idle);
 assert(!dead_rows(kv,ino,gen));
 efs_kv_mem_free(kv);
}

/* K205: between a fenced step's capture and its PREPARE of a lane row, that row's bar is set and cleared: only
 * bar_gen (the last 8 bytes) differs. The real compare answers STALE; the step is the certified BUSY ABORTED that the
 * revoke repeats (efs_session_cleanup_bounded), with the row kept, and the next capture finishes it. */
static unsigned lane_races,lane_stale;
static int prepare_lane_raced(void *ctx,const struct efs_txid *t,const struct efs_txn_parts *p,
                              const struct efs_meta_append_image *q)
{
 int race=!lane_races && q->klen>2 && q->key[2]==EFS_KV_KIND_LANE && q->expected_len==EFS_META_LANE_BYTES;
 if(race) {
  uint8_t lane[EFS_META_LANE_BYTES];uint32_t n=sizeof(lane);
  assert(efs_kv_get(ctx,q->key,q->klen,lane,&n)==EFS_OK && n==sizeof(lane) && !memcmp(lane,q->expected,n));
  assert(lane[n-1]<254);lane[n-1]+=2;assert(efs_kv_put(ctx,q->key,q->klen,lane,n)==EFS_OK);
  ++lane_races;
 }
 int rc=prepare(ctx,t,p,q);
 if(race)lane_stale+=rc==EFS_ERR_STALE;
 return rc;
}
static void fenced_lane_bar_race(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t shard=efs_kv_inode_shard(ino),open;uint64_t size;
 struct efs_opid_req a=identity(42,1,0);
 uint64_t off=grant(kv,ino,&a);
 assert(efs_session_fence_local(kv,shard,a.id.client_uuid,2)==EFS_OK);
 const struct efs_meta_append_ops raced={prepare_lane_raced,decide,resolve};
 struct efs_txid t=next_tx();append_wait=99;lane_races=lane_stale=0;
 assert(efs_meta_finish_append_fenced(kv,ino,gen,off,a.id.client_uuid,1,&t,&raced,kv,&append_wait)==EFS_ERR_BUSY);
 assert(lane_races==1 && lane_stale==1 && append_wait==EFS_META_APPEND_WAIT_ABORTED);
 assert(row_there(kv,ino,gen,off) && watermark_of(kv,ino)==208 && next_row(kv,ino,&a)==off);
 assert(fenced_step(kv,ino,gen,off,&a)==EFS_OK && append_wait==EFS_META_APPEND_WAIT_NONE);
 assert(!row_there(kv,ino,gen,off) && !watermark_of(kv,ino));
 state(kv,ino,&open,&size);assert(!open && size==200 && efs_meta_apply_check(kv)==EFS_OK);
 efs_kv_mem_free(kv);
}

/* K155: the listing of sessions with OPEN rows: one real holder with three
 * rows, nine crafted ones (the API admits one holder at a time), cap 8 sets
 * `more`, a larger cap lists all, and a cursor whose count the scan cannot
 * reach (it moved) is BUSY, never a partial list. */
static void holders_list(void)
{
 efs_ino_t ino;uint64_t gen;struct efs_kv *kv=fixture(&ino,&gen);
 uint32_t shard=efs_kv_inode_shard(ino);
 struct efs_opid_req a=identity(42,1,0);
 for(unsigned i=0;i<3;++i){a=identity(42,1+i,i);assert(grant(kv,ino,&a)==200+8*i);}
 uint8_t key[EFS_KV_KEY_MAX],body[48],cur[64];uint32_t kl,vl=sizeof(body),cl=sizeof(cur);
 assert(efs_kv_key_append_rsv(shard,ino,gen,200,key,&kl)==EFS_OK && efs_kv_get(kv,key,kl,body,&vl)==EFS_OK && vl==48);
 /* a tenth crafted row: the SAME uuid as the first crafted one but another epoch is another holder */
 for(unsigned i=0;i<10;++i){
  uint8_t row[48];memcpy(row,body,48);memset(row+16,0,16);row[16]=(uint8_t)(100+(i==9?0:i));row[35]=(uint8_t)(i==9?77:i+1);
  uint64_t off=300+8*i+(i==9?20:0);for(unsigned b=0;b<8;++b)row[b]=(uint8_t)(off>>(56-8*b));
  row[43]=(uint8_t)(50+i); /* seq */
  assert(efs_kv_key_append_rsv(shard,ino,gen,off,key,&kl)==EFS_OK && efs_kv_put(kv,key,kl,row,48)==EFS_OK);
 }
 uint8_t ckey[EFS_KV_KEY_MAX];uint32_t ckl;
 assert(efs_kv_key_append_cur(shard,ino,gen,ckey,&ckl)==EFS_OK && efs_kv_get(kv,ckey,ckl,cur,&cl)==EFS_OK);
 uint32_t nopen=((uint32_t)cur[16]<<24)|((uint32_t)cur[17]<<16)|((uint32_t)cur[18]<<8)|cur[19];
 assert(nopen==3);nopen+=10;cur[16]=(uint8_t)(nopen>>24);cur[17]=(uint8_t)(nopen>>16);cur[18]=(uint8_t)(nopen>>8);cur[19]=(uint8_t)nopen;
 assert(efs_kv_put(kv,ckey,ckl,cur,cl)==EFS_OK);
 struct efs_append_holder h[16];uint32_t n=8,open=0;uint8_t more=9;
 assert(efs_meta_apply_append_holders(kv,ino,h,&n,&more,&open)==EFS_OK);
 assert(n==8 && more==1 && open==13);
 assert(h[0].uuid[0]==42 && h[0].rows==3 && h[0].first_off==200 && h[0].seq==1 && h[0].epoch==1);
 assert(h[1].uuid[0]==100 && h[1].rows==1 && h[1].first_off==300 && h[1].seq==50 && h[1].epoch==1);
 assert(h[7].uuid[0]==106 && h[7].first_off==348);
 n=16;more=9;assert(efs_meta_apply_append_holders(kv,ino,h,&n,&more,&open)==EFS_OK && n==11 && !more && open==13);
 assert(h[9].uuid[0]==108 && h[9].rows==1 && h[9].epoch==9);
 assert(h[10].uuid[0]==100 && h[10].epoch==77 && h[10].rows==1 && h[10].first_off==300+72+20 && h[1].rows==1);
 /* the cursor says one more OPEN row than exists: the scan cannot account for it */
 nopen+=1;cur[19]=(uint8_t)nopen;assert(efs_kv_put(kv,ckey,ckl,cur,cl)==EFS_OK);
 n=16;assert(efs_meta_apply_append_holders(kv,ino,h,&n,&more,&open)==EFS_ERR_BUSY && !n);
 efs_kv_mem_free(kv);
}

int main(void)
{
 holders_list();
 given_back(); given_back_no_progress(); late_copy(0); late_copy(1); late_copy(2); fenced_lost_reply();
 abandoned_lost_reply();
 fenced_rows_highest_first();
 fenced_lane_bar_race();
 abandon_order();
 published_range_stays();
 published_tail_hole_takes_no_lane();
 publish_races_release();
 staged_publication_keeps_range(); given_back_waits_for_stage();
 release_applied_twice();
 old_identity_new_row();
 completed_then_cleanup();
 live_owner_untouched();
 foreign_open_wait();
 hole_row_kept();
 floor_split();
 floor_owner_filter();
 floor_is_min();
 floor_straddle();
 floor_pages();
 dead_inode_retired();
 puts("append cleanup (K15/W64, K191): lost reply retired by fence or abandon, unpublished tail released, else a hole, late completion/replay refused, completion never overtaken, live owner untouched PASS");
 puts("append cleanup (K42 reopened): a dead inode's rows of the revoked session are deleted by the step itself, not left to the reaper; the other session's rows and the reap completion stay PASS");
 puts("append cleanup (K205): a lane row whose bar was set and cleared after the capture refuses the fenced step STALE: BUSY ABORTED, rows kept, the next step finishes PASS");
 puts("append cleanup (K155): the holders listing: tallies per session, cap 8 sets more, a cursor that cannot be accounted for is BUSY PASS");
 puts("append cleanup (K112): rows of the revoked session wholly below min(base_size, frontier) retire under a foreign OPEN; other sessions, other epochs, straddling and higher rows stay; pages of 8 PASS");
 puts("append cleanup (K42): a row of the revoked session above the floor waits on a foreign OPEN (named), aborted PREPARE named (also with a failed ABORT decide) PASS");
 return 0;
}
