#!/usr/bin/env python3
"""K29: a TXN_BATCH entry applies exactly as its commands would one by one.

Compiles the production apply_txn_cmd, txn_batch_shard, txn_batch_frame_check and apply_txn_batch_cmd
with the production PREPARE/DECIDE/RESOLVE encoders over the real metadata
library and an in-memory KV. Two KVs receive the same transaction: one as
single-command entries, one as TXN_BATCH entries. Checked: identical KV
contents after PREPARE, after a conflicting second transaction (first non-OK
command verdict, the other commands still applied) and after DECIDE plus the
RESOLVE batch; a storage failure returns IO at once and no later command is
attempted (the host then drops the entry's scope and retries it); malformed
frames are UNSUPPORTED and a command for another group's shard is refused,
both with nothing applied. K290: the seven PREPARE kinds one rename() puts
in a group's entry apply as one batch as they do one by one, through COMMIT. Not covered here: the apply scope and the Raft
core (test_apply_unsupported.py, test_txn_apply_retry.py).

K205, a second program on tests/test_pub_stage.c's fixtures: the commands a forwarder may send twice
(DECIDE, RESOLVE, DROP, TXN_RETIRE, batched RESOLVE and DROP) go through the same two apply functions
as encoded commands. A second copy, also after the transaction's later commands, leaves the key space as
it was and answers what the sender takes as done; a batched RESOLVE whose first copy is refused answers
the same again and changes nothing more.

K204, in that program: the finisher's batched TXN_RETIRE (host_txn_retire_many's bytes). It leaves the key space
as the same retires as single entries do; a retire of a transaction with no decision answers NOT_FOUND and the
others still retire and drop their pins; a second copy changes nothing; a mixed entry, a retire of 28 or 30 bytes
and a foreign shard are refused with nothing applied; EFS_MD_TXN_BATCH_MAX retires cannot overflow an apply scope.

The PREPAREs a forwarder may send twice: which commands host_cmd_resendable takes (publication images, the
truncate request guard, a lane row's exact-value write of the bytes it expects, a utimens() image of the "once"
kinds, whose late copy apply refuses: tests/test_txn.c), that a late copy of each,
after COMMIT or ABORT and RETIRE, leaves the key space as it was once recovery has driven it (a lane mark of a
committed transaction counts that row's version up by one, its bytes unchanged), a late chunk stage with a
shrink between it and recovery (nothing staged for a published record, K209; removed after ABORT),
and why any other exact value is not taken (its late copy puts the old value back). A third program runs handler.c's
EFS_MSG_RAFT_MKFS case: a PREPARE whose sender has closed is not dispatched.
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
def function(head):
    a = s.index(head)
    while s.find(';', a) < s.find('{', a):
        a = s.index(head, a + 1)
    return s[a:s.index('\n}', a) + 2]
code = r'''
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/opid.h"
#include "efs/raft.h"
#include "efs/session.h"
#include "efs/txn.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define APPLY_LOG(...) ((void)0)
#define HOST_RETIRE_LEN 29u
#define HOST_DECIDE_MAX (23u + 4u * EFS_TXN_MAX_PART)
struct efs_raft_host {struct efs_kv *kv;uint32_t full_shard;struct efs_txid full_txid;};
static unsigned marks;
static void host_rec_mark(struct efs_raft_host *h,uint32_t shard){(void)h;(void)shard;marks++;}
static inline void host_rec_note(struct efs_raft_host *h,uint32_t shard){host_rec_mark(h,shard);}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr32be(uint8_t *p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
static void wr64be(uint8_t *p,uint64_t v){wr32be(p,(uint32_t)(v>>32));wr32be(p+4,(uint32_t)v);}
''' + function('static uint32_t pack_prep_raw(') + function('static uint32_t pack_prep(') \
    + function('static uint32_t pack_decide(') \
    + function('static void pack_resolve(') + function('static int apply_txn_cmd(') \
    + function('static uint32_t txn_batch_shard(') + function('static int txn_batch_frame_check(') \
    + function('static int apply_txn_batch_cmd(') + r'''
/* KV image: every key/value, in scan order. */
struct dump {uint32_t n,len;uint8_t buf[1<<16];};
static int dump_cb(void *u,const uint8_t *k,uint32_t kl,const uint8_t *v,uint32_t vl){
    struct dump *d=u;assert(d->len+8+kl+vl<=sizeof(d->buf));
    wr32be(d->buf+d->len,kl);memcpy(d->buf+d->len+4,k,kl);d->len+=4+kl;
    wr32be(d->buf+d->len,vl);memcpy(d->buf+d->len+4,v,vl);d->len+=4+vl;d->n++;return 0;
}
static void same(struct efs_kv *a,struct efs_kv *b){
    static struct dump x,y;memset(&x,0,sizeof(x));memset(&y,0,sizeof(y));
    assert(!efs_kv_scan(a,dump_cb,&x) && !efs_kv_scan(b,dump_cb,&y));
    assert(x.n && x.n==y.n && x.len==y.len && !memcmp(x.buf,y.buf,x.len));
}
static uint32_t snapshot(struct efs_kv *kv){
    static struct dump d;memset(&d,0,sizeof(d));assert(!efs_kv_scan(kv,dump_cb,&d));return d.len^d.n<<20;
}
/* A lane row (opaque to RESOLVE) of inode 4200+id on shard. */
static uint32_t key_for(uint32_t shard,unsigned id,uint8_t key[EFS_KV_KEY_MAX]){
    uint32_t kl=0;assert(!efs_kv_key_lane(shard,4200+id,1,0,key,&kl));return kl;
}
/* PREPARE of an exact-image PUT on key id of shard, as the host encodes it. */
static uint32_t prepare(uint8_t *cmd,const struct efs_txid *t,const struct efs_txn_parts *p,
                        uint32_t shard,unsigned id,const uint8_t *expected,uint32_t en,uint8_t value){
    uint8_t key[EFS_KV_KEY_MAX],pay[64];uint32_t pn,kl=key_for(shard,id,key);
    assert(!efs_txn_encode_excl_value(pay,sizeof(pay),&pn,expected,en,EFS_TXN_PUT,&value,1));
    return pack_prep_raw(cmd,EFS_TXN_EXCL_VALUE,t,p,key,kl,pay,pn);
}
/* Storage failure at the Nth write; later writes are counted. */
static struct {const struct efs_kv_ops *base;struct efs_kv_ops ops;int countdown;unsigned writes,after;} io;
static int io_fail(void){io.writes++;if(io.countdown<0){io.after++;return 0;}return --io.countdown<0;}
static int io_put(void *c,const uint8_t *k,uint32_t kl,const uint8_t *v,uint32_t vl){
    return io_fail()?EFS_ERR_IO:io.base->put(c,k,kl,v,vl);}
static int io_del(void *c,const uint8_t *k,uint32_t kl){return io_fail()?EFS_ERR_IO:io.base->del(c,k,kl);}
static int io_batch(void *c,const struct efs_kv_item *it,uint32_t n){return io_fail()?EFS_ERR_IO:io.base->batch(c,it,n);}
static void io_arm(struct efs_kv *kv,int countdown){
    io.base=kv->ops;io.ops=*kv->ops;io.ops.put=io_put;io.ops.del=io_del;io.ops.batch=io_batch;
    io.countdown=countdown;io.writes=io.after=0;kv->ops=&io.ops;
}
static void io_disarm(struct efs_kv *kv){kv->ops=io.base;}
struct batch {uint8_t cmd[8192];uint32_t len,n;};
static void batch_begin(struct batch *b,uint8_t sub){b->cmd[0]=EFS_MD_CMD_TXN_BATCH;b->cmd[1]=sub;b->len=4;b->n=0;}
static void batch_add(struct batch *b,const uint8_t *cmd,uint32_t len){
    b->cmd[b->len]=len>>8;b->cmd[b->len+1]=len;memcpy(b->cmd+b->len+2,cmd,len);b->len+=2+len;b->n++;
    b->cmd[2]=b->n>>8;b->cmd[3]=b->n;
}
int main(void){
    struct efs_kv *one=efs_kv_mem_create(),*many=efs_kv_mem_create();assert(one&&many);
    struct efs_raft_host h1={.kv=one},hb={.kv=many};
    /* Shards 1, 3, 5 are group 0; shard 2 is group 2. */
    struct efs_txn_parts parts={0};parts.n=3;parts.shard[0]=1;parts.shard[1]=3;parts.shard[2]=5;
    struct efs_txid t={{1}};uint8_t cmd[EFS_TXN_PREPARE_MAX];uint32_t len;struct batch b;
    batch_begin(&b,EFS_MD_CMD_PREPARE);
    for(unsigned i=0;i<6;i++){
        len=prepare(cmd,&t,&parts,parts.shard[i%3],i,NULL,EFS_TXN_ABSENT,(uint8_t)(10+i));
        assert(apply_txn_cmd(&h1,cmd,len)==EFS_OK);batch_add(&b,cmd,len);
    }
    assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==EFS_OK && marks==12);same(one,many);
    /* A second transaction: command 2 meets the first one's intent. Its
     * verdict is the batch verdict; commands 1 and 3 still apply. */
    struct efs_txid u={{2}};int verdicts[3],first=EFS_OK;batch_begin(&b,EFS_MD_CMD_PREPARE);
    unsigned ids[3]={20,1,21}; /* id 1 on shard 3 is the first transaction's */
    for(unsigned i=0;i<3;i++){
        len=prepare(cmd,&u,&parts,parts.shard[i],ids[i],NULL,EFS_TXN_ABSENT,(uint8_t)(40+i));
        verdicts[i]=apply_txn_cmd(&h1,cmd,len);batch_add(&b,cmd,len);
        if(verdicts[i]!=EFS_OK && first==EFS_OK)first=verdicts[i];
    }
    assert(verdicts[0]==EFS_OK && verdicts[1]!=EFS_OK && verdicts[2]==EFS_OK);
    assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==first);same(one,many);
    /* DECIDE COMMIT, then RESOLVE every part as one entry. */
    len=pack_decide(cmd,&t,efs_txn_coordinator(&t,&parts),EFS_TXN_COMMIT,&parts);
    assert(apply_txn_cmd(&h1,cmd,len)==EFS_OK && apply_txn_cmd(&hb,cmd,len)==EFS_OK);
    batch_begin(&b,EFS_MD_CMD_RESOLVE);
    for(unsigned i=0;i<3;i++){
        pack_resolve(cmd,&t,parts.shard[i],EFS_TXN_COMMIT);
        assert(apply_txn_cmd(&h1,cmd,22)==EFS_OK);batch_add(&b,cmd,22);
    }
    assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==EFS_OK);same(one,many);
    for(unsigned i=0;i<6;i++){
        uint8_t key[EFS_KV_KEY_MAX],v[8];uint32_t vl=sizeof(v),kl=key_for(parts.shard[i%3],i,key);
        assert(efs_kv_get(many,key,kl,v,&vl)==EFS_OK && vl==1 && v[0]==10+i);
    }
    /* K190: the DECIDEs of several transactions as one entry apply as the same DECIDEs alone, a repeat is OK, and a
     * refused one (decided ABORT before) gives its verdict while the others in the entry still apply. */
    struct efs_txid dt[3]={{{4}},{{5}},{{6}}};
    for(unsigned x=0;x<3;x++)
        for(unsigned i=0;i<3;i++){
            len=prepare(cmd,&dt[x],&parts,parts.shard[i],100+10*x+i,NULL,EFS_TXN_ABSENT,5);
            assert(apply_txn_cmd(&h1,cmd,len)==EFS_OK && apply_txn_cmd(&hb,cmd,len)==EFS_OK);
        }
    len=pack_decide(cmd,&dt[2],efs_txn_coordinator(&dt[2],&parts),EFS_TXN_ABORT,&parts); /* dt[2] is lost */
    assert(apply_txn_cmd(&h1,cmd,len)==EFS_OK && apply_txn_cmd(&hb,cmd,len)==EFS_OK);
    batch_begin(&b,EFS_MD_CMD_DECIDE);
    int single[3];
    for(unsigned x=0;x<3;x++){
        len=pack_decide(cmd,&dt[x],efs_txn_coordinator(&dt[x],&parts),EFS_TXN_COMMIT,&parts);
        single[x]=apply_txn_cmd(&h1,cmd,len);batch_add(&b,cmd,len);
    }
    assert(single[0]==EFS_OK && single[1]==EFS_OK && single[2]!=EFS_OK);
    assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==single[2]);same(one,many);
    assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==single[2]);same(one,many); /* again: the same verdicts */
    {uint32_t before;uint8_t foreign[64];struct efs_txn_parts fp={0};fp.n=2;fp.shard[0]=2;fp.shard[1]=4; /* coordinator in group 2 */
     batch_begin(&b,EFS_MD_CMD_DECIDE);len=pack_decide(foreign,&dt[0],2,EFS_TXN_COMMIT,&fp);batch_add(&b,foreign,len);
     batch_add(&b,foreign,len);assert(efs_raft_shard_group(2)!=0);
     before=snapshot(many);assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==EFS_ERR_INVAL && snapshot(many)==before);}
    /* Storage failure: IO at once, no later command is attempted (the host
     * drops the entry's scope and the whole entry retries). */
    struct efs_txid w={{3}};batch_begin(&b,EFS_MD_CMD_PREPARE);
    for(unsigned i=0;i<3;i++){len=prepare(cmd,&w,&parts,parts.shard[i],30+i,NULL,EFS_TXN_ABSENT,9);batch_add(&b,cmd,len);}
    uint32_t before=snapshot(many);
    io_arm(many,0);assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==EFS_ERR_IO);io_disarm(many);
    assert(io.writes==1 && snapshot(many)==before);
    io_arm(many,-1);assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==EFS_OK);io_disarm(many);
    unsigned per_command=io.after/3;assert(per_command && io.after==3*per_command);
    struct efs_kv *spare=efs_kv_mem_create();struct efs_raft_host hs={.kv=spare};assert(spare);
    io_arm(spare,(int)per_command);assert(apply_txn_batch_cmd(&hs,b.cmd,b.len,0)==EFS_ERR_IO);io_disarm(spare);
    assert(io.writes==per_command+1 && !io.after);
    efs_kv_mem_free(spare);
    before=snapshot(many);
    /* Malformed frames halt (UNSUPPORTED) and apply nothing. */
    struct batch bad=b;bad.cmd[3]=1;bad.cmd[2]=0; /* count 1, trailing commands */
    assert(apply_txn_batch_cmd(&hb,bad.cmd,bad.len,0)==EFS_ERR_UNSUPPORTED);
    bad=b;bad.cmd[1]=EFS_MD_CMD_DECIDE;assert(apply_txn_batch_cmd(&hb,bad.cmd,bad.len,0)==EFS_ERR_UNSUPPORTED);
    bad=b;bad.cmd[6]=EFS_MD_CMD_RESOLVE;assert(apply_txn_batch_cmd(&hb,bad.cmd,bad.len,0)==EFS_ERR_UNSUPPORTED);
    bad=b;assert(apply_txn_batch_cmd(&hb,bad.cmd,bad.len-1,0)==EFS_ERR_UNSUPPORTED);
    bad=b;bad.cmd[bad.len]=0;assert(apply_txn_batch_cmd(&hb,bad.cmd,bad.len+1,0)==EFS_ERR_UNSUPPORTED);
    bad=b;bad.cmd[4]=0xff;assert(apply_txn_batch_cmd(&hb,bad.cmd,bad.len,0)==EFS_ERR_UNSUPPORTED);
    assert(apply_txn_batch_cmd(&hb,b.cmd,3,0)==EFS_ERR_UNSUPPORTED);
    assert(snapshot(many)==before);
    /* A single PREPARE the decoder refuses stops the group too, and writes nothing: cut anywhere before its payload,
     * no participant, an unknown kind. */
    len=prepare(cmd,&w,&parts,parts.shard[0],60,NULL,EFS_TXN_ABSENT,9);
    struct efs_txn_prepare_cmd dec;assert(efs_txn_prepare_decode(cmd,len,&dec)==EFS_OK && dec.plen);
    for(uint32_t cut=1;cut<len-dec.plen;cut++)assert(apply_txn_cmd(&hb,cmd,cut)==EFS_ERR_UNSUPPORTED);
    cmd[18]=0;assert(apply_txn_cmd(&hb,cmd,len)==EFS_ERR_UNSUPPORTED);cmd[18]=3;
    cmd[1]=200;assert(apply_txn_cmd(&hb,cmd,len)==EFS_ERR_UNSUPPORTED);
    assert(snapshot(many)==before);
    /* A command for another group's shard: refused, nothing applied. */
    struct efs_txn_parts mixed={0};mixed.n=2;mixed.shard[0]=1;mixed.shard[1]=2;
    batch_begin(&b,EFS_MD_CMD_PREPARE);
    for(unsigned i=0;i<2;i++){len=prepare(cmd,&w,&mixed,mixed.shard[i],50+i,NULL,EFS_TXN_ABSENT,9);batch_add(&b,cmd,len);}
    assert(efs_raft_shard_group(2)!=0);
    assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==EFS_ERR_INVAL && snapshot(many)==before);
    /* K290: the kinds one rename() puts in a group's entry (a merged forward), one by one and as one batch. */
    {struct efs_txid rn={{7}};struct efs_txn_parts p={0};p.n=2;p.shard[0]=1;p.shard[1]=3;
     /* fresh stores: the failure cases above wrote to `many` alone */
     struct efs_kv *one=efs_kv_mem_create(),*many=efs_kv_mem_create();assert(one&&many);
     struct efs_raft_host h1={.kv=one},hb={.kv=many};
     uint8_t key[EFS_KV_KEY_MAX],pay[256],v8[8]={0};uint32_t kl=0;
     batch_begin(&b,EFS_MD_CMD_PREPARE);
#define BOTH() do{assert(len && apply_txn_cmd(&h1,cmd,len)==EFS_OK);batch_add(&b,cmd,len);}while(0)
     len=prepare(cmd,&rn,&p,1,70,NULL,EFS_TXN_ABSENT,7);BOTH(); /* EXCL_VALUE: a name */
     assert(!efs_kv_key_pver(1,4300,key,&kl));
     len=pack_prep(cmd,EFS_TXN_EXCL,&rn,&p,key,kl,0,EFS_TXN_PUT,v8,8);BOTH();
     assert(!efs_kv_key_dseq(1,4301,0,key,&kl));
     len=pack_prep(cmd,EFS_TXN_GUARD,&rn,&p,key,kl,0,0,NULL,0);BOTH();
     struct efs_txn_reduce red={.max_mtime=5,.max_ctime=5};efs_txn_encode_reduce(pay,&red);
     assert(!efs_kv_key_lane(1,4302,1,0,key,&kl));
     len=pack_prep_raw(cmd,EFS_TXN_REDUCE,&rn,&p,key,kl,pay,EFS_TXN_REDUCE_WIRE);BOTH();
     efs_txn_encode_add(pay,1);assert(!efs_kv_key_dseq(1,4303,0,key,&kl));
     len=pack_prep_raw(cmd,EFS_TXN_REDUCE_ADD,&rn,&p,key,kl,pay,EFS_TXN_REDUCE_ADD_WIRE);BOTH();
     struct efs_txn_ino_delta d={.max_ctime=5};efs_txn_encode_ino_delta(pay,&d);
     assert(!efs_kv_key_inode(1,4304,key,&kl));
     {struct efs_meta_row row={.ino=4304,.generation=1,.mode=040755,.nlink=2,.layout=EFS_META_LAYOUT_LOCAL,.parent=1};
      uint8_t v[EFS_META_INO_BYTES];assert(!efs_meta_pack_inode(&row,v,sizeof(v)));
      assert(!efs_kv_put(one,key,kl,v,sizeof(v)) && !efs_kv_put(many,key,kl,v,sizeof(v)));}
     len=pack_prep_raw(cmd,EFS_TXN_REDUCE_INO,&rn,&p,key,kl,pay,EFS_TXN_REDUCE_INO_WIRE);BOTH();
     struct efs_opid_req q;struct efs_opid_reply rep;memset(&q,0,sizeof(q));memset(&rep,0,sizeof(rep));
     memset(q.id.client_uuid,9,sizeof(q.id.client_uuid));q.id.session_epoch=1;q.id.seq=rep.seq=1;
     efs_txn_encode_opid(pay,&q,&rep);assert(!efs_kv_key_opid(1,q.id.client_uuid,1,key,&kl));
     assert(!efs_session_establish(one,1,q.id.client_uuid,1) && !efs_session_establish(many,1,q.id.client_uuid,1));
     len=pack_prep_raw(cmd,EFS_TXN_REDUCE_OPID,&rn,&p,key,kl,pay,EFS_TXN_REDUCE_OPID_WIRE);BOTH();
#undef BOTH
     assert(b.n==7 && apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==EFS_OK);same(one,many);
     len=pack_decide(cmd,&rn,efs_txn_coordinator(&rn,&p),EFS_TXN_COMMIT,&p);
     if(efs_raft_shard_group(efs_txn_coordinator(&rn,&p))==0)
         assert(apply_txn_cmd(&h1,cmd,len)==apply_txn_cmd(&hb,cmd,len));
     pack_resolve(cmd,&rn,1,EFS_TXN_COMMIT);
     {int a1=apply_txn_cmd(&h1,cmd,22),a2=apply_txn_cmd(&hb,cmd,22);assert(a1==EFS_OK && a2==EFS_OK);}
     same(one,many);efs_kv_mem_free(one);efs_kv_mem_free(many);}
    efs_kv_mem_free(one);efs_kv_mem_free(many);
    puts("txn batch apply: same KV as single entries for PREPARE, conflicting PREPARE (first verdict, rest applied) and RESOLVE; IO stops at the failing command; malformed frames UNSUPPORTED; foreign shard refused; the seven kinds of a rename in one entry PASS");
    return 0;
}
'''
replay = r'''
#define main pub_stage_suite_main /* its fixtures only */
#include "test_pub_stage.c"
#undef main
#include "efs/meta_cmd.h"
#include "efs/protocol.h"
#define APPLY_LOG(...) ((void)0)
#define HOST_RETIRE_LEN 29u
#define HOST_SESS_GET 0
struct efs_raft_host {struct efs_kv *kv;uint32_t full_shard;struct efs_txid full_txid;};
static void host_rec_mark(struct efs_raft_host *h,uint32_t shard){(void)h;(void)shard;}
static inline void host_rec_note(struct efs_raft_host *h,uint32_t shard){host_rec_mark(h,shard);}
static uint64_t now_ns(void){return T0+1000;}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr32be(uint8_t *p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
static void wr64be(uint8_t *p,uint64_t v){wr32be(p,(uint32_t)(v>>32));wr32be(p+4,(uint32_t)v);}
''' + function('struct host_retire {') + r''';
/* What the finisher hands to the proposal. */
static uint8_t sent[4 + EFS_MD_TXN_BATCH_MAX * (2 + HOST_RETIRE_LEN)], sent_group;
static uint32_t sent_len, sent_n, sends;
static void host_retire_send(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen, uint32_t n)
{
    (void)h;
    sent_group = group;
    sent_n = n;
    sends++;
    memcpy(sent, cmd, sent_len = clen);
}
''' + function('static uint32_t pack_decide(') + function('static void pack_retire(') \
    + function('static void pack_resolve(') + function('static void pack_drop(') \
    + function('static int apply_txn_cmd(') + function('static uint32_t txn_batch_shard(') \
    + function('static int txn_batch_frame_check(') + function('static int apply_txn_batch_cmd(') \
    + function('static uint32_t pack_prep_raw(') + function('static int host_prepare_resendable(') \
    + function('const uint8_t *server_raft_host_prepare_txid(') + csrc.report_resend_rule(s) \
    + function('static int host_cmd_resendable(') \
    + function('static void host_txn_retire_many(') + r'''
#define SAME(kv, call, want, what)                                                          \
    do {                                                                                    \
        struct dump a_ = {0, 0}, b_ = {0, 0};                                               \
        CHECK(efs_kv_scan(kv, dump_cb, &a_) == EFS_OK, "dump");                             \
        CHECK((call) == (want), what);                                                      \
        CHECK(efs_kv_scan(kv, dump_cb, &b_) == EFS_OK && a_.h == b_.h && a_.n == b_.n,      \
              what ": the store is unchanged");                                             \
    } while (0)

/* One transaction on three shards: the inode shard, the other lane's shard and `x`, a shard of the inode
 * shard's group, so that one batched command can name two participants. */
struct unit {
    struct fixture f;
    struct efs_raft_host h;
    struct efs_txid t;
    struct efs_txn_parts parts;
    uint32_t x;
    uint8_t cmd[256];
};

static void unit_mint(struct unit *u, uint64_t n)
{
    mint(&u->t, n);
    uint32_t at = efs_txn_hash(&u->t) % 3;
    u->parts = (struct efs_txn_parts){.n = 3};
    u->parts.shard[at] = u->f.ish;
    u->parts.shard[(at + 1) % 3] = u->f.lsh1;
    u->parts.shard[(at + 2) % 3] = u->x;
}

static void unit_setup(struct unit *u, uint64_t n)
{
    setup(&u->f);
    u->h = (struct efs_raft_host){.kv = u->f.kv};
    u->x = 0;
    while (u->x == u->f.ish || u->x == u->f.lsh1 ||
           efs_raft_shard_group(u->x) != efs_raft_shard_group(u->f.ish))
        u->x++;
    unit_mint(u, n);
}

/* An exclusive PUT on shard x. */
static int prep_x(struct unit *u, unsigned id)
{
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    if (efs_kv_key_lane(u->x, 4200 + id, 1, 0, key, &kl) != EFS_OK)
        return EFS_ERR_INVAL;
    return efs_txn_prepare_excl(u->f.kv, &u->t, &u->parts, key, kl, 0, EFS_TXN_PUT, (const uint8_t *)"v", 1);
}

static int x_applied(struct unit *u, unsigned id)
{
    uint8_t key[EFS_KV_KEY_MAX], v[4];
    uint32_t kl = 0, vl = sizeof(v);
    return efs_kv_key_lane(u->x, 4200 + id, 1, 0, key, &kl) == EFS_OK &&
           efs_kv_get(u->f.kv, key, kl, v, &vl) == EFS_OK && vl == 1 && v[0] == 'v';
}

static int decide(struct unit *u, int dec)
{
    return apply_txn_cmd(&u->h, u->cmd, pack_decide(u->cmd, &u->t, u->f.ish, dec, &u->parts));
}

static int resolve(struct unit *u, uint32_t shard, int dec)
{
    pack_resolve(u->cmd, &u->t, shard, dec);
    return apply_txn_cmd(&u->h, u->cmd, 22);
}

static int drop(struct unit *u, uint32_t shard)
{
    pack_drop(u->cmd, &u->t, shard);
    return apply_txn_cmd(&u->h, u->cmd, 21);
}

static int retire(struct unit *u)
{
    pack_retire(u->cmd, &u->t, u->f.ish);
    return apply_txn_cmd(&u->h, u->cmd, HOST_RETIRE_LEN);
}

/* TXN_BATCH of RESOLVE or DROP for the inode shard and x. */
static int batched(struct unit *u, uint8_t sub, int dec)
{
    uint8_t *c = u->cmd;
    uint32_t at = 4, len = sub == EFS_MD_CMD_RESOLVE ? 22 : 21;
    uint32_t shards[2] = {u->f.ish, u->x};
    c[0] = EFS_MD_CMD_TXN_BATCH;
    c[1] = sub;
    c[2] = 0;
    c[3] = 2;
    for (int i = 0; i < 2; i++, at += len) {
        c[at++] = 0;
        c[at++] = (uint8_t)len;
        if (sub == EFS_MD_CMD_RESOLVE)
            pack_resolve(c + at, &u->t, shards[i], dec);
        else
            pack_drop(c + at, &u->t, shards[i]);
    }
    return apply_txn_batch_cmd(&u->h, c, at, efs_raft_shard_group(u->f.ish));
}

static void test_k205_replay(void)
{
    for (int commit = 0; commit < 2; commit++) {
        int dec = commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT;
        int opposite = commit ? EFS_TXN_ABORT : EFS_TXN_COMMIT;
        struct unit u;
        struct efs_meta_pub p0, p1;
        uint8_t dk[EFS_KV_KEY_MAX], nk[EFS_KV_KEY_MAX];
        uint32_t dl = 0, nl = 0;
        uint64_t seq = 0;

        unit_setup(&u, 20);
        struct fixture *f = &u.f;
        p0 = pub_of(f, 0, 0xA0, 0xD0);
        p1 = pub_of(f, 1, 0xB0, 0xD1);
        CHECK(efs_kv_key_dseq(f->lsh1, f->ino, 0, dk, &dl) == EFS_OK &&
              efs_kv_key_dentry(f->ish, EFS_ROOT_INO, "k205", nk, &nl) == EFS_OK, "keys");
        /* Staged chunks in both groups, the pin, plain intents, and a reduce, which a second apply
         * would count twice. */
        CHECK(prep_chunk(f, &u.t, &u.parts, &p0) == EFS_OK && prep_chunk(f, &u.t, &u.parts, &p1) == EFS_OK &&
              prep_pin(f, &u.t, &u.parts, f->row.content_epoch) == EFS_OK && prep_x(&u, 1) == EFS_OK &&
              efs_txn_prepare_excl(f->kv, &u.t, &u.parts, nk, nl, 0, EFS_TXN_DEL, NULL, 0) == EFS_OK &&
              efs_txn_prepare_add(f->kv, &u.t, &u.parts, dk, dl, 1) == EFS_OK, "prepare");

        CHECK(decide(&u, dec) == EFS_OK, "decide");
        SAME(f->kv, decide(&u, dec), EFS_OK, "DECIDE again");
        SAME(f->kv, decide(&u, opposite), EFS_ERR_PROTO, "the opposite DECIDE");
        CHECK(resolve(&u, f->lsh1, dec) == EFS_OK, "resolve lane");
        SAME(f->kv, resolve(&u, f->lsh1, dec), EFS_OK, "RESOLVE lane again");
        CHECK(batched(&u, EFS_MD_CMD_RESOLVE, dec) == EFS_OK, "batched resolve");
        SAME(f->kv, batched(&u, EFS_MD_CMD_RESOLVE, dec), EFS_OK, "batched RESOLVE again");
        SAME(f->kv, resolve(&u, f->ish, dec), EFS_OK, "RESOLVE inode shard after the batch");
        SAME(f->kv, decide(&u, dec), EFS_OK, "DECIDE after RESOLVE");
        CHECK(efs_txn_dseq_observe(f->kv, dk, dl, &seq) == EFS_OK && seq == (uint64_t)commit,
              "the reduce counted once");
        CHECK(gen_of(f, 0) == G(0, commit ? 0xD0 : 0xA0) && gen_of(f, 1) == G(1, commit ? 0xD1 : 0xB0) &&
              x_applied(&u, 1) == commit, "mappings");

        CHECK(retire(&u) == EFS_OK, "retire");
        SAME(f->kv, retire(&u), EFS_OK, "TXN_RETIRE again");
        SAME(f->kv, decide(&u, dec), EFS_OK, "DECIDE after RETIRE");
        SAME(f->kv, decide(&u, opposite), EFS_ERR_PROTO, "the opposite DECIDE after RETIRE");
        SAME(f->kv, resolve(&u, f->ish, dec), EFS_OK, "RESOLVE after RETIRE");
        SAME(f->kv, batched(&u, EFS_MD_CMD_RESOLVE, dec), EFS_OK, "batched RESOLVE after RETIRE");
        SAME(f->kv, drop(&u, f->ish), EFS_OK, "DROP after RETIRE");
        SAME(f->kv, batched(&u, EFS_MD_CMD_DROP, dec), EFS_OK, "batched DROP after RETIRE");
        CHECK(efs_meta_pub_pinned(f->kv, f->ino, f->row.generation) == EFS_OK, "no pin came back");

        /* DROP of prepared records, twice, single and batched. */
        CHECK(efs_meta_apply_get_inode(f->kv, f->ino, &f->row) == EFS_OK, "row");
        unit_mint(&u, 21);
        p1 = pub_of(f, 1, commit ? 0xD1 : 0xB0, 0xE1);
        CHECK(prep_chunk(f, &u.t, &u.parts, &p1) == EFS_OK &&
              prep_pin(f, &u.t, &u.parts, f->row.content_epoch) == EFS_OK && prep_x(&u, 2) == EFS_OK,
              "prepare to drop");
        CHECK(drop(&u, f->lsh1) == EFS_OK, "drop lane");
        SAME(f->kv, drop(&u, f->lsh1), EFS_OK, "DROP lane again");
        CHECK(batched(&u, EFS_MD_CMD_DROP, dec) == EFS_OK, "batched drop");
        SAME(f->kv, batched(&u, EFS_MD_CMD_DROP, dec), EFS_OK, "batched DROP again");
        CHECK(efs_meta_apply_check(f->kv) == EFS_OK, "check");
        efs_kv_mem_free(f->kv);
    }
}

/* A first copy that answers non-OK: a committed stage that can no longer be applied (its mapping is removed
 * here by hand) refuses the batched RESOLVE, the other shard still resolves, and the second copy repeats the
 * verdict without another write. */
static int test_k205_replay_refused(void)
{
    struct unit u;
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;

    unit_setup(&u, 22);
    struct fixture *f = &u.f;
    struct efs_meta_pub p0 = pub_of(f, 0, 0xA0, 0xC0);
    CHECK(prep_chunk(f, &u.t, &u.parts, &p0) == EFS_OK && prep_x(&u, 3) == EFS_OK &&
          decide(&u, EFS_TXN_COMMIT) == EFS_OK, "prepare and decide");
    CHECK(efs_kv_key_chunk(f->ish, f->ino, f->row.generation, 0, 0, key, &kl) == EFS_OK &&
          efs_kv_del(f->kv, key, kl) == EFS_OK && !gen_of(f, 0), "remove the mapping");
    int first = batched(&u, EFS_MD_CMD_RESOLVE, EFS_TXN_COMMIT);
    CHECK(first != EFS_OK && first != EFS_ERR_IO && x_applied(&u, 3), "refused, the other shard resolved");
    SAME(f->kv, batched(&u, EFS_MD_CMD_RESOLVE, EFS_TXN_COMMIT), first, "refused batched RESOLVE again");
    SAME(f->kv, resolve(&u, f->ish, EFS_TXN_COMMIT), first, "the refused shard alone");
    efs_kv_mem_free(f->kv);
    return first;
}

/* One encoded PREPARE. */
struct copy {uint8_t cmd[512], key[EFS_KV_KEY_MAX];uint32_t len, kl;};

static void pack_copy(struct copy *c, struct unit *u, int kind, const uint8_t *key, uint32_t kl,
                      const uint8_t *pay, uint32_t pn)
{
    c->len = pack_prep_raw(c->cmd, kind, &u->t, &u->parts, key, kl, pay, pn);
    memcpy(c->key, key, c->kl = kl);
    CHECK(c->len <= sizeof(c->cmd), "the copy fits");
}

static void pack_stage(struct copy *c, struct unit *u, const struct efs_meta_pub *p)
{
    uint8_t key[EFS_KV_KEY_MAX], pay[EFS_PUB_STAGE_PREPARE_LEN] = {0};
    uint32_t kl = 0;
    uint8_t lane = (uint8_t)(p->chunk_index % EFS_META_LANES);
    CHECK(efs_meta_pub_stage_encode(p, &g_session, pay) == EFS_OK &&
          efs_kv_key_chunk(efs_kv_lane_shard(p->ino, lane), p->ino, p->inode_gen, lane, p->chunk_index,
                           key, &kl) == EFS_OK, "stage");
    pack_copy(c, u, EFS_TXN_PUBLISH, key, kl, pay, sizeof(pay));
}

/* An exact-value PREPARE of lane row `id` on shard x. */
static void pack_lane(struct copy *c, struct unit *u, unsigned id, const char *expected, int op, const char *value)
{
    uint8_t key[EFS_KV_KEY_MAX], pay[64];
    uint32_t kl = 0, pn = 0;
    CHECK(efs_kv_key_lane(u->x, 4200 + id, 1, 0, key, &kl) == EFS_OK &&
          efs_txn_encode_excl_value(pay, sizeof(pay), &pn, (const uint8_t *)expected,
                                    expected ? (uint32_t)strlen(expected) : EFS_TXN_ABSENT, op,
                                    (const uint8_t *)value, value ? (uint32_t)strlen(value) : 0) == EFS_OK, "lane");
    pack_copy(c, u, EFS_TXN_EXCL_VALUE, key, kl, pay, pn);
}

static void lane_put(struct unit *u, unsigned id, const char *value)
{
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl = 0;
    CHECK(efs_kv_key_lane(u->x, 4200 + id, 1, 0, key, &kl) == EFS_OK &&
          efs_kv_put(u->f.kv, key, kl, (const uint8_t *)value, (uint32_t)strlen(value)) == EFS_OK, "lane row");
}

static int apply_copy(struct unit *u, const struct copy *c) { return apply_txn_cmd(&u->h, c->cmd, c->len); }

static struct dump dump_of(struct efs_kv *kv)
{
    struct dump d = {0, 0};
    CHECK(efs_kv_scan(kv, dump_cb, &d) == EFS_OK, "dump");
    return d;
}

#define COPIES 6
static void test_k205_prepare_replay(void)
{
    for (int commit = 0; commit < 2; commit++) {
        int dec = commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT;
        struct unit u;
        struct copy c[COPIES];
        uint8_t key[EFS_KV_KEY_MAX], pin[EFS_PUB_PIN_LEN], guard[EFS_TXN_GUARD_WIRE] = {0};
        uint32_t kl = 0, wrote = 0;

        unit_setup(&u, 23);
        struct fixture *f = &u.f;
        uint32_t shards[3] = {f->ish, f->lsh1, u.x};
        struct efs_meta_pub p0 = pub_of(f, 0, 0xA0, 0xD2), p1 = pub_of(f, 1, 0xB0, 0xD3);
        pack_stage(&c[0], &u, &p0);
        pack_stage(&c[1], &u, &p1);
        efs_meta_pub_pin_encode(f->row.generation, f->row.content_epoch,
                                p0.new_size > p1.new_size ? p0.new_size : p1.new_size, pin); /* K211: the unit's claim */
        CHECK(efs_kv_key_inode(f->ish, f->ino, key, &kl) == EFS_OK, "inode key");
        pack_copy(&c[2], &u, EFS_TXN_PUBLISH, key, kl, pin, sizeof(pin));
        CHECK(efs_kv_key_trunc_req(u.x, f->ino, g_session.client_uuid, g_session.session_epoch, 9, key,
                                   &kl) == EFS_OK, "request key");
        pack_copy(&c[3], &u, EFS_TXN_GUARD, key, kl, guard, sizeof(guard));
        lane_put(&u, 6, "mark");
        pack_lane(&c[4], &u, 5, NULL, EFS_TXN_DEL, NULL);
        pack_lane(&c[5], &u, 6, "mark", EFS_TXN_PUT, "mark");

        for (int i = 0; i < COPIES; i++) {
            CHECK(host_cmd_resendable(c[i].cmd, c[i].len), "resendable");
            CHECK(apply_copy(&u, &c[i]) == EFS_OK, "prepare");
            SAME(f->kv, apply_copy(&u, &c[i]), EFS_OK, "PREPARE again, undecided");
        }
        CHECK(decide(&u, dec) == EFS_OK, "decide");
        for (int i = 0; i < 3; i++) CHECK(resolve(&u, shards[i], dec) == EFS_OK, "resolve");
        CHECK(retire(&u) == EFS_OK, "retire");
        for (int i = 0; i < COPIES; i++) {
            struct dump before = dump_of(f->kv);
            uint64_t was = 0, is = 0;
            CHECK(efs_txn_ver_get(f->kv, c[i].key, c[i].kl, &was) == EFS_OK, "version");
            int rc = apply_copy(&u, &c[i]);
            struct dump late = dump_of(f->kv);
            CHECK(rc == EFS_OK || rc == EFS_ERR_STALE || rc == EFS_ERR_BUSY, "a late copy's answer");
            wrote += late.h != before.h || late.n != before.n;
            /* recovery: the recorded verdict, then every part */
            CHECK(decide(&u, EFS_TXN_ABORT) == (commit ? EFS_ERR_PROTO : EFS_OK), "recovery's DECIDE");
            for (int j = 0; j < 3; j++) CHECK(resolve(&u, shards[j], dec) == EFS_OK, "recovery's RESOLVE");
            CHECK(retire(&u) == EFS_OK, "recovery's RETIRE");
            for (int j = 0; j < 3; j++) CHECK(drop(&u, shards[j]) == EFS_OK, "DROP");
            /* A committed exact-value write counts the row's version up, whatever it writes: the late truncate
             * mark leaves exactly that behind. No PREPARE guards a lane row by version. */
            CHECK(efs_txn_ver_get(f->kv, c[i].key, c[i].kl, &is) == EFS_OK, "version after");
            CHECK(is == was + (commit && i >= 4), "only a committed lane mark counts its row up");
            if (is != was) {
                uint8_t vk[EFS_KV_KEY_MAX], be[8];
                uint32_t vl = 0;
                wr32be(be, (uint32_t)(was >> 32));
                wr32be(be + 4, (uint32_t)was);
                CHECK(efs_kv_key_ver(c[i].key, c[i].kl, vk, &vl) == EFS_OK &&
                      efs_kv_put(f->kv, vk, vl, be, 8) == EFS_OK, "count it back");
            }
            struct dump after = dump_of(f->kv);
            CHECK(after.h == before.h && after.n == before.n, "the late copy left no change");
        }
        CHECK(wrote >= 3, "the late copies did write records");
        CHECK(gen_of(f, 0) == G(0, commit ? 0xD2 : 0xA0) && gen_of(f, 1) == G(1, commit ? 0xD3 : 0xB0),
              "mappings");
        CHECK(efs_meta_apply_check(f->kv) == EFS_OK, "check");
        efs_kv_mem_free(f->kv);
    }
}

/* K121: the stamp of an existing lane row may be sent again. The values are the real stamp's (efs_meta_pin_stamp).
 * The lane rows are made up and there is no inode row: each case checks the row's bytes, not the file's size. */
#define LANE_N 96
static void lane_bytes(uint8_t *v, uint64_t end, uint64_t seq, uint64_t fence)
{
    memset(v, 0, LANE_N);
    wr64be(v, end); wr64be(v + 8, 9); wr64be(v + 24, seq); wr64be(v + 32, fence);
}
static void pack_value(struct copy *c, struct unit *u, unsigned id, const uint8_t *expected, uint32_t en,
                       const uint8_t *value, uint32_t vn)
{
    uint8_t key[EFS_KV_KEY_MAX], pay[9 + 2 * LANE_N + 8];
    uint32_t kl = 0, pn = 0;
    CHECK(efs_kv_key_lane(u->x, 4200 + id, 1, 0, key, &kl) == EFS_OK &&
          efs_txn_encode_excl_value(pay, sizeof(pay), &pn, en == EFS_TXN_ABSENT ? NULL : expected, en, EFS_TXN_PUT,
                                    value, vn) == EFS_OK, "lane value");
    pack_copy(c, u, EFS_TXN_EXCL_VALUE, key, kl, pay, pn);
}
static int lane_is(struct unit *u, unsigned id, const uint8_t *want)
{
    uint8_t key[EFS_KV_KEY_MAX], v[LANE_N + 8];
    uint32_t kl = 0, vl = sizeof(v);
    return efs_kv_key_lane(u->x, 4200 + id, 1, 0, key, &kl) == EFS_OK &&
           efs_kv_get(u->f.kv, key, kl, v, &vl) == EFS_OK && vl == LANE_N && !memcmp(v, want, LANE_N);
}
static void test_k121_stamp_resend(void)
{
    static struct efs_meta_pin_plan plan;
    uint8_t was[LANE_N], to[LANE_N], bad[LANE_N], key[EFS_KV_KEY_MAX], cmd[2048];
    uint32_t kl = 0;

    memset(&plan, 0, sizeof(plan));
    lane_bytes(was, 77, 5, 3);
    plan.npins = 1;
    memcpy(plan.pins[0].expected, was, LANE_N);
    plan.pins[0].expected_len = LANE_N;
    CHECK(efs_meta_pin_stamp(&plan, 4) == EFS_OK && plan.pins[0].new_len == LANE_N, "stamp");
    memcpy(to, plan.pins[0].value, LANE_N);
    CHECK(efs_meta_pin_stamped(was, to, LANE_N), "the stamp's own value");

    /* Late first copy: after COMMIT, after ABORT, after ABORT and RETIRE. `second`: the second copy is the one that
     * prepared (same bytes), another file's lane having moved in between. */
    for (int end = 0; end < 3; end++) {
        int dec = end == 0 ? EFS_TXN_COMMIT : EFS_TXN_ABORT;
        struct unit u;
        struct copy c, other;
        unit_setup(&u, 31);
        struct fixture *f = &u.f;
        CHECK(efs_kv_key_lane(u.x, 4208, 1, 0, key, &kl) == EFS_OK && efs_kv_put(f->kv, key, kl, was, LANE_N) == EFS_OK,
              "lane row");
        pack_value(&c, &u, 8, was, LANE_N, to, LANE_N);
        CHECK(host_cmd_resendable(c.cmd, c.len), "a stamp of an existing lane is resendable");
        CHECK(apply_copy(&u, &c) == EFS_OK, "prepare");
        lane_put(&u, 9, "another file's shrink");
        SAME(f->kv, apply_copy(&u, &c), EFS_OK, "the second send, undecided");
        CHECK(decide(&u, dec) == EFS_OK && resolve(&u, u.x, dec) == EFS_OK, "decide and resolve");
        if (end != 1) CHECK(retire(&u) == EFS_OK, "retire");
        CHECK(lane_is(&u, 8, end == 0 ? to : was), "the row after the verdict");
        int rc = apply_copy(&u, &c);
        CHECK(rc == (end == 0 ? EFS_ERR_STALE : EFS_OK), "the late copy: STALE after COMMIT, parks after ABORT");
        CHECK(lane_is(&u, 8, end == 0 ? to : was), "a late PREPARE writes no row");
        if (end) { /* a stray intent: another transaction on the lane waits for it */
            struct unit next = u;
            unit_mint(&next, 32);
            pack_value(&other, &next, 8, was, LANE_N, to, LANE_N);
            CHECK(apply_copy(&next, &other) == EFS_ERR_BUSY, "the lane is BUSY behind the stray intent");
            CHECK(decide(&u, EFS_TXN_ABORT) == EFS_OK, "recovery's DECIDE says ABORT");
            CHECK(resolve(&u, u.x, EFS_TXN_ABORT) == EFS_OK && lane_is(&u, 8, was), "recovery drops it");
            CHECK(apply_copy(&next, &other) == EFS_OK, "and the next shrink's pin goes in");
        } else if (end == 0) {
            CHECK(decide(&u, EFS_TXN_ABORT) == EFS_ERR_PROTO, "a committed decision never turns into ABORT");
            CHECK(resolve(&u, u.x, dec) == EFS_OK && lane_is(&u, 8, to), "recovery leaves the stamp");
        }
        efs_kv_mem_free(f->kv);
    }

    /* What is not taken: any other value, and an absent row (the whole batch with it). */
    struct unit u;
    struct copy c, mark;
    unit_setup(&u, 33);
#define NOT_TAKEN(change, what)                                                                  \
    do {                                                                                         \
        memcpy(bad, to, LANE_N);                                                                 \
        change;                                                                                  \
        pack_value(&c, &u, 8, was, LANE_N, bad, LANE_N);                                         \
        CHECK(!host_cmd_resendable(c.cmd, c.len), what);                                         \
    } while (0)
    NOT_TAKEN(wr64be(bad + 24, 7), "seq + 2 (a utimens image also moves it)");
    NOT_TAKEN(wr64be(bad + 40, 1), "another mtime_gen");
    NOT_TAKEN(wr64be(bad, 1), "an EOF claim kept");
    NOT_TAKEN(wr64be(bad + 48, 1), "an append bar");
    NOT_TAKEN(wr64be(bad + 32, 2), "a fence below the expected one");
    NOT_TAKEN(wr64be(bad + 32, UINT64_MAX), "a retired directory lane");
    NOT_TAKEN((wr64be(bad + 32, 3), wr64be(bad + 24, 6), wr64be(bad, 0)), "the same fence");
    pack_value(&c, &u, 8, NULL, EFS_TXN_ABSENT, to, LANE_N);
    CHECK(!host_cmd_resendable(c.cmd, c.len), "an absent lane keeps the wait");
    /* A batch needs every member: one absent lane keeps the group's whole PREPARE batch on the long wait. */
    pack_value(&mark, &u, 8, was, LANE_N, to, LANE_N);
    for (int absent = 0; absent < 2; absent++) {
        uint32_t at = 4;
        if (!absent) pack_value(&c, &u, 9, was, LANE_N, to, LANE_N);
        else pack_value(&c, &u, 9, NULL, EFS_TXN_ABSENT, to, LANE_N);
        cmd[0] = EFS_MD_CMD_TXN_BATCH; cmd[1] = EFS_MD_CMD_PREPARE; cmd[2] = 0; cmd[3] = 2;
        const struct copy *m[2] = {&mark, &c};
        for (int i = 0; i < 2; i++) {
            cmd[at] = (uint8_t)(m[i]->len >> 8); cmd[at + 1] = (uint8_t)m[i]->len;
            memcpy(cmd + at + 2, m[i]->cmd, m[i]->len);
            at += 2 + m[i]->len;
        }
        CHECK(host_cmd_resendable(cmd, at) == !absent, "a batch of stamps, and with one absent lane");
    }
#undef NOT_TAKEN
    efs_kv_mem_free(u.f.kv);
}

/* Why no other exact value is sent again: after the row has returned to the expected bytes (an append's
 * completion clearing its bar), the late copy applies and recovery's RESOLVE of the committed transaction puts the
 * old value back. */
static void test_k205_prepare_not_resent(void)
{
    struct unit u;
    struct copy c;
    uint8_t key[EFS_KV_KEY_MAX], v[8];
    uint32_t kl = 0, vl = sizeof(v);

    unit_setup(&u, 24);
    lane_put(&u, 7, "open");
    pack_lane(&c, &u, 7, "open", EFS_TXN_PUT, "bar!");
    CHECK(!host_cmd_resendable(c.cmd, c.len), "not resendable");
    CHECK(apply_copy(&u, &c) == EFS_OK && decide(&u, EFS_TXN_COMMIT) == EFS_OK &&
          resolve(&u, u.x, EFS_TXN_COMMIT) == EFS_OK && retire(&u) == EFS_OK, "commit");
    lane_put(&u, 7, "open");
    CHECK(apply_copy(&u, &c) == EFS_OK && decide(&u, EFS_TXN_ABORT) == EFS_ERR_PROTO &&
          resolve(&u, u.x, EFS_TXN_COMMIT) == EFS_OK, "the late copy and its recovery");
    CHECK(efs_kv_key_lane(u.x, 4207, 1, 0, key, &kl) == EFS_OK && efs_kv_get(u.f.kv, key, kl, v, &vl) == EFS_OK &&
          vl == 4 && !memcmp(v, "bar!", 4), "the old value is back: a lost update");
    efs_kv_mem_free(u.f.kv);
}

/* A late copy of a chunk stage that applies behind its transaction's verdict, then a shrink, then recovery's
 * RESOLVE; no pin comes with it, which would refuse the shrink. After COMMIT (the resent copy committed, the first one
 * is late) the record is published and nothing is staged (K209). After ABORT (no copy applied before the verdict: the
 * resent copy is the late one) the stage is written and the RESOLVE removes it behind the shrink. */
static void test_k205_late_stage_then_shrink(void)
{
    for (int commit = 0; commit < 2; commit++)
        for (int retired = 0; retired < 2; retired++) {
            int dec = commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT;
            struct unit u;
            struct copy c[2];

            unit_setup(&u, 25);
            struct fixture *f = &u.f;
            struct coord_ctx cc = {.kv = f->kv};
            uint32_t shards[3] = {f->ish, f->lsh1, u.x};
            struct efs_meta_pub p0 = pub_of(f, 0, 0xA0, 0xD4), p1 = pub_of(f, 1, 0xB0, 0xD5);
            pack_stage(&c[0], &u, &p0);
            pack_stage(&c[1], &u, &p1);
            if (commit)
                CHECK(apply_copy(&u, &c[0]) == EFS_OK && apply_copy(&u, &c[1]) == EFS_OK, "the copy that counts");
            CHECK(decide(&u, dec) == EFS_OK, "decide");
            for (int j = 0; j < 3; j++) CHECK(resolve(&u, shards[j], dec) == EFS_OK, "resolve");
            if (retired) CHECK(retire(&u) == EFS_OK, "retire before the late copy");
            CHECK(apply_copy(&u, &c[0]) == EFS_OK && apply_copy(&u, &c[1]) == EFS_OK, "the late copy");
            if (!retired) CHECK(retire(&u) == EFS_OK, "retire after the late copy");
            CHECK(shrink(f) == EFS_OK, "the shrink applies over the late stage");
            for (uint32_t ci = 0; ci < 2; ci++) {
                uint32_t shard = ci ? f->lsh1 : f->ish;
                int staged = efs_meta_pub_stage_peek(f->kv, f->ino, f->row.generation, ci, NULL, NULL);
                CHECK(staged == (commit ? EFS_ERR_NOT_FOUND : EFS_OK), "the late copy stages only an unpublished record");
                CHECK(resolve(&u, shard, dec) == EFS_OK && resolve(&u, shard, dec) == EFS_OK, "recovery's RESOLVE");
                CHECK(efs_meta_pub_stage_peek(f->kv, f->ino, f->row.generation, ci, NULL, NULL) == EFS_ERR_NOT_FOUND,
                      "no stage left behind");
                CHECK(efs_meta_pub_stage_visible(f->kv, f->ino, f->row.generation, ci, coord_fn, &cc, NULL) == EFS_OK,
                      "the chunk's readers");
            }
            CHECK(gen_of(f, 0) == G(0, commit ? 0xD4 : 0xA0), "the mapping the shrink kept");
            CHECK(efs_meta_apply_check(f->kv) == EFS_OK, "check");
            efs_kv_mem_free(f->kv);
        }
}

/* A PREPARE with a key of row kind `row` and an arbitrary payload; the rule reads no more than this. */
static uint32_t raw(uint8_t *out, int kind, uint8_t row, unsigned nparts, uint32_t klen,
                    const uint8_t *pay, uint32_t pn)
{
    static struct efs_txn_parts parts;
    uint8_t key[EFS_KV_KEY_MAX + 1] = {0};
    struct efs_txid t = {{9, 8, 7}};
    memset(&parts, 0, sizeof(parts));
    parts.n = (uint8_t)nparts;
    key[2] = row;
    return pack_prep_raw(out, kind, &t, &parts, key, klen, pay, pn);
}

static uint32_t exact(uint8_t *pay, int op, uint32_t en, const char *e, uint32_t vn, const char *v)
{
    uint32_t bytes = en == EFS_TXN_ABSENT ? 0 : en;
    pay[0] = (uint8_t)op;
    wr32be(pay + 1, en);
    wr32be(pay + 5, vn);
    memcpy(pay + 9, e, bytes);
    memcpy(pay + 9 + bytes, v, vn);
    return 9 + bytes + vn;
}

/* One-member and two-member batches built from encoded commands. */
static uint32_t frame(uint8_t *out, uint8_t sub, unsigned count, const struct copy *a, const struct copy *b)
{
    uint32_t at = 4;
    out[0] = EFS_MD_CMD_TXN_BATCH;
    out[1] = sub;
    out[2] = 0;
    out[3] = (uint8_t)count;
    for (const struct copy *c = a; c; c = c == a ? b : NULL) {
        out[at++] = (uint8_t)(c->len >> 8);
        out[at++] = (uint8_t)c->len;
        memcpy(out + at, c->cmd, c->len);
        at += c->len;
    }
    return at;
}

/* Both commands use real publication pins and the inode-group apply. A
 * stale epoch in a sibling prepare cannot turn a refused grant into STALE. */
static void test_delegation_batch_verdict(void)
{
    struct unit u;
    struct copy stale, refused;
    uint8_t key[EFS_KV_KEY_MAX], pin[EFS_PUB_PIN_LEN], cmd[2048];
    uint32_t kl=0;
    unit_setup(&u, 731);
    struct fixture *f=&u.f;
    CHECK(efs_kv_key_inode(f->ish, f->ino, key, &kl)==EFS_OK, "pin key");
    efs_meta_pub_pin_encode(f->row.generation, f->row.content_epoch+1, 0, pin);
    pack_copy(&stale, &u, EFS_TXN_PUBLISH, key, kl, pin, sizeof(pin));
    efs_meta_pub_pin_encode(f->row.generation, f->row.content_epoch, 0, pin);
    memcpy(pin+25, g_session.client_uuid, 16);
    wr32be(pin+41, g_session.session_epoch);
    wr64be(pin+45, 97);
    pack_copy(&refused, &u, EFS_TXN_PUBLISH, key, kl, pin, sizeof(pin));
    CHECK(apply_copy(&u,&stale)==EFS_ERR_STALE && apply_copy(&u,&refused)==EFS_ERR_DELEGATION,
          "independent stale and wrong-grant prepare verdicts");
    for (int reverse=0; reverse<2; reverse++) {
        uint32_t len=frame(cmd,EFS_MD_CMD_PREPARE,2,reverse?&refused:&stale,reverse?&stale:&refused);
        CHECK(apply_txn_batch_cmd(&u.h,cmd,len,efs_raft_shard_group(f->ish))==EFS_ERR_DELEGATION,
              "a wrong grant forbids stale replay in either batch order");
    }
    CHECK(efs_meta_pub_pinned(f->kv,f->ino,f->row.generation)==EFS_OK,"no pin admitted");
    efs_kv_mem_free(f->kv);
}

static void test_k205_prepare_rule(void)
{
    static uint8_t cmd[2048], big[4096];
    uint8_t pay[64];
    uint32_t pn = exact(pay, EFS_TXN_PUT, 4, "same", 4, "same"), n;
    const uint8_t rows[] = {EFS_KV_KIND_INODE, EFS_KV_KIND_CHUNK, EFS_KV_KIND_LANE, EFS_KV_KIND_SESS_LOCAL,
                            EFS_KV_KIND_TRUNC_REQ};

    for (int kind = 0; kind < 256; kind++)
        for (unsigned r = 0; r < sizeof(rows); r++) {
            int want = (kind == EFS_TXN_PUBLISH &&
                        (rows[r] == EFS_KV_KIND_INODE || rows[r] == EFS_KV_KIND_CHUNK)) ||
                       (kind == EFS_TXN_GUARD && rows[r] == EFS_KV_KIND_TRUNC_REQ) ||
                       (kind == EFS_TXN_EXCL_VALUE && rows[r] == EFS_KV_KIND_LANE) ||
                       /* K205: apply refuses or cannot match a late copy, whatever the row */
                       kind == EFS_TXN_EXCL_VALUE_ONCE || kind == EFS_TXN_GUARD_VALUE_ONCE ||
                       kind == EFS_TXN_REDUCE_OPID_ONCE; /* K218 */
            n = raw(cmd, kind, rows[r], 2, 8, pay, pn);
            CHECK(host_cmd_resendable(cmd, n) == want, "kind and row");
        }
#define EXACT(want, what, ...)                                                          \
    do {                                                                                \
        pn = exact(pay, __VA_ARGS__);                                                   \
        n = raw(cmd, EFS_TXN_EXCL_VALUE, EFS_KV_KIND_LANE, 2, 8, pay, pn);              \
        CHECK(host_cmd_resendable(cmd, n) == (want), what);                             \
    } while (0)
    EXACT(1, "absent stays absent", EFS_TXN_DEL, EFS_TXN_ABSENT, "", 0, "");
    EXACT(1, "empty stays empty", EFS_TXN_PUT, 0, "", 0, "");
    EXACT(0, "creates the row", EFS_TXN_PUT, EFS_TXN_ABSENT, "", 4, "same");
    EXACT(0, "deletes the row", EFS_TXN_DEL, 4, "same", 0, "");
    EXACT(0, "other bytes", EFS_TXN_PUT, 4, "same", 4, "sane");
    EXACT(0, "longer value", EFS_TXN_PUT, 4, "same", 5, "samee");
    EXACT(0, "a DEL carrying a value", EFS_TXN_DEL, EFS_TXN_ABSENT, "", 1, "x");
    EXACT(0, "a DEL of equal bytes", EFS_TXN_DEL, 4, "same", 4, "same");
    EXACT(0, "an unknown op", 2, 4, "same", 4, "same");
    EXACT(0, "an absent row given an empty value", EFS_TXN_PUT, EFS_TXN_ABSENT, "", 0, "");
    pn = exact(pay, EFS_TXN_DEL, EFS_TXN_ABSENT, "", 0, "");
    wr32be(pay + 5, 1); /* a value length with no value behind it */
    n = raw(cmd, EFS_TXN_EXCL_VALUE, EFS_KV_KIND_LANE, 2, 8, pay, pn);
    CHECK(!host_cmd_resendable(cmd, n), "an absent row with a value length");
    pn = exact(pay, EFS_TXN_DEL, EFS_TXN_ABSENT, "", 0, "");
    n = raw(cmd, EFS_TXN_EXCL_VALUE, EFS_KV_KIND_LANE, 2, 8, pay, pn);
    cmd[n] = 0;
    CHECK(!host_cmd_resendable(cmd, n + 1), "a byte after an absent row's DEL");
    pn = exact(pay, EFS_TXN_PUT, 4, "same", 4, "same");
    wr32be(pay + 5, 5); /* the declared value length disagrees with an equal-looking frame */
    n = raw(cmd, EFS_TXN_EXCL_VALUE, EFS_KV_KIND_LANE, 2, 8, pay, pn);
    CHECK(!host_cmd_resendable(cmd, n), "lengths that differ");
    wr32be(pay + 1, 0x80000000u); /* twice this wraps to 0 */
    wr32be(pay + 5, 0x80000000u);
    n = raw(cmd, EFS_TXN_EXCL_VALUE, EFS_KV_KIND_LANE, 2, 8, pay, 9);
    CHECK(!host_cmd_resendable(cmd, n), "a length no record can have");
    /* every truncation and one byte too many */
    pn = exact(pay, EFS_TXN_PUT, 4, "same", 4, "same");
    n = raw(cmd, EFS_TXN_EXCL_VALUE, EFS_KV_KIND_LANE, 2, 8, pay, pn);
    for (uint32_t cut = 0; cut < n; cut++) {
        uint8_t *exactly = malloc(cut ? cut : 1);
        memcpy(exactly, cmd, cut);
        CHECK(!host_cmd_resendable(exactly, cut), "a truncated command");
        free(exactly);
    }
    cmd[n] = 0;
    CHECK(!host_cmd_resendable(cmd, n + 1), "a byte too many");
    n = raw(cmd, EFS_TXN_PUBLISH, EFS_KV_KIND_CHUNK, 2, 8, pay, 0);
    for (uint32_t cut = 0; cut < n; cut++) {
        uint8_t *exactly = malloc(cut ? cut : 1);
        memcpy(exactly, cmd, cut);
        CHECK(!host_cmd_resendable(exactly, cut), "a truncated publication");
        free(exactly);
    }
    CHECK(host_cmd_resendable(cmd, n), "the whole one");
    n = raw(big, EFS_TXN_PUBLISH, EFS_KV_KIND_CHUNK, 0, 8, pay, 0);
    CHECK(!host_cmd_resendable(big, n), "no participant");
    n = raw(big, EFS_TXN_PUBLISH, EFS_KV_KIND_CHUNK, EFS_TXN_MAX_PART, 8, pay, 0);
    CHECK(host_cmd_resendable(big, n), "the most participants");
    memmove(big + 23, big + 19, n - 19); /* one more shard than a transaction can name, otherwise whole */
    big[18] = EFS_TXN_MAX_PART + 1;
    CHECK(!host_cmd_resendable(big, n + 4), "too many participants");
    pay[0] = EFS_KV_KIND_CHUNK; /* where a short key's row byte would be read */
    n = raw(cmd, EFS_TXN_PUBLISH, EFS_KV_KIND_CHUNK, 2, 2, pay, 8);
    CHECK(!host_cmd_resendable(cmd, n), "a key too short to name its row");
    n = raw(cmd, EFS_TXN_PUBLISH, EFS_KV_KIND_CHUNK, 2, EFS_KV_KEY_MAX + 1, pay, 0);
    CHECK(!host_cmd_resendable(cmd, n), "a key too long");

    /* batches */
    static struct copy a, b;
    a.len = raw(a.cmd, EFS_TXN_PUBLISH, EFS_KV_KIND_CHUNK, 2, 8, pay, 0);
    b.len = raw(b.cmd, EFS_TXN_GUARD, EFS_KV_KIND_TRUNC_REQ, 2, 8, pay, 8);
    n = frame(cmd, EFS_MD_CMD_PREPARE, 2, &a, &b);
    CHECK(host_cmd_resendable(cmd, n), "a batch of two that qualify");
    for (uint32_t cut = 0; cut < n; cut++) {
        uint8_t *exactly = malloc(cut ? cut : 1);
        memcpy(exactly, cmd, cut);
        CHECK(!host_cmd_resendable(exactly, cut), "a truncated batch");
        free(exactly);
    }
    cmd[n] = 0;
    CHECK(!host_cmd_resendable(cmd, n + 1), "a byte after the batch");
    cmd[3] = 3;
    CHECK(!host_cmd_resendable(cmd, n), "a member short");
    n = frame(cmd, EFS_MD_CMD_PREPARE, 1, &a, NULL);
    CHECK(!host_cmd_resendable(cmd, n), "a batch of one is not a form the host sends");
    n = frame(cmd, EFS_MD_CMD_PREPARE, 0, NULL, NULL);
    CHECK(!host_cmd_resendable(cmd, n), "an empty batch");
    static struct copy bad;
    bad.len = raw(bad.cmd, EFS_TXN_GUARD_VALUE, EFS_KV_KIND_SESS_LOCAL, 2, 8, pay, 8);
    n = frame(cmd, EFS_MD_CMD_PREPARE, 2, &a, &bad);
    CHECK(!host_cmd_resendable(cmd, n), "one member that does not qualify, last");
    n = frame(cmd, EFS_MD_CMD_PREPARE, 2, &bad, &a);
    CHECK(!host_cmd_resendable(cmd, n), "and first");
    bad = a;
    bad.cmd[0] = EFS_MD_CMD_RESOLVE;
    n = frame(cmd, EFS_MD_CMD_PREPARE, 2, &a, &bad);
    CHECK(!host_cmd_resendable(cmd, n), "a member that is not a PREPARE");
    n = frame(cmd, EFS_MD_CMD_RESOLVE, 2, &a, &b);
    CHECK(host_cmd_resendable(cmd, n), "a RESOLVE batch as before");

    /* the transaction a PREPARE names */
    n = frame(cmd, EFS_MD_CMD_PREPARE, 2, &a, &b);
    CHECK(server_raft_host_prepare_txid(cmd, n) == cmd + 8, "a batch's first member");
    CHECK(server_raft_host_prepare_txid(a.cmd, a.len) == a.cmd + 2, "a plain PREPARE");
    CHECK(!server_raft_host_prepare_txid(a.cmd, 17) && !server_raft_host_prepare_txid(cmd, 23), "short");
    cmd[1] = EFS_MD_CMD_RESOLVE;
    cmd[6] = EFS_MD_CMD_RESOLVE;
    CHECK(!server_raft_host_prepare_txid(cmd, n), "a RESOLVE batch");
    a.cmd[0] = EFS_MD_CMD_DECIDE;
    CHECK(!server_raft_host_prepare_txid(a.cmd, a.len), "a DECIDE");
}

/* K205: a size report may be sent twice when every record is ticketed (also one that settles a deleted file's ticket: a REJECTED ticket answers it again). */
static void test_k205_report_rule(void)
{
    static uint8_t cmd[HOST_REPORT_PREFIX_LEN + 2 * HOST_REPORT_REC_LEN + 1];
    const uint32_t one = HOST_REPORT_PREFIX_LEN + HOST_REPORT_REC_LEN, two = one + HOST_REPORT_REC_LEN;
    cmd[0] = EFS_MD_CMD_REPORT_PUBLISH;
    for (uint32_t off = HOST_REPORT_PREFIX_LEN; off < two; off += HOST_REPORT_REC_LEN) {
        cmd[off] = EFS_MD_CMD_PUBLISH;
        cmd[off + HOST_PUBLISH_LEN - 1] = HOST_PUB_F_TICKETED;
    }
    for (uint32_t cut = 0; cut <= two + 1; cut++) {
        uint8_t *exactly = malloc(cut ? cut : 1);
        memcpy(exactly, cmd, cut);
        CHECK(host_cmd_resendable(exactly, cut) == (cut == one || cut == two), "whole records only");
        free(exactly);
    }
    for (uint32_t off = HOST_REPORT_PREFIX_LEN; off < two; off += HOST_REPORT_REC_LEN) {
        uint8_t *flags = &cmd[off + HOST_PUBLISH_LEN - 1];
        *flags = (uint8_t)~HOST_PUB_F_REJECT_GONE;
        CHECK(host_cmd_resendable(cmd, two), "the other flags do not matter");
        *flags = (uint8_t)~HOST_PUB_F_TICKETED & (uint8_t)~HOST_PUB_F_REJECT_GONE;
        CHECK(!host_cmd_resendable(cmd, two), "a record without a ticket");
        *flags = HOST_PUB_F_TICKETED | HOST_PUB_F_REJECT_GONE;
        CHECK(host_cmd_resendable(cmd, two), "a record that settles a deleted file's ticket");
        *flags = HOST_PUB_F_TICKETED;
        cmd[off] = EFS_MD_CMD_PREPARE;
        CHECK(!host_cmd_resendable(cmd, two), "a record that is not a publication");
        cmd[off] = EFS_MD_CMD_PUBLISH;
    }
}

#define BATCH(u) apply_txn_batch_cmd(&(u)->h, sent, sent_len, sent_group)

/* K204: three decided transactions with a pin each, on two stores built alike. */
static void test_k204_retire_batch(void)
{
    struct unit u[2][3], ghost[2];

    CHECK(EFS_MD_TXN_BATCH_MAX * (3 + EFS_TXN_RETIRE_SCAN + EFS_PUB_STAGE_RESOLVE_MAX) <= EFS_KV_APPLY_KEYS,
          "the most keys one retire batch writes fit an apply scope");
    for (int s = 0; s < 2; s++) {
        unit_setup(&u[s][0], 40);
        for (int i = 1; i < 3; i++) {
            u[s][i] = u[s][0];
            unit_mint(&u[s][i], 40 + i);
        }
        ghost[s] = u[s][0];
        unit_mint(&ghost[s], 49); /* never decided */
        for (int i = 0; i < 3; i++) {
            struct unit *w = &u[s][i];
            CHECK(prep_x(w, 30 + i) == EFS_OK && prep_pin(&w->f, &w->t, &w->parts, w->f.row.content_epoch) == EFS_OK &&
                  decide(w, EFS_TXN_COMMIT) == EFS_OK && resolve(w, w->x, EFS_TXN_COMMIT) == EFS_OK &&
                  resolve(w, w->f.ish, EFS_TXN_COMMIT) == EFS_OK, "a decided transaction");
        }
    }
    struct fixture *f = &u[0][0].f;
    CHECK(dump_of(f->kv).h == dump_of(u[1][0].f.kv).h, "the two stores start alike");
    struct host_retire r[3] = {{u[0][0].t, f->ish}, {ghost[0].t, f->ish}, {u[0][1].t, f->ish}};
    sends = 0;
    host_txn_retire_many(&u[0][0].h, r, 3);
    CHECK(sends == 1 && sent_n == 3 && sent_group == efs_raft_shard_group(f->ish) && sent[0] == EFS_MD_CMD_TXN_BATCH &&
          sent[1] == EFS_MD_CMD_TXN_RETIRE, "one entry of three");
    CHECK(host_cmd_resendable(sent, sent_len), "the batch is resendable");
    CHECK(BATCH(&u[0][0]) == EFS_ERR_NOT_FOUND, "the refused retire is the verdict");
    CHECK(retire(&u[1][0]) == EFS_OK && retire(&ghost[1]) == EFS_ERR_NOT_FOUND && retire(&u[1][1]) == EFS_OK,
          "single retires");
    struct dump a = dump_of(f->kv), b = dump_of(u[1][0].f.kv);
    CHECK(a.h == b.h && a.n == b.n, "the batch leaves what the single entries leave");
    SAME(f->kv, BATCH(&u[0][0]), EFS_ERR_NOT_FOUND, "batched TXN_RETIRE again");
    CHECK(efs_meta_pub_pinned(f->kv, f->ino, f->row.generation) != EFS_OK, "the third pin still stands");

    struct host_retire rest[2] = {{u[0][2].t, f->ish}, {u[0][0].t, f->ish}};
    host_txn_retire_many(&u[0][0].h, rest, 2);
    uint8_t good[4 + 2 * (2 + HOST_RETIRE_LEN) + 1] = {0};
    uint32_t n = sent_len;
    CHECK(n == sizeof(good) - 1, "an entry of two");
    memcpy(good, sent, n);
    sent[35 + 2] = EFS_MD_CMD_RESOLVE; /* the second command's tag */
    SAME(f->kv, BATCH(&u[0][0]), EFS_ERR_UNSUPPORTED, "a RESOLVE among retires");
    memcpy(sent, good, n);
    sent[1] = sent[6] = EFS_MD_CMD_RESOLVE;
    SAME(f->kv, BATCH(&u[0][0]), EFS_ERR_UNSUPPORTED, "a retire among RESOLVEs");
    memcpy(sent, good, n);
    sent[36] = HOST_RETIRE_LEN - 1;
    sent_len = n - 1;
    SAME(f->kv, BATCH(&u[0][0]), EFS_ERR_UNSUPPORTED, "a retire a byte short");
    memcpy(sent, good, n);
    sent[36] = HOST_RETIRE_LEN + 1;
    sent[n] = 0;
    sent_len = n + 1;
    SAME(f->kv, BATCH(&u[0][0]), EFS_ERR_UNSUPPORTED, "a retire a byte long");
    memcpy(sent, good, sent_len = n);
    SAME(f->kv, apply_txn_batch_cmd(&u[0][0].h, sent, n, sent_group ? 0 : 2), EFS_ERR_INVAL, "another group's shard");
    CHECK(BATCH(&u[0][0]) == EFS_OK, "the rest, one of them retired before");
    SAME(f->kv, BATCH(&u[0][0]), EFS_OK, "that batch again");
    CHECK(efs_meta_pub_pinned(f->kv, f->ino, f->row.generation) == EFS_OK, "no pin is left");
    CHECK(efs_meta_apply_check(f->kv) == EFS_OK, "check");
    efs_kv_mem_free(f->kv);
    efs_kv_mem_free(u[1][0].f.kv);
}

int main(void)
{
    test_delegation_batch_verdict();
    test_k204_retire_batch();
    test_k205_prepare_rule();
    test_k205_report_rule();
    test_k205_prepare_replay();
    test_k205_prepare_not_resent();
    test_k121_stamp_resend();
    test_k205_late_stage_then_shrink();
    test_k205_replay();
    int refused = test_k205_replay_refused();
    if (failures)
        return 1;
    printf("txn replay through apply (K205): second copies of DECIDE, RESOLVE, DROP, TXN_RETIRE and batched "
           "RESOLVE/DROP change nothing; a refused RESOLVE repeats its verdict %d; resendable PREPAREs: the rule, late "
           "copies after COMMIT and ABORT, the exact value that is not sent again; batched TXN_RETIRE (K204): as single "
           "entries, one refused with the rest applied, replay, mixed, short, long and foreign refused PASS\n", refused);
    return 0;
}
'''
handler = (root/'src/server/handler.c').read_text()
at = handler.index('case EFS_MSG_RAFT_MKFS: {')
case = handler[at:handler.index('case EFS_MSG_RAFT_STATUS:', at)]
receive = r'''
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include "efs/protocol.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
struct efs_conn {int closed;};
static unsigned submits, mkfs, sends, logs, asked;
#define efs_conn_peer_closed peer_closed
#define efs_conn_send_msg send_reply
static int efs_conn_peer_closed(const struct efs_conn *c) {asked++; return c->closed;}
static void server_raft_host_submit(const uint8_t *p, uint32_t n, struct efs_msg_raft_mkfs_reply *r)
{(void)p; (void)n; memset(r, 0, sizeof(*r)); submits++;}
static void server_raft_host_mkfs(struct efs_msg_raft_mkfs_reply *r) {memset(r, 0, sizeof(*r)); mkfs++;}
static int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *p, uint32_t n)
{(void)c; (void)p; (void)n; assert(t == EFS_MSG_RAFT_MKFS_REPLY); sends++; return 0;}
#define efs_telemetry_log(level, ...) (logs++)
''' + function('const uint8_t *server_raft_host_prepare_txid(') + r'''
static int dispatch(struct efs_conn *conn, const uint8_t *payload, uint32_t payload_len)
{
    int close_conn = 0;
    switch (EFS_MSG_RAFT_MKFS) {
    ''' + case + r'''
    default:
        break;
    }
    return close_conn;
}
int main(void)
{
    struct efs_conn conn = {.closed = 1};
    /* payload: group | forwarded bit, then the command */
    uint8_t plain[19] = {0x80, EFS_MD_CMD_PREPARE};
    uint8_t batch[32] = {0x82, EFS_MD_CMD_TXN_BATCH, EFS_MD_CMD_PREPARE, 0, 2, 0, 18, EFS_MD_CMD_PREPARE};
    uint8_t resolve[23] = {0x80, EFS_MD_CMD_RESOLVE};
    uint8_t resolves[32] = {0x80, EFS_MD_CMD_TXN_BATCH, EFS_MD_CMD_RESOLVE, 0, 2, 0, 22, EFS_MD_CMD_RESOLVE};

    /* a sender that closed: its PREPARE is not dispatched or answered, anything else still is */
    assert(dispatch(&conn, plain, sizeof(plain)) == 1 && !submits && !sends && logs == 1);
    assert(dispatch(&conn, batch, sizeof(batch)) == 1 && !submits && !sends && logs == 2);
    assert(!dispatch(&conn, resolve, sizeof(resolve)) && submits == 1 && sends == 1);
    assert(!dispatch(&conn, resolves, sizeof(resolves)) && submits == 2 && sends == 2);
    assert(!dispatch(&conn, plain, 0) && mkfs == 1 && sends == 3);
    /* a sender that waits; only a PREPARE pays for the look */
    conn.closed = 0;
    asked = 0;
    assert(!dispatch(&conn, plain, sizeof(plain)) && submits == 3 && sends == 4 && asked == 1);
    assert(!dispatch(&conn, batch, sizeof(batch)) && submits == 4 && sends == 5 && asked == 2);
    assert(!dispatch(&conn, resolve, sizeof(resolve)) && asked == 2 && logs == 2);
    puts("forwarded PREPARE at dispatch (K205): a closed sender is refused, plain and batched; others pass PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-txn-batch-apply-') as d:
    for name, text in (('t', code), ('replay', replay), ('receive', receive)):
        p = Path(d)/(name + '.c'); p.write_text(text)
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                       '-I' + str(root/'include'), '-I' + str(root/'tests'), str(p), libefs(),
                       '-pthread', '-lm', '-ldl', '-o', str(p.with_suffix(''))], check=True)
        subprocess.run([str(p.with_suffix(''))], check=True)
