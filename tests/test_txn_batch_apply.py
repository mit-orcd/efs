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
both with nothing applied. Not covered here: the apply scope and the Raft
core (test_apply_unsupported.py, test_txn_apply_retry.py).

K205, a second program on tests/test_pub_stage.c's fixtures: the commands a forwarder may send twice
(DECIDE, RESOLVE, DROP, TXN_RETIRE, batched RESOLVE and DROP) go through the same two apply functions
as encoded commands. A second copy, also after the transaction's later commands, leaves the key space as
it was and answers what the sender takes as done; a batched RESOLVE whose first copy is refused answers
the same again and changes nothing more.
"""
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
#include "efs/raft.h"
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
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr32be(uint8_t *p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
''' + function('static uint32_t pack_prep_raw(') + function('static uint32_t pack_decide(') \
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
    /* A command for another group's shard: refused, nothing applied. */
    struct efs_txn_parts mixed={0};mixed.n=2;mixed.shard[0]=1;mixed.shard[1]=2;
    batch_begin(&b,EFS_MD_CMD_PREPARE);
    for(unsigned i=0;i<2;i++){len=prepare(cmd,&w,&mixed,mixed.shard[i],50+i,NULL,EFS_TXN_ABSENT,9);batch_add(&b,cmd,len);}
    assert(efs_raft_shard_group(2)!=0);
    assert(apply_txn_batch_cmd(&hb,b.cmd,b.len,0)==EFS_ERR_INVAL && snapshot(many)==before);
    efs_kv_mem_free(one);efs_kv_mem_free(many);
    puts("txn batch apply: same KV as single entries for PREPARE, conflicting PREPARE (first verdict, rest applied) and RESOLVE; IO stops at the failing command; malformed frames UNSUPPORTED; foreign shard refused PASS");
    return 0;
}
'''
replay = r'''
#define main pub_stage_suite_main /* its fixtures only */
#include "test_pub_stage.c"
#undef main
#include "efs/meta_cmd.h"
#define APPLY_LOG(...) ((void)0)
#define HOST_RETIRE_LEN 29u
struct efs_raft_host {struct efs_kv *kv;uint32_t full_shard;struct efs_txid full_txid;};
static void host_rec_mark(struct efs_raft_host *h,uint32_t shard){(void)h;(void)shard;}
static uint64_t now_ns(void){return T0+1000;}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr32be(uint8_t *p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
static void wr64be(uint8_t *p,uint64_t v){wr32be(p,(uint32_t)(v>>32));wr32be(p+4,(uint32_t)v);}
''' + function('static uint32_t pack_decide(') + function('static void pack_retire(') \
    + function('static void pack_resolve(') + function('static void pack_drop(') \
    + function('static int apply_txn_cmd(') + function('static uint32_t txn_batch_shard(') \
    + function('static int txn_batch_frame_check(') + function('static int apply_txn_batch_cmd(') + r'''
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

int main(void)
{
    test_k205_replay();
    int refused = test_k205_replay_refused();
    if (failures)
        return 1;
    printf("txn replay through apply (K205): second copies of DECIDE, RESOLVE, DROP, TXN_RETIRE and batched "
           "RESOLVE/DROP change nothing; a refused RESOLVE repeats its verdict %d PASS\n", refused);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-txn-batch-apply-') as d:
    for name, text in (('t', code), ('replay', replay)):
        p = Path(d)/(name + '.c'); p.write_text(text)
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                       '-I' + str(root/'include'), '-I' + str(root/'tests'), str(p), str(root/'libefs.a'),
                       '-pthread', '-lm', '-ldl', '-o', str(p.with_suffix(''))], check=True)
        subprocess.run([str(p.with_suffix(''))], check=True)
