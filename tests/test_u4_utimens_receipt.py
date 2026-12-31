#!/usr/bin/env python3
"""K114 UTIMENS: actual capture/execute/owned receipt and current row codecs.

Prepare/decide/resolve use a deterministic staging seam over the real memory KV
(exact-image compare; K218: the receipt is staged unchecked and folded at RESOLVE). This is not a live distributed transaction or LSM durability
qualification. Session authority and transaction read visibility are seams.
"""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,tempfile
from sanitize_env import cflags,wrap
root=Path(__file__).resolve().parents[1]
owned_path=Path(os.environ.get('EFS_U4_MTIME_OWNED_SOURCE',root/'src/meta/append_plan.c'))
mtime_path=Path(os.environ.get('EFS_U4_MTIME_SOURCE',root/'src/meta/meta_apply/mtime.c'))
init_path=Path(os.environ.get('EFS_U4_MTIME_INIT_SOURCE',root/'src/meta/meta_apply/init.c'))
attr_path=Path(os.environ.get('EFS_U4_MTIME_ATTR_SOURCE',root/'src/meta/meta_apply/attr.c'))
owned=owned_path.read_text();mtime=mtime_path.read_text();init=init_path.read_text();attr=attr_path.read_text()
rows=(root/'src/meta/meta_apply/rows.c').read_text();internal=(root/'src/meta/meta_apply/apply_internal.h').read_text();lanes=(root/'src/meta/meta_apply/lanes.c').read_text();rh=(root/'src/meta/meta_apply/rows.h').read_text()
def fn(t,name):
 a=t.index(name);return t[a:t.index('\n}',a)+2]
ls=rh[rh.index('struct lane_rec {'):rh.index('\n};',rh.index('struct lane_rec {'))+3]
bytes_code=fn(internal,'static inline void be64(')+fn(internal,'static inline uint64_t rd64(')+fn(internal,'static inline uint64_t max_u64(')
code=r'''
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include "efs/delegation.h"
#include "efs/session.h"
#include "efs/raft.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
int efs_delegation_unbarred(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    (void)kv; (void)ino; (void)gen;
    return EFS_OK; /* no mount holds cache rights in this fixture */
}
/* The original receipt cases use the internal request with barrier_seq=0; the barrier case (A4) expects the guard. */
static int guard_asked, guard_expected;
int efs_delegation_metadata(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                            const struct efs_opid *id, uint64_t seq,
                            struct efs_meta_mtime_image *guard)
{
    (void)kv; (void)ino; (void)gen; (void)id; (void)seq; (void)guard;
    assert(guard_expected && "receipt fixture unexpectedly requested a delegation guard");
    guard_asked++;
    return EFS_ERR_STALE;
}

#include <sys/stat.h>
#define INO_VAL EFS_META_INO_BYTES
#define LANE_VAL EFS_META_LANE_BYTES
static int admission,receipt_intent;static uint64_t receipt_seq;static int blocked,total_prepares,staged_count,fail_at,check_guard=1,commits,aborts,hold_resolve,committed_pending;
int efs_session_accept(struct efs_kv*kv,uint32_t shard,const uint8_t u[EFS_OPID_UUID_LEN],uint32_t epoch){(void)kv;(void)shard;assert(u[0]==1&&epoch==1);return admission;}
int efs_session_accept_floor(struct efs_kv *kv,uint32_t sh,const uint8_t u[EFS_OPID_UUID_LEN],uint32_t e,uint64_t *fo,uint64_t *fw){if(fo)*fo=0;if(fw)*fw=0;return efs_session_accept(kv,sh,u,e);} /* K150: nothing collected here */
static uint64_t cover_op; /* K150: seqs up to this are below the acknowledged floor */
int efs_session_floor_covers(struct efs_kv *kv,uint32_t sh,const uint8_t u[EFS_OPID_UUID_LEN],uint32_t e,int sp,uint64_t seq){(void)kv;(void)sh;(void)u;(void)e;(void)sp;return cover_op&&seq<=cover_op;} /* K150: nothing collected here */
int efs_txn_key_exclusive(struct efs_kv*kv,const uint8_t*k,uint32_t n){(void)kv;(void)n;(void)k;return blocked?EFS_ERR_BUSY:EFS_OK;} /* K218: a pending receipt is not exclusive */
int efs_txn_key_busy(struct efs_kv*kv,const uint8_t*k,uint32_t n){return efs_txn_key_exclusive(kv,k,n);}
'''+ls+bytes_code+fn(rows,'void pack_inode(')+fn(rows,'int unpack_inode(')+fn(rows,'void pack_lane(')+fn(rows,'int unpack_lane(')+fn(rows,'int lane_adopt(')+r'''
static int intent_dir;
int efs_meta_apply_get_parent_row(struct efs_kv*kv,efs_ino_t ino,struct efs_meta_row*r);
int efs_meta_apply_get_inode(struct efs_kv*kv,efs_ino_t ino,struct efs_meta_row*r){uint8_t k[EFS_KV_KEY_MAX],v[INO_VAL];uint32_t kn=0,n=sizeof(v);assert(!efs_kv_key_inode(efs_kv_inode_shard(ino),ino,k,&kn));int rc=efs_kv_get(kv,k,kn,v,&n);return rc?rc:unpack_inode(v,n,r);}
int efs_meta_apply_get_parent_row(struct efs_kv*kv,efs_ino_t ino,struct efs_meta_row*r){if(intent_dir)return EFS_ERR_BUSY;return efs_meta_apply_get_inode(kv,ino,r);}
static int inode_read_tx(struct efs_kv*kv,efs_ino_t ino,efs_txn_coord_fn coord,void*ctx,struct efs_txn_pending*p,struct efs_meta_row*r){(void)coord;(void)ctx;(void)p;return efs_meta_apply_get_inode(kv,ino,r);}
int efs_txn_read_ex(struct efs_kv*kv,const uint8_t*k,uint32_t kn,efs_txn_coord_fn coord,void*ctx,uint8_t*v,uint32_t*n,struct efs_txn_pending*p){(void)coord;(void)ctx;(void)p;return efs_kv_get(kv,k,kn,v,n);}
int efs_txn_pending_recheck(const struct efs_txn_pending*p,efs_txn_coord_fn coord,void*ctx,int*moved){(void)p;(void)coord;(void)ctx;*moved=0;return 0;}
static int meta_write_batch(struct efs_kv*kv,const struct efs_kv_item*it,uint32_t n){if(blocked)return EFS_ERR_BUSY;return efs_kv_batch(kv,it,n);}
'''+init[init.index('int opid_hosted('):init.index('\nint efs_meta_apply_mkfs(')]+fn(lanes,'int resize_parts_add(')+fn(lanes,'int resize_lane_read(')+mtime[mtime.index('int efs_meta_capture_mtime('):]+fn(attr,'int fence_lane_bits(')+fn(attr,'static int utimens_lane_upd(')+fn(attr,'static uint64_t utimens_own_bits(')+fn(attr,'int efs_meta_apply_utimens(')+fn(owned,'static int session_owner_capture(')
txn=(root/'src/meta/txn.c').read_text();code+='static void be64(uint8_t*,uint64_t);\n' if 'static inline void be64(' not in bytes_code else ''
code+=fn(txn,'void efs_txn_encode_opid(')
a=owned.index('struct mtime_owner_context {');b=owned.index('\nstruct finish_image',a);code+=owned[a:b]
adapter=False
if 'int efs_meta_execute_mtime_identified(' not in owned:
 adapter=True
 code+=r'''
int efs_meta_execute_mtime_identified(struct efs_kv*kv,const struct efs_meta_mtime_plan*p,const struct efs_opid_req*q,const struct efs_txid*t,const struct efs_meta_mtime_ops*ops,void*ctx){return efs_meta_execute_mtime_owned(kv,p,&q->id,t,ops,ctx);}
'''
code+=r'''
static struct efs_opid_req request(uint64_t seq,uint64_t ack){struct efs_opid_req q={.id={.client_uuid={1},.session_epoch=1,.seq=seq},.ack=ack};return q;}
static int coordinator(void*ctx,const struct efs_txid*t,uint32_t shard,int*d){(void)ctx;(void)t;(void)shard;*d=EFS_TXN_COMMIT;return 0;}
struct staged {uint8_t key[EFS_KV_KEY_MAX],value[EFS_OPID_VAL_MAX];uint32_t kn,n;int reduce;};static struct staged staged[EFS_META_LANES+3];
static int prepare(void*ctx,const struct efs_txid*t,const struct efs_txn_parts*parts,const struct efs_meta_mtime_image*im){(void)t;(void)parts;struct efs_kv*kv=ctx;total_prepares++;
 if(fail_at&&total_prepares==fail_at)return EFS_ERR_STALE;
 if(im->reduce)assert(im->key[2]==EFS_KV_KIND_OPID&&im->expected_len==EFS_TXN_ABSENT&&im->new_len==EFS_TXN_REDUCE_OPID_WIRE);
 else{assert(im->key[2]!=EFS_KV_KIND_OPID);uint8_t current[EFS_OPID_VAL_MAX];uint32_t n=sizeof(current);int rc=efs_kv_get(kv,im->key,im->klen,current,&n);
 if(im->expected_len==EFS_TXN_ABSENT){if(rc!=EFS_ERR_NOT_FOUND)return EFS_ERR_STALE;}else if(rc||n!=im->expected_len||memcmp(current,im->expected,n))return EFS_ERR_STALE;}
 assert(staged_count<EFS_META_LANES+3&&im->new_len<=EFS_OPID_VAL_MAX);
 struct staged*s=&staged[staged_count++];memcpy(s->key,im->key,im->klen);s->kn=im->klen;memcpy(s->value,im->value,im->new_len);s->n=im->new_len;s->reduce=im->reduce;
 if(im->reduce){receipt_intent=1;receipt_seq=rd64(im->value);if(check_guard){struct efs_opid_req q=request(receipt_seq+1,rd64(im->value+28));struct efs_opid_reply reply={.rc=0,.ino=42};struct efs_kv_item it;uint8_t key[EFS_KV_KEY_MAX],v[EFS_OPID_VAL_MAX];assert(opid_item(kv,efs_kv_inode_shard(42),&q,&reply,key,v,&it)==1);}} /* another operation's receipt folds beside it */
 return 0;}
static int decide(void*ctx,const struct efs_txid*t,const struct efs_txn_parts*p,int d){(void)ctx;(void)t;(void)p;if(d==EFS_TXN_COMMIT){commits++;committed_pending=1;}else aborts++;return 0;}
static int resolve(void*ctx,const struct efs_txid*t,const struct efs_txn_parts*p,int d){(void)t;(void)p;int rc=0;if(d==EFS_TXN_COMMIT && hold_resolve)return EFS_ERR_BUSY;if(d==EFS_TXN_COMMIT){struct efs_kv_item items[EFS_META_LANES+3];static uint8_t folded[EFS_OPID_VAL_MAX];for(int i=0;i<staged_count;i++){struct staged*s=&staged[i];items[i]=(struct efs_kv_item){EFS_KV_PUT,s->key,s->kn,s->value,s->n};if(!s->reduce)continue;
 uint8_t cur[EFS_OPID_VAL_MAX];uint32_t cn=sizeof(cur),fn=sizeof(folded);int got=efs_kv_get(ctx,s->key,s->kn,cur,&cn);if(got==EFS_ERR_NOT_FOUND)cn=0;else assert(!got);
 struct efs_opid_req q={.id={.session_epoch=1,.seq=rd64(s->value)},.ack=rd64(s->value+28)};memcpy(q.id.client_uuid,s->key+3,EFS_OPID_UUID_LEN);struct efs_opid_reply reply={.seq=q.id.seq,.ino=rd64(s->value+12)};
 assert(!efs_opid_fold(cur,cn,q.id.client_uuid,1,&q,&reply,folded,&fn));items[i].val=folded;items[i].vlen=fn;}rc=efs_kv_batch(ctx,items,staged_count);}if(!rc||d==EFS_TXN_ABORT){staged_count=0;receipt_intent=0;committed_pending=0;}return rc;}
static const struct efs_meta_mtime_ops ops={prepare,decide,resolve};
int efs_txn_opid_busy(struct efs_kv*kv,const uint8_t*k,uint32_t kn,uint64_t seq){(void)kv;(void)k;(void)kn;return blocked||(receipt_intent&&seq==receipt_seq)?EFS_ERR_BUSY:EFS_OK;}
static void seed(struct efs_kv*kv,efs_ino_t ino,int directory){struct efs_meta_row r={.ino=ino,.generation=1,.mode=directory?0040755:0100644,.nlink=1,.base_mtime=900,.mtime_gen=1,.content_epoch=10,.layout=directory?EFS_META_LAYOUT_HASHED:EFS_META_LAYOUT_LOCAL,.active_lanes=directory?0:6,.used_shards=directory?6:0};uint8_t key[EFS_KV_KEY_MAX],v[EFS_OPID_VAL_MAX];uint32_t kn=0;assert(!efs_kv_key_inode(efs_kv_inode_shard(ino),ino,key,&kn));pack_inode(v,&r);assert(!efs_kv_put(kv,key,kn,v,INO_VAL));for(uint8_t lane=1;lane<=2;lane++){struct lane_rec l={.max_end=999,.max_mtime=900,.seq=10,.fenced_epoch=directory?777:8,.mtime_gen=1,.append_bar=8,.present=7};assert(!efs_kv_key_lane(efs_kv_lane_shard(ino,lane),ino,1,lane,key,&kn));pack_lane(v,&l);assert(!efs_kv_put(kv,key,kn,v,LANE_VAL));}assert(!efs_kv_key_sess_local(efs_kv_inode_shard(ino),(const uint8_t[16]){1},key,&kn));uint8_t owner[EFS_SESS_LOCAL_VAL]={0,0,0,1};assert(!efs_kv_put(kv,key,kn,owner,sizeof(owner)));}
static int change(struct efs_kv*kv,efs_ino_t ino,uint64_t seq,uint64_t ack,uint64_t time){struct efs_meta_mtime_plan*plan=malloc(sizeof(*plan));assert(plan);int rc=efs_meta_capture_mtime(kv,ino,123,EFS_META_SET_MTIME,time,0,coordinator,NULL,plan);if(!rc){struct efs_opid_req q=request(seq,ack);struct efs_txid tx={{(uint8_t)seq}};rc=efs_meta_execute_mtime_identified(kv,plan,&q,&tx,&ops,kv);}free(plan);return rc;}
static void current_time(struct efs_kv*kv,efs_ino_t ino,uint64_t expected,uint64_t generation){struct efs_meta_row r;assert(!efs_meta_apply_get_inode(kv,ino,&r));assert(r.base_mtime==expected&&r.mtime_gen==generation);}
struct copy_ctx{struct efs_kv*other;};static int copy(void*ctx,const uint8_t*k,uint32_t kn,const uint8_t*v,uint32_t vn){return efs_kv_put(((struct copy_ctx*)ctx)->other,k,kn,v,vn);}static struct efs_kv*restart(struct efs_kv*kv){struct copy_ctx c={efs_kv_mem_create()};assert(c.other);assert(!kv->ops->scan(kv->ctx,copy,&c));efs_kv_mem_free(kv);return c.other;}
int main(void){struct efs_kv*kv=efs_kv_mem_create();assert(kv);seed(kv,42,0);
 assert(!change(kv,42,1,0,200));assert(!change(kv,42,2,0,300));int before=total_prepares;
 assert(!change(kv,42,1,0,200));assert(total_prepares==before);current_time(kv,42,300,3);
 kv=restart(kv);assert(!change(kv,42,1,0,200));current_time(kv,42,300,3);
 fail_at=total_prepares+3;assert(change(kv,42,3,0,400)==EFS_ERR_STALE&&aborts==1&&!receipt_intent&&!staged_count);current_time(kv,42,300,3);fail_at=0;
 struct efs_opid_req three=request(3,0);struct efs_opid_reply rep;assert(!efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&three.id,&rep));assert(!change(kv,42,3,0,400));
 enum { limit = EFS_OPID_REPLY_CACHE };
 for(uint64_t seq=4;seq<=limit;seq++){struct efs_opid_req q=request(seq,0);struct efs_opid_reply reply={.rc=0,.ino=42};uint8_t k[EFS_KV_KEY_MAX],v[EFS_OPID_VAL_MAX];struct efs_kv_item it;assert(opid_item(kv,efs_kv_inode_shard(42),&q,&reply,k,v,&it)==1);assert(!efs_kv_batch(kv,&it,1));}
 before=total_prepares;assert(change(kv,42,limit+1,0,500)==EFS_ERR_BUSY&&total_prepares==before);current_time(kv,42,400,4);
 assert(!change(kv,42,limit+1,limit,500));current_time(kv,42,500,5);assert(!change(kv,42,1,0,200));current_time(kv,42,500,5);
 admission=EFS_ERR_FENCED;before=total_prepares;assert(change(kv,42,limit+2,limit,600)==EFS_ERR_FENCED&&total_prepares==before);admission=0;efs_kv_mem_free(kv);
 kv=efs_kv_mem_create();assert(kv);seed(kv,42,1);assert(!change(kv,42,1,0,100));assert(!change(kv,42,2,0,200));
 uint8_t key[EFS_KV_KEY_MAX],v[LANE_VAL];uint32_t kn=0,n=sizeof(v);assert(!efs_kv_key_lane(efs_kv_lane_shard(42,1),42,1,1,key,&kn));assert(!efs_kv_get(kv,key,kn,v,&n));struct lane_rec lane;assert(!unpack_lane(v,n,&lane));assert(lane.fenced_epoch==777&&lane.max_end==999&&lane.present==7&&lane.append_bar==8);lane.max_mtime=1234;lane.seq++;pack_lane(v,&lane);assert(!efs_kv_put(kv,key,kn,v,LANE_VAL));
 kv=restart(kv);assert(!change(kv,42,1,0,100));current_time(kv,42,200,3);n=sizeof(v);assert(!efs_kv_get(kv,key,kn,v,&n));assert(!unpack_lane(v,n,&lane)&&lane.max_mtime==1234&&lane.fenced_epoch==777);
 /* ATIME home entry uses the same bounded strict window, no lane change. */
 struct efs_meta_utimens u={.mask=EFS_META_SET_ATIME,.atime=50,.request=request(3,0)};assert(!efs_meta_apply_utimens(kv,42,1,&u));struct efs_meta_utimens later=u;later.atime=60;later.request=request(4,0);assert(!efs_meta_apply_utimens(kv,42,2,&later));assert(!efs_meta_apply_utimens(kv,42,3,&u));struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,42,&row)&&row.base_atime==60);
 /* A newer stamp already landed (here mtime_gen 3): the identified caller is answered OK and its receipt says OK, never ESTALE; no identity keeps STALE. */
 struct efs_meta_utimens old={.mask=EFS_META_SET_MTIME,.mtime=1,.mtime_gen=1,.request=request(5,0)};
 assert(!efs_meta_apply_utimens(kv,42,4,&old));struct efs_opid_reply orep={0};assert(efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&old.request.id,&orep)==1&&orep.rc==0);
 assert(!efs_meta_apply_utimens(kv,42,5,&old));
 /* ATIME|MTIME with an older MTIME: the ATIME still lands, only the MTIME is dropped, and the answer is OK. */
 struct efs_meta_row pre,after;assert(!efs_meta_apply_get_inode(kv,42,&pre));
 struct efs_meta_utimens both={.mask=EFS_META_SET_MTIME|EFS_META_SET_ATIME,.mtime=7,.mtime_gen=1,.atime=77,.request=request(6,0)};
 assert(!efs_meta_apply_utimens(kv,42,7,&both));assert(!efs_meta_apply_get_inode(kv,42,&after)&&after.base_atime==77&&after.base_mtime==pre.base_mtime&&after.mtime_gen==pre.mtime_gen);
 /* Another inode's generation is never answered OK: STALE, nothing recorded. */
 struct efs_meta_utimens wrong={.mask=EFS_META_SET_MTIME,.mtime=1,.mtime_gen=1,.expect_gen=pre.generation+99,.request=request(7,0)};
 assert(efs_meta_apply_utimens(kv,42,8,&wrong)==EFS_ERR_STALE&&efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&wrong.request.id,&orep)==0);
 struct efs_meta_utimens bare={.mask=EFS_META_SET_MTIME,.mtime=1,.mtime_gen=1};assert(efs_meta_apply_utimens(kv,42,6,&bare)==EFS_ERR_STALE);
 efs_kv_mem_free(kv);puts("UTIMENS: receipt/inode/lanes share staged COMMIT, regular/directory duplicate replay, committed unresolved replay, receipt folds beside a pending one, full window, failed prepare, byte-restart and ATIME PASS");}
'''
import test_u4_hold_receipt as hf
host_path=Path(os.environ.get('EFS_U4_MTIME_HOST_SOURCE',root/'src/server/raft_host.c'));host=host_path.read_text()
support=hf.host_support.replace('struct efs_kv*kv;int running;};','struct efs_kv*kv;int running;uint64_t obs_opid_replay;int telemetry;};\n#define efs_telemetry_printf(...) ((void)0)\n')+'\n#define HOST_UTIMENS_LEN 109\n#define APPLY_LOG(...) do{if(0)printf(__VA_ARGS__);}while(0)\n'
extra=r'''
struct host_txn_read_context {struct efs_raft_host*host;uint8_t covered;int unhosted_coordinator;};
static __thread int host_request_unhosted; /* K590: its own test */
static int host_txn_read_coord(void*ctx,const struct efs_txid*t,uint32_t sh,int*d){(void)ctx;(void)t;(void)sh;*d=EFS_TXN_COMMIT;return 0;}
int efs_txn_opid_replay(struct efs_kv*kv,const uint8_t*k,uint32_t kn,uint64_t seq,efs_txn_coord_fn coord,void*ctx,struct efs_opid_reply*rep){(void)kv;(void)k;(void)kn;(void)coord;(void)ctx;if(!receipt_intent||seq!=receipt_seq)return 0;if(!committed_pending)return EFS_ERR_BUSY;memset(rep,0,sizeof(*rep));rep->seq=seq;return 1;}
int efs_meta_apply_get_inode_tx(struct efs_kv*kv,efs_ino_t ino,efs_txn_coord_fn coord,void*ctx,struct efs_meta_row*r){(void)coord;(void)ctx;return efs_meta_apply_get_inode(kv,ino,r);}
static uint64_t now_ns(void){return 123;}
static void host_need_both(uint8_t*g){g[0]=0;g[1]=2;}
static void host_fwd_setattr(struct efs_raft_host*h,...){(void)h;assert(0);}
static int host_read_inode_lanes_covered(struct efs_raft_host*h,efs_ino_t ino,int*hint,uint8_t covered){(void)h;(void)ino;(void)hint;(void)covered;return 0;}
static int transactions;
static int host_regular_mtime(struct efs_raft_host*h,efs_ino_t ino,const struct efs_meta_utimens*u,const struct efs_opid_req*q,int*hint){(void)hint;transactions++;int rc=change(h->kv,ino,q->id.seq,q->ack,u->mtime);return rc==EFS_ERR_STALE?EFS_ERR_BUSY:rc;}
'''
propose=r'''
static int last_apply_rc,unsupported;
static int host_propose(struct efs_raft_host*h,uint8_t g,const uint8_t*cmd,uint32_t n,uint64_t*idx,uint64_t*term,int*hint){(void)hint;proposals++;*idx=1;*term=1;last_apply_rc=apply_utimens_cmd(h,cmd,n,1,g);if(last_apply_rc==EFS_ERR_UNSUPPORTED)unsupported++;return 0;}
static int host_propose_wait(struct efs_raft_host*h,uint8_t g,const uint8_t*cmd,uint32_t n,int*hint){uint64_t idx,term;(void)host_propose(h,g,cmd,n,&idx,&term,hint);return last_apply_rc;}
static int host_wait_verdict(struct efs_raft_host*h,uint8_t g,uint64_t idx,uint64_t term,int*hint){(void)h;(void)g;(void)idx;(void)term;(void)hint;return last_apply_rc;}
static int host_wait_settled(struct efs_raft_host*h,uint8_t g,uint64_t idx,uint64_t term,int*hint){(void)h;(void)g;(void)idx;(void)term;(void)hint;return 0;}
'''
host_cases=r'''
static void host_cases(void){
 struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1};g_host=&h;seed(h.kv,42,0);struct efs_msg_inode_reply out;
 struct efs_opid_req a=request(1,0),b=request(2,0),c=request(3,0),d=request(4,0);
 host_utimens(42,EFS_SETATTR_MTIME,1,0,0,0,0,&a,&out);assert(!host_rc&&transactions==1);host_utimens(42,EFS_SETATTR_MTIME,2,0,0,0,0,&b,&out);assert(!host_rc&&transactions==2);
 host_utimens(42,EFS_SETATTR_MTIME,1,0,0,0,0,&a,&out);assert(!host_rc&&transactions==2);current_time(h.kv,42,2000000000,3);
 host_utimens(42,EFS_SETATTR_ATIME,0,0,3,0,0,&c,&out);assert(!host_rc&&proposals==1);host_utimens(42,EFS_SETATTR_ATIME,0,0,4,0,0,&d,&out);assert(!host_rc&&proposals==2);
 host_utimens(42,EFS_SETATTR_ATIME,0,0,3,0,0,&c,&out);assert(!host_rc&&proposals==2);struct efs_meta_row row;assert(!efs_meta_apply_get_inode(h.kv,42,&row)&&row.base_atime==4000000000);
 struct efs_opid_req e=request(5,0);hold_resolve=1;host_utimens(42,EFS_SETATTR_MTIME,5,0,0,0,0,&e,&out);assert(host_rc==EFS_ERR_BUSY&&transactions==3&&committed_pending&&receipt_intent);int before=total_prepares;
 host_utimens(42,EFS_SETATTR_MTIME,5,0,0,0,0,&e,&out);assert(!host_rc&&transactions==3&&total_prepares==before);hold_resolve=0;struct efs_txid tx={{5}};struct efs_txn_parts parts={0};assert(!resolve(h.kv,&tx,&parts,EFS_TXN_COMMIT));current_time(h.kv,42,5000000000,4);
 struct efs_opid_req missing=request(6,0);host_utimens(86,EFS_SETATTR_ATIME,0,0,6,0,0,&missing,&out);assert(host_rc==EFS_ERR_NOT_FOUND);int proposed=proposals;seed(h.kv,86,0);host_utimens(86,EFS_SETATTR_ATIME,0,0,6,0,0,&missing,&out);assert(host_rc==EFS_ERR_NOT_FOUND&&proposals==proposed);
 seed(h.kv,84,0);struct efs_meta_row full;assert(!efs_meta_apply_get_inode(h.kv,84,&full));full.mtime_gen=UINT64_MAX;uint8_t inode_key[EFS_KV_KEY_MAX],inode_value[INO_VAL];uint32_t ik=0;assert(!efs_kv_key_inode(efs_kv_inode_shard(84),84,inode_key,&ik));pack_inode(inode_value,&full);assert(!efs_kv_put(h.kv,inode_key,ik,inode_value,INO_VAL));
 struct efs_opid_req invalid=request(7,0);host_utimens(84,EFS_SETATTR_MTIME,7,0,0,0,0,&invalid,&out);assert(host_rc==EFS_ERR_INVAL);proposed=proposals;full.mtime_gen=1;full.generation=2;pack_inode(inode_value,&full);assert(!efs_kv_put(h.kv,inode_key,ik,inode_value,INO_VAL));host_utimens(84,EFS_SETATTR_MTIME,7,0,0,0,0,&invalid,&out);assert(host_rc==EFS_ERR_INVAL&&proposals==proposed);
 /* K161: a directory that is still an intent: the apply answers BUSY and writes nothing; the handler must hand BUSY to the client
  * (a settled wait read the unchanged row back and answered OK, so `touch -a` was a silent no-op). */
 seed(h.kv,90,0);intent_dir=1;struct efs_opid_req ir=request(8,0);host_utimens(90,EFS_SETATTR_ATIME,0,0,9,0,0,&ir,&out);assert(host_rc==EFS_ERR_BUSY);intent_dir=0;
 uint8_t cmd[HOST_UTIMENS_LEN]={EFS_MD_CMD_UTIMENS};assert(apply_utimens_cmd(&h,cmd,93,1,efs_raft_shard_group(efs_kv_inode_shard(42)))==EFS_ERR_UNSUPPORTED);
 cmd[65]=1;assert(apply_utimens_cmd(&h,cmd,sizeof(cmd),1,efs_raft_shard_group(efs_kv_inode_shard(42)))==EFS_ERR_UNSUPPORTED);
 efs_kv_mem_free(h.kv);h.kv=efs_kv_mem_create();seed(h.kv,42,1);host_utimens(42,EFS_SETATTR_MTIME,1,0,0,0,0,&a,&out);assert(!host_rc&&transactions==5);
 /* K150: a seq at or below the acknowledged floor answers STALE and starts no transaction; the next seq goes on */
 seed(h.kv,70,0);struct efs_opid_req cov=request(9,0),above=request(10,0);int tr=transactions,pr=proposals;cover_op=9;
 host_utimens(70,EFS_SETATTR_MTIME,9,0,0,0,0,&cov,&out);assert(host_rc==EFS_ERR_STALE&&transactions==tr&&proposals==pr);
 host_utimens(70,EFS_SETATTR_MTIME,10,0,0,0,0,&above,&out);assert(!host_rc&&transactions==tr+1);cover_op=0;
 /* K236 (review A4): utimens with a barrier on an inode whose lanes live in the other group: the lane copy carries no barrier.
  * apply_utimens_cmd answers UNSUPPORTED for a barrier beside lane bits, and an UNSUPPORTED apply halts the group on every member. */
 seed(h.kv,77,0);struct efs_meta_row fifo;assert(!efs_meta_apply_get_inode(h.kv,77,&fifo));uint8_t home=efs_raft_shard_group(efs_kv_inode_shard(77));int far=-1;
 for(int i=0;i<EFS_META_LANES&&far<0;i++)if(efs_raft_shard_group(efs_kv_lane_shard(77,(uint8_t)i))!=home)far=i;
 assert(far>=0);fifo.mode=S_IFIFO|0644;fifo.active_lanes=1ull<<far;uint8_t fk[EFS_KV_KEY_MAX],fv[INO_VAL];uint32_t fkn=0;assert(!efs_kv_key_inode(efs_kv_inode_shard(77),77,fk,&fkn));pack_inode(fv,&fifo);assert(!efs_kv_put(h.kv,fk,fkn,fv,INO_VAL));
 struct efs_opid_req barred=request(11,0);unsupported=0;pr=proposals;guard_expected=1;host_utimens(77,EFS_SETATTR_MTIME,11,0,0,0,7,&barred,&out);guard_expected=0;
 assert(proposals==pr+2&&!unsupported&&guard_asked==1); /* the lane copy applied; the inode group's entry asked for the barrier */
 efs_kv_mem_free(h.kv);g_host=NULL;
}
'''
position=code.index('int main(void)')
code=code[:position]+support+extra+fn(host,'static int host_opid_replay(')+fn(host,'static int apply_utimens_cmd(')+fn(host,'static int pack_utimens_cmd(')+propose+fn(host,'static void host_utimens(')+host_cases+code[position:]
code=code.replace(' efs_kv_mem_free(kv);puts(', ' efs_kv_mem_free(kv);host_cases();puts(')
def run(d):
 p=d/'utimens.c';p.write_text(code);exe=d/'utimens';cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function']+cflags()+['-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),str(root/'src/kv/kv_mem.c'),str(root/'src/kv/kv_key.c'),'-o',str(exe)]
 rec={'host_sha256':hashlib.sha256(host_path.read_bytes()).hexdigest(),'sources':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in [owned_path,mtime_path,init_path,attr_path]},'baseline_adapter':adapter,'compile':cmd,'run':wrap()+[str(exe)]}
 r=subprocess.run(cmd,capture_output=True,text=True);rec['build_exit']=r.returncode;(d/'build.log').write_text(r.stdout+r.stderr)
 if not r.returncode:
  r=subprocess.run(rec['run'],capture_output=True,text=True,timeout=5);rec['run_exit']=r.returncode;(d/'run.log').write_text(r.stdout+r.stderr);rec['binary_sha256']=hashlib.sha256(exe.read_bytes()).hexdigest()
 rec['harness_sha256']=hashlib.sha256(p.read_bytes()).hexdigest();(d/'record.json').write_text(json.dumps(rec,indent=2)+'\n');assert rec['build_exit']==0,(d/'build.log').read_text();assert rec['run_exit']==0,(d/'run.log').read_text();print((d/'run.log').read_text(),end='')
if __name__=='__main__':
 if os.environ.get('EFS_U4_RAW_DIR'):
  d=Path(os.environ['EFS_U4_RAW_DIR']);d.mkdir(parents=True,exist_ok=False);run(d)
 else:
  with tempfile.TemporaryDirectory(prefix='efs-u4-utimens-') as d:run(Path(d))
