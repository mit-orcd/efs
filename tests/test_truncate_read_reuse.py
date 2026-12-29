#!/usr/bin/env python3
"""Run the production truncate handler; fences stay inside one RPC."""
from pathlib import Path
import os, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host','EFS_TRUNCATE_HOST_SOURCE')
# K628/K121 premise: a lane's epoch rises only after the inode entry committed (the shrink's RESOLVE, the sweep of a
# committed entry, a publication at the row's epoch). stat() and the REPORT pack trust it. These fences raise a lane by
# another route and have no caller in the server; a new one must first answer for that premise.
import re
FENCES = re.compile(r'\b(?:efs_meta_apply_content_fence|efs_meta_prepare_content_fence|efs_meta_encode_fence_prepare|'
                    r'efs_meta_apply_fence_prepare|EFS_TXN_CONTENT_FENCE|efs_meta_apply_epoch_fence)\b')
found = sorted(str(p.relative_to(root)) for p in (root / 'src').rglob('*.[ch]')
               if p.name != 'lanes.c' for _ in FENCES.finditer(re.sub(r'/\*.*?\*/|//[^\n]*', '', p.read_text(), flags=re.S)))
known = ['src/meta/meta_apply/attr.c',   # the definition of epoch_fence
         'src/meta/txn.c', 'src/meta/txn.c',  # the PREPARE kind that applies a fence: no host code builds one
         'src/sim/sim_raft.c']
assert found == known, (f'a lane fence has a new caller: a lane\'s epoch rises only after the inode entry committed '
                        f'(K628, K121). found {found}')
a = s.index('static void host_truncate_lazy(')
b = s.index('\nvoid server_raft_host_setattr(', a)
# K628: the callback the library calls when a lane is above the inode row
u = s.index('static int host_stat_lane_above(')
above = s[u:s.index('\nstatic int host_read_inode_lanes_reuse(', u)]
code = r'''
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 2
#define HOST_TRUNC_LAZY_LEN 94u
#define HOST_TRUNC_LAZY_TRIES 16
struct efs_raft_host {int running;struct efs_kv *kv;};
#define host_accepting(h) ((h)->running)
static struct efs_raft_host h={.running=1};
static struct efs_raft_host *g_host=&h;
static unsigned reads[3],collects,proposals,verdicts,forwarded;
static int fail_group=-1,fail_verdict,post_error,hosted=1;
static uint64_t read_epoch;
static int lag; /* a lane above this member's inode row after our commit: the reading answers BUSY (K628) */
static unsigned captures,receipt_calls;static int receipt_mode; /* receipt_mode 1: the receipt for this identity is present */
static uint8_t efs_raft_shard_group(uint32_t shard){return shard&1?0:2;}
static int host_hosts(struct efs_raft_host *p,uint8_t g){(void)p;(void)g;return hosted;}
static int host_txn_coord(void *ctx,const struct efs_txid *id,uint32_t sh,int *d){(void)ctx;(void)id;(void)sh;(void)d;return EFS_OK;}
static int host_read_index(struct efs_raft_host *p,uint8_t g,int *hint){(void)p;*hint=g+1;reads[g]++;return g==fail_group?EFS_ERR_BUSY:EFS_OK;}
int efs_meta_apply_get_inode_tx(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn co,void *ctx,struct efs_meta_row *row){(void)kv;(void)ino;(void)co;(void)ctx;memset(row,0,sizeof(*row));row->mode=S_IFREG|0644;row->generation=1;row->content_epoch=read_epoch;row->base_size=100;return EFS_OK;}
static int host_read_inode_lanes_reuse(struct efs_raft_host *p,efs_ino_t ino,int *hint,uint8_t *covered){(void)ino;for(unsigned g=0;g<=2;g+=2)if(!(*covered&(1u<<g))){int rc=host_read_index(p,g,hint);if(rc)return rc;*covered|=1u<<g;}return EFS_OK;}
static int __attribute__((unused)) host_read_inode_lanes(struct efs_raft_host *p,efs_ino_t ino,int *hint){uint8_t covered=0;return host_read_inode_lanes_reuse(p,ino,hint,&covered);}
int efs_meta_apply_getattr_rev(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn co,void *ctx,struct efs_meta_stat *st,uint64_t *rev,uint64_t *epoch){*rev=7;if(epoch)*epoch=read_epoch;(void)kv;(void)co;(void)ctx;collects++;if(post_error&&proposals)return EFS_ERR_IO;if(lag&&proposals)return EFS_ERR_BUSY;memset(st,0,sizeof(*st));st->ino=ino;st->size=proposals?10:100;return EFS_OK;}
static void host_fwd_truncate_opid(struct efs_raft_host *p,efs_ino_t ino,uint64_t sz,uint64_t mt,uint32_t ns,const struct efs_meta_trunc_expect *ex,const struct efs_opid_req *q,struct efs_msg_inode_reply *out){(void)ex;(void)p;(void)ino;(void)sz;(void)mt;(void)ns;(void)q;forwarded++;out->status=EFS_INODE_RPC_BUSY;}
static uint64_t now_ns(void){return 1;}
/* K121 guard: this fixture has no lanes in the other group, so the pin path is never taken; the stand-ins only let the extracted function compile. */
struct host_idx_ref {int x;};struct host_txn_batch {int x;};struct host_resize_ctx {struct efs_raft_host *host;int *hint;};
struct host_mtime_ctx {struct host_resize_ctx base;struct host_idx_ref refs[1];int nrefs,images;struct host_txn_batch batch;};
static void host_test_exit(const char *pt){(void)pt;}
static void fill_txid(struct efs_raft_host *p,struct efs_txid *t){(void)p;memset(t,0,sizeof(*t));}
static int host_mtime_prepare(void *u,const struct efs_txid *t,const struct efs_txn_parts *pp,const struct efs_meta_mtime_image *im){extern void k121_pin(void);k121_pin();(void)u;(void)t;(void)pp;(void)im;return EFS_OK;}
static int host_txn_batch_flush(struct efs_raft_host *p,struct host_txn_batch *b,int *hint){(void)p;(void)b;(void)hint;return EFS_OK;}
static void host_txn_batch_drop(struct host_txn_batch *b){(void)b;}
static int host_wait_refs(struct efs_raft_host *p,struct host_idx_ref *r,int n,int *hint){(void)p;(void)r;(void)n;(void)hint;return EFS_OK;}
static int host_resize_decide(void *u,const struct efs_txid *t,const struct efs_txn_parts *pp,int d){(void)u;(void)t;(void)pp;(void)d;return EFS_OK;}
static int host_resize_resolve(void *u,const struct efs_txid *t,const struct efs_txn_parts *pp,int d){(void)u;(void)t;(void)pp;(void)d;return EFS_OK;}
static int host_resize_resolve_at(void *u,const struct efs_txid *t,const struct efs_txn_parts *pp,uint32_t c,int d){(void)u;(void)t;(void)pp;(void)c;(void)d;return EFS_OK;}
uint32_t efs_txn_coordinator(const struct efs_txid *t,const struct efs_txn_parts *pp){extern int k121_coord(void);(void)t;(void)pp;return k121_coord();}
int efs_meta_capture_lane_pins(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn co,void *ctx,struct efs_meta_pin_plan *out){captures++;(void)kv;(void)ino;(void)co;(void)ctx;memset(out,0,sizeof(*out));{extern int k121_npins_now(void);out->npins=k121_npins_now();}return EFS_OK;}
static unsigned stamps;
int efs_meta_pin_stamp(struct efs_meta_pin_plan *p,uint64_t epoch){(void)p;assert(epoch>1);stamps++;return EFS_OK;}
int efs_meta_pin_row(const struct efs_meta_pin_cmp *c,struct efs_meta_row *out){(void)c;(void)out;return EFS_OK;}
int efs_meta_pin_guard_pack(const struct efs_meta_pin_guard *g,uint8_t *out,uint32_t cap,uint32_t *len){(void)g;assert(cap>=33);memset(out,0,33);*len=33;return EFS_OK;} /* the guard of a truncate without pins is 33 bytes (test_k121_guard asserts it), so the entry is 94 + 33 */
#define APPLY_LOG(...) do {} while (0)
static unsigned lock_finishes; /* K335: every attempt, shrink or not, after a fence of the inode's group */
static void host_locks_finish(struct efs_raft_host *p,efs_ino_t ino){(void)p;assert(reads[efs_raft_shard_group(efs_kv_inode_shard(ino))]);lock_finishes++;}
static int host_file_held(struct efs_raft_host *p,efs_ino_t ino){(void)p;(void)ino;return 0;}
static unsigned finishes; /* K204: a shrink finishes leftover publication pins, after a fence of the inode's group */
static void host_pins_finish(struct efs_raft_host *p,efs_ino_t ino){(void)p;assert(reads[efs_raft_shard_group(efs_kv_inode_shard(ino))]);finishes++;}
static int sess_rc,precond_rc,preconds,by_rcpt,k121_npins,k121_pins;
void k121_pin(void){k121_pins++;}
int k121_npins_now(void){return k121_npins;}
int k121_coord(void){return k121_npins?efs_kv_inode_shard(1):0;}
/* K204: gone_at = the first call of host_caller_gone() that finds the connection closed (0: never); own_left = attempts
 * that find an unfinished transaction of the same request. */
static unsigned gone_at,gone_calls,own_left;
static int host_caller_gone(efs_ino_t ino){(void)ino;return ++gone_calls>=gone_at&&gone_at;}
static int host_trunc_own_marks(struct efs_raft_host *p,efs_ino_t ino,const struct efs_opid_req *q,const struct efs_meta_pin_plan *plan,int *hint){(void)p;(void)ino;(void)q;(void)plan;(void)hint;if(!own_left)return 0;own_left--;return 1;}
static int host_trunc_req_prepare(struct host_mtime_ctx *c,const struct efs_txid *t,const struct efs_txn_parts *pp,efs_ino_t ino,const struct efs_opid_req *q){(void)c;(void)t;(void)pp;(void)ino;(void)q;return EFS_OK;}
static int host_sess_gate(struct efs_raft_host *p,efs_ino_t ino,const uint8_t *u,uint32_t e){(void)p;(void)ino;(void)u;(void)e;return sess_rc;}
int efs_meta_apply_truncate_precond(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid_req *q,const struct efs_meta_trunc_expect *ex,uint64_t revision,uint64_t epoch,uint64_t size,int *by_receipt){''' + '*by_receipt=by_rcpt!=0;' + 'if(by_rcpt==3&&preconds){preconds++;return EFS_ERR_STALE;}if(by_rcpt)receipt_mode=by_rcpt==1?1:by_rcpt==2?4:0;' + r'''(void)kv;(void)ino;(void)q;(void)size;preconds++;(void)epoch;assert(ex->revision==5&&revision==7);return precond_rc;}
/* K510: the handler's receipt read (raft_host.c): no receipt for this identity in this harness */
int efs_meta_apply_truncate_receipt(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid_req *q,struct efs_opid_reply *rep){(void)kv;(void)q;receipt_calls++;if(receipt_mode==4){memset(rep,0,sizeof(*rep));rep->rc=EFS_ERR_STALE;return 1;}if(receipt_mode!=1)return 0;memset(rep,0,sizeof(*rep));rep->ino=ino;rep->rc=EFS_OK;return 1;}
static void wr64be(uint8_t *p,uint64_t v){for(int i=7;i>=0;i--){p[i]=v;v>>=8;}}
static int host_propose(struct efs_raft_host *p,uint8_t g,const uint8_t *cmd,uint32_t n,uint64_t *idx,uint64_t *term,int *hint){(void)p;(void)g;(void)hint;assert(n==94+33&&cmd[0]==EFS_MD_CMD_TRUNCATE);assert(cmd[93]==93);proposals++;*idx=proposals;*term=1;return EFS_OK;}
static int host_wait_verdict(struct efs_raft_host *p,uint8_t g,uint64_t idx,uint64_t term,int *hint){(void)p;(void)g;(void)idx;(void)term;(void)hint;verdicts++;if(fail_verdict&&verdicts==1)return EFS_ERR_STALE;read_epoch++;return EFS_OK;}
static void set_inode_rc(struct efs_msg_inode_reply *out,int rc,int hint){(void)hint;out->status=rc==EFS_OK?EFS_INODE_RPC_OK:rc==EFS_ERR_STALE?EFS_INODE_RPC_STALE:EFS_INODE_RPC_BUSY;}
static void stat_to_inode(const struct efs_meta_stat *st,struct efs_inode *out){out->ino=st->ino;out->size=st->size;}
static uint64_t now_us_(void){return 1;}
static int raft_dbg_on(void){return 0;}
''' + above + s[a:b] + r'''
static void reset(void){stamps=receipt_mode=captures=receipt_calls=0;gone_at=gone_calls=own_left=lock_finishes=finishes=reads[0]=reads[2]=collects=proposals=verdicts=forwarded=sess_rc=precond_rc=preconds=0;fail_group=-1;fail_verdict=post_error=lag=0;read_epoch=1;hosted=1;}
int main(void){
 /* K628: the inode group's read index is taken anew, whatever the caller's read had covered; a refusal takes none */
 {uint8_t ig=efs_raft_shard_group(efs_kv_inode_shard(1));
  assert(host_stat_lane_above(NULL,1,3,2,1,0,0)==EFS_OK&&reads[ig]==1&&!reads[2-ig]);
  assert(host_stat_lane_above(NULL,1,3,2,1,1,1)==EFS_ERR_BUSY&&reads[ig]==1);
  fail_group=ig;assert(host_stat_lane_above(NULL,1,3,2,1,0,0)==EFS_ERR_BUSY);
  puts("K628 lane above the row: inode group read again, refusal without one PASS");}
 struct efs_opid_req q={.id={.client_uuid={1},.session_epoch=1,.seq=1}};
 struct efs_msg_inode_reply out;
 struct efs_meta_trunc_expect ex={5,1,100,93};
 reset();host_truncate_lazy(1,10,0,0,&ex,&q,&out);
 assert(out.status==EFS_INODE_RPC_OK&&out.inode.size==10&&out.inode.content_epoch==2);
 assert(reads[0]==1&&reads[2]==1&&collects==2&&proposals==1&&finishes==1&&lock_finishes==1);
 assert(stamps==1); /* K121: a shrink stamps its pins */
 for(uint64_t size=100;size<=200;size+=100){reset();host_truncate_lazy(1,size,0,0,&ex,&q,&out);assert(proposals==1&&!finishes&&lock_finishes==1&&!stamps);} /* not a shrink */
 /* A second RPC must obtain both fences again. */
 host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(reads[0]==2&&reads[2]==2);
 reset();fail_verdict=1;host_truncate_lazy(1,10,0,0,&ex,&q,&out);
 assert(out.status==EFS_INODE_RPC_OK&&proposals==2&&collects==3&&finishes==2);
 assert(reads[0]==2&&reads[2]==2); /* K121: the retry's precondition follows a ReadIndex of its own attempt for both groups */
 for(int g=0;g<=2;g+=2){reset();fail_group=g;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status!=EFS_INODE_RPC_OK&&!proposals);fail_group=-1;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status==EFS_INODE_RPC_OK&&reads[g]==2);}
 reset();post_error=1;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(proposals==1&&out.status!=EFS_INODE_RPC_OK);
 /* Committed, then the reply's reading lags: BUSY, never a second cut. The resend under the same identity is answered
  * from the receipt, BUSY while the reading lags and then the result. */
 reset();lag=1;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status==EFS_INODE_RPC_BUSY&&proposals==1&&verdicts==1);
 receipt_mode=1;{unsigned c=captures;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status==EFS_INODE_RPC_BUSY&&proposals==1&&captures==c);
 lag=0;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status==EFS_INODE_RPC_OK&&out.inode.size==10&&proposals==1&&captures==c);}
 puts("committed truncate, lagging lane: BUSY, the resend answered from the receipt, one entry PASS");
 reset();hosted=0;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(forwarded==1&&!reads[0]&&!proposals);
 /* K121: a moved state or a revoked session is refused before anything is proposed, and nothing is retried. */
 reset();ex.epoch=read_epoch;precond_rc=EFS_ERR_STALE;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status!=EFS_INODE_RPC_OK&&!proposals&&preconds==1);
 reset();sess_rc=EFS_ERR_FENCED;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status!=EFS_INODE_RPC_OK&&!proposals&&!preconds);
 reset();q.ack=q.id.seq;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status==EFS_INODE_RPC_INVAL&&!proposals);
 /* K204: unfinished marks of the same request are driven first, then the attempt starts over. */
 reset();q.ack=0;ex.epoch=1;own_left=2;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status==EFS_INODE_RPC_OK&&proposals==1&&preconds==3&&reads[0]==3&&reads[2]==3&&!own_left);
 /* K204: a caller that is gone gets nothing proposed, whether it left before the capture was used or before the
  * proposal, and a gone copy touches no other copy's marks. */
 reset();gone_at=1;own_left=1;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status!=EFS_INODE_RPC_OK&&!proposals&&preconds==1&&own_left==1);
 reset();gone_at=2;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(out.status!=EFS_INODE_RPC_OK&&!proposals&&!verdicts&&gone_calls==3);
 /* K510 receipt (host_truncate_lazy): a receipt present answers before any pin or entry; a fenced session is refused
  * even with the receipt; a receipt the test misses (EFS_FAULT_TRUNC_RECEIPT_MISS in the apply: here receipt_mode 0) reaches
  * the tuple check and proposes. Each is red when its gate line is removed from the handler. */
 reset();receipt_mode=1;host_truncate_lazy(1,10,0,0,&ex,&q,&out);
 assert(out.status==EFS_INODE_RPC_OK&&!proposals&&!preconds&&!captures&&receipt_calls==1);
 puts("K510 receipt, session established: the recorded result, nothing proposed, no pin read PASS");
 reset();receipt_mode=1;sess_rc=EFS_ERR_FENCED;host_truncate_lazy(1,10,0,0,&ex,&q,&out);
 assert(out.status!=EFS_INODE_RPC_OK&&!proposals&&!preconds);
 puts("K510 receipt, session fenced: refused, nothing proposed PASS");
 reset();receipt_mode=0;host_truncate_lazy(1,10,0,0,&ex,&q,&out);
 assert(out.status==EFS_INODE_RPC_OK&&preconds==1&&proposals==1);
 puts("K510 receipt missed: the tuple check is reached and the entry proposed PASS");

 /* K121: a copy that passes the precondition by receipt (one that appeared after the early read) is answered from it:
  * nothing pinned, nothing proposed, and the caller gets the recorded result (an early read from here on finds it). */
 reset();q.ack=0;ex.epoch=1;by_rcpt=1;k121_npins=1;k121_pins=0;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(!k121_pins&&!proposals&&out.status==EFS_INODE_RPC_OK&&preconds==1);
 reset();ex.epoch=1;by_rcpt=2;k121_npins=1;k121_pins=0;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(!k121_pins&&!proposals&&out.status==EFS_INODE_RPC_STALE&&preconds==1);
 /* the receipt is reclaimed between the two attempts: the second precondition refuses on the moved tuple */
 reset();ex.epoch=1;by_rcpt=3;k121_npins=1;k121_pins=0;host_truncate_lazy(1,10,0,0,&ex,&q,&out);assert(!k121_pins&&!proposals&&out.status==EFS_INODE_RPC_STALE&&preconds==2);
 puts("truncate read reuse: per-RPC fences, fresh collects/CAS retries, refusal, forwarding and no post-commit error waiver PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-truncate-read-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)
