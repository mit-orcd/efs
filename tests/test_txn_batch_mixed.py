#!/usr/bin/env python3
"""K128: a TXN_BATCH PREPARE entry with mixed kinds, as the batched utimens proposes it.

One entry per Raft group holds image 0 = the session row as a shared EFS_TXN_GUARD_VALUE and the other images
as EFS_TXN_EXCL_VALUE (the inode row and the lanes). The production apply_txn_batch_cmd / apply_txn_cmd,
sliced from src/server/raft_host.c, run over the real metadata library and an in-memory KV. Facts checked:
  1. all members apply, COMMIT: the guard stands on the session row (shared, fence refused), the other rows
     hold exclusive intents, COMMIT writes the new values and leaves no intent and no guard;
  2. one refused member (an image STALE after the capture) does NOT refuse the entry: the verdict is the first
     non-OK one, the other members' intents and the guard ARE written, and ABORT + RESOLVE removes all of them
     and changes no row;
  3. a refused guard (the session was fenced) leaves no guard record; the exclusive images still wrote
     intents, which ABORT + RESOLVE cleans;
  4. two sessions on one file: the loser gets BUSY, its guard is written anyway, its ABORT + RESOLVE removes
     it and leaves the winner's intents;
  5. two sessions that each win one group both abort (no winner), and nothing stays standing;
  6. a PREPARE entry that applies after its ABORT RESOLVE leaves the guard and intents until a recovery
     RESOLVE (efs_txn_scan_pending finds them).
Exit 1 when a check fails."""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
import csrc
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
#include "efs/session.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define APPLY_LOG(...) ((void)0)
#define HOST_RETIRE_LEN 29u
#define HOST_DECIDE_MAX (23u + 4u * EFS_TXN_MAX_PART)
struct efs_raft_host {struct efs_kv *kv;uint32_t full_shard;struct efs_txid full_txid;};
static void host_rec_mark(struct efs_raft_host *h,uint32_t shard){(void)h;(void)shard;}
static inline void host_rec_note(struct efs_raft_host *h,uint32_t shard){host_rec_mark(h,shard);}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr32be(uint8_t *p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
''' + function('static uint32_t pack_prep_raw(') + function('static uint32_t pack_decide(') \
    + function('static void pack_resolve(') + function('static int apply_txn_cmd(') \
    + function('static uint32_t txn_batch_shard(') + function('static int txn_batch_frame_check(') \
    + function('static int apply_txn_batch_cmd(') + r'''
static int failures;
#define CHECK(c,m) do{ int ok_=(c); printf("%s  %s\n",ok_?"ok  ":"FAIL",m); if(!ok_)failures++; }while(0)
struct batch {uint8_t cmd[16384];uint32_t len,n;};
static void batch_begin(struct batch *b,uint8_t sub){b->cmd[0]=EFS_MD_CMD_TXN_BATCH;b->cmd[1]=sub;b->len=4;b->n=0;}
static void batch_add(struct batch *b,const uint8_t *cmd,uint32_t len){
    b->cmd[b->len]=len>>8;b->cmd[b->len+1]=len;memcpy(b->cmd+b->len+2,cmd,len);b->len+=2+len;b->n++;
    b->cmd[2]=b->n>>8;b->cmd[3]=b->n;
}
#define SH 1u   /* shards 1,3,5: group 0; shard 2: group 2 */
static struct efs_txn_parts parts3(void){struct efs_txn_parts p;memset(&p,0,sizeof(p));p.n=4;p.shard[0]=1;p.shard[1]=2;p.shard[2]=3;p.shard[3]=5;return p;}
static uint32_t key_for(uint32_t shard,unsigned id,uint8_t key[EFS_KV_KEY_MAX]){
    uint32_t kl=0;assert(!efs_kv_key_lane(shard,4200+id,1,0,key,&kl));return kl;
}
static const uint32_t SHARD_OF[4]={1,3,5,2};   /* row ids 0..2 in group 0, id 3 in group 2 */
static uint32_t excl(uint8_t *cmd,const struct efs_txid *t,const struct efs_txn_parts *p,unsigned id,uint8_t expected,uint8_t value){
    uint8_t key[EFS_KV_KEY_MAX],pay[64];uint32_t pn,kl=key_for(SHARD_OF[id],id,key);
    assert(!efs_txn_encode_excl_value(pay,sizeof(pay),&pn,&expected,1,EFS_TXN_PUT,&value,1));
    return pack_prep_raw(cmd,EFS_TXN_EXCL_VALUE,t,p,key,kl,pay,pn);
}
static uint32_t guard(uint8_t *cmd,const struct efs_txid *t,const struct efs_txn_parts *p,const uint8_t *key,uint32_t kl,const uint8_t row[EFS_SESS_LOCAL_VAL]){
    uint8_t wire[4+EFS_SESS_LOCAL_VAL]={0,0,0,EFS_SESS_LOCAL_VAL};memcpy(wire+4,row,EFS_SESS_LOCAL_VAL);
    return pack_prep_raw(cmd,EFS_TXN_GUARD_VALUE,t,p,key,kl,wire,sizeof(wire));
}
struct world {struct efs_kv *kv;struct efs_raft_host h;uint8_t ua[16],ub[16],ka[EFS_KV_KEY_MAX],kb[EFS_KV_KEY_MAX],ra[EFS_SESS_LOCAL_VAL],rb[EFS_SESS_LOCAL_VAL];uint32_t kal,kbl;};
static void fresh(struct world *w){
    uint32_t n=EFS_SESS_LOCAL_VAL;memset(w,0,sizeof(*w));w->kv=efs_kv_mem_create();assert(w->kv);w->h.kv=w->kv;
    w->ua[0]=42;w->ub[0]=43;
    assert(!efs_session_create(w->kv,w->ua,1)&&!efs_session_register(w->kv,w->ua,1,SH)&&!efs_session_establish(w->kv,SH,w->ua,1));
    assert(!efs_session_create(w->kv,w->ub,1)&&!efs_session_register(w->kv,w->ub,1,SH)&&!efs_session_establish(w->kv,SH,w->ub,1));
    assert(!efs_kv_key_sess_local(SH,w->ua,w->ka,&w->kal)&&!efs_kv_get(w->kv,w->ka,w->kal,w->ra,&n)&&n==EFS_SESS_LOCAL_VAL);n=EFS_SESS_LOCAL_VAL;
    assert(!efs_kv_key_sess_local(SH,w->ub,w->kb,&w->kbl)&&!efs_kv_get(w->kv,w->kb,w->kbl,w->rb,&n)&&n==EFS_SESS_LOCAL_VAL);
    for(unsigned id=0;id<4;id++){uint8_t key[EFS_KV_KEY_MAX],v=7;uint32_t kl=key_for(SHARD_OF[id],id,key);assert(!efs_kv_put(w->kv,key,kl,&v,1));}
}
static int intent(struct world *w,unsigned id){uint8_t key[EFS_KV_KEY_MAX];uint32_t kl=key_for(SHARD_OF[id],id,key);return efs_txn_key_exclusive(w->kv,key,kl)==EFS_ERR_BUSY;}
static int value(struct world *w,unsigned id){uint8_t key[EFS_KV_KEY_MAX],v[8];uint32_t vl=8,kl=key_for(SHARD_OF[id],id,key);assert(!efs_kv_get(w->kv,key,kl,v,&vl)&&vl==1);return v[0];}
/* The utimens batch of group 0: [guard(session), excl id0 (the "inode row"), excl id1, excl id2]; group 2: [excl id3] alone. */
static int g0(struct world *w,const struct efs_txid *t,const uint8_t *sk,uint32_t skl,const uint8_t *row,uint8_t exp1){
    struct efs_txn_parts p=parts3();struct batch b;uint8_t cmd[EFS_TXN_PREPARE_MAX];uint32_t len;
    batch_begin(&b,EFS_MD_CMD_PREPARE);
    len=guard(cmd,t,&p,sk,skl,row);batch_add(&b,cmd,len);
    len=excl(cmd,t,&p,0,7,11);batch_add(&b,cmd,len);
    len=excl(cmd,t,&p,1,exp1,12);batch_add(&b,cmd,len);
    len=excl(cmd,t,&p,2,7,13);batch_add(&b,cmd,len);
    return apply_txn_batch_cmd(&w->h,b.cmd,b.len,0);
}
static int g2(struct world *w,const struct efs_txid *t){
    struct efs_txn_parts p=parts3();uint8_t cmd[EFS_TXN_PREPARE_MAX];uint32_t len=excl(cmd,t,&p,3,7,14);
    return apply_txn_cmd(&w->h,cmd,len);   /* a lone command is proposed unbatched */
}
static int finish(struct world *w,const struct efs_txid *t,int d){
    struct efs_txn_parts p=parts3();uint8_t cmd[HOST_DECIDE_MAX];struct batch b;
    uint32_t len=pack_decide(cmd,t,efs_txn_coordinator(t,&p),d,&p);
    int rc=apply_txn_cmd(&w->h,cmd,len);if(rc!=EFS_OK)return rc;
    batch_begin(&b,EFS_MD_CMD_RESOLVE);
    for(unsigned i=0;i<p.n;i++)if(efs_raft_shard_group(p.shard[i])==0){pack_resolve(cmd,t,p.shard[i],d);batch_add(&b,cmd,22);}
    rc=apply_txn_batch_cmd(&w->h,b.cmd,b.len,0);if(rc!=EFS_OK)return rc;
    pack_resolve(cmd,t,2,d);return apply_txn_cmd(&w->h,cmd,22);
}
int main(void){
    struct world w;struct efs_txid t1={{1}},t2={{2}};uint8_t now[EFS_SESS_LOCAL_VAL];uint32_t n;int rc;
    puts("# 1 mixed batch, all members apply, COMMIT");
    fresh(&w);
    CHECK(g0(&w,&t1,w.ka,w.kal,w.ra,7)==EFS_OK && g2(&w,&t1)==EFS_OK,"guard + 3 exclusive images in one entry: verdict OK");
    CHECK(efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_ERR_BUSY,"guard record stands on the session row");
    CHECK(efs_txn_key_exclusive(w.kv,w.ka,w.kal)==EFS_OK,"no EXCLUSIVE intent on the session row (shared)");
    CHECK(intent(&w,0)&&intent(&w,1)&&intent(&w,2)&&intent(&w,3),"exclusive intents on the 4 other rows");
    CHECK(efs_session_fence_local(w.kv,SH,w.ua,2)==EFS_ERR_BUSY,"fence of the session: BUSY while the batch's guard stands");
    CHECK(finish(&w,&t1,EFS_TXN_COMMIT)==EFS_OK,"DECIDE COMMIT + RESOLVE (batched)");
    n=8;CHECK(value(&w,0)==11&&value(&w,1)==12&&value(&w,2)==13&&value(&w,3)==14,"all 4 rows hold the new values");
    n=EFS_SESS_LOCAL_VAL;CHECK(!efs_kv_get(w.kv,w.ka,w.kal,now,&n)&&n==EFS_SESS_LOCAL_VAL&&!memcmp(now,w.ra,EFS_SESS_LOCAL_VAL)&&efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_OK,"session row bytes unchanged, guard record gone");
    CHECK(!intent(&w,0)&&!intent(&w,1)&&!intent(&w,2)&&!intent(&w,3),"no intent left");
    efs_kv_mem_free(w.kv);

    puts("# 2 image k of n STALE (row 1 moved after the capture)");
    fresh(&w);{uint8_t key[EFS_KV_KEY_MAX],v=8;uint32_t kl=key_for(3,1,key);assert(!efs_kv_put(w.kv,key,kl,&v,1));}
    rc=g0(&w,&t1,w.ka,w.kal,w.ra,7);
    CHECK(rc==EFS_ERR_STALE,"entry verdict is STALE (first non-OK member)");
    CHECK(!intent(&w,1),"the STALE member wrote nothing");
    printf("note  after the refused entry: guard stands=%d intent row0=%d row2=%d (1 = the OTHER members of the entry DID apply)\n",
           efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_ERR_BUSY,intent(&w,0),intent(&w,2));
    CHECK(efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_ERR_BUSY&&intent(&w,0)&&intent(&w,2),"one refusal does NOT refuse the entry: the other members' intents and the guard are written");
    CHECK(finish(&w,&t1,EFS_TXN_ABORT)==EFS_OK,"DECIDE ABORT + RESOLVE");
    CHECK(!intent(&w,0)&&!intent(&w,1)&&!intent(&w,2)&&efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_OK,"ABORT+RESOLVE removes every intent and the guard");
    CHECK(value(&w,0)==7&&value(&w,1)==8&&value(&w,2)==7&&value(&w,3)==7,"no row changed");
    efs_kv_mem_free(w.kv);

    puts("# 3 guard image refused (session fenced after the capture)");
    fresh(&w);
    CHECK(efs_session_fence_local(w.kv,SH,w.ua,2)==EFS_OK,"fence lands first");
    rc=g0(&w,&t1,w.ka,w.kal,w.ra,7);
    CHECK(rc==EFS_ERR_STALE,"entry verdict STALE from the guard member");
    CHECK(efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_OK,"refused guard left no record");
    printf("note  a fenced session's utimens still wrote exclusive intents: row0=%d row1=%d row2=%d\n",intent(&w,0),intent(&w,1),intent(&w,2));
    CHECK(finish(&w,&t1,EFS_TXN_ABORT)==EFS_OK&&!intent(&w,0)&&!intent(&w,1)&&!intent(&w,2),"ABORT+RESOLVE cleans them");
    CHECK(value(&w,0)==7&&value(&w,1)==7&&value(&w,2)==7,"no row changed by the fenced session");
    efs_kv_mem_free(w.kv);

    puts("# 4 two sessions, one file, same order in both groups");
    fresh(&w);
    CHECK(g0(&w,&t1,w.ka,w.kal,w.ra,7)==EFS_OK&&g2(&w,&t1)==EFS_OK,"T1 (session A) prepared");
    rc=g0(&w,&t2,w.kb,w.kbl,w.rb,7);
    CHECK(rc==EFS_ERR_BUSY,"T2 (session B) entry verdict BUSY");
    CHECK(efs_txn_key_guarded(w.kv,w.kb,w.kbl)==EFS_ERR_BUSY,"T2's guard on its own session row was written although T2 lost");
    CHECK(g2(&w,&t2)==EFS_ERR_BUSY,"T2 group 2: BUSY");
    CHECK(finish(&w,&t2,EFS_TXN_ABORT)==EFS_OK&&efs_txn_key_guarded(w.kv,w.kb,w.kbl)==EFS_OK,"T2 ABORT+RESOLVE removes its guard");
    CHECK(intent(&w,0)&&intent(&w,1)&&intent(&w,2)&&intent(&w,3),"T1's intents untouched by T2's RESOLVE");
    CHECK(finish(&w,&t1,EFS_TXN_COMMIT)==EFS_OK&&value(&w,0)==11&&value(&w,3)==14,"T1 commits");
    efs_kv_mem_free(w.kv);

    puts("# 5 two sessions, opposite arrival order in the two groups");
    fresh(&w);
    {int a0=g0(&w,&t1,w.ka,w.kal,w.ra,7),b0=g0(&w,&t2,w.kb,w.kbl,w.rb,7),b2=g2(&w,&t2),a2=g2(&w,&t1);
     printf("note  T1 group0=%d group2=%d ; T2 group0=%d group2=%d (0 OK, %d BUSY)\n",a0,a2,b0,b2,EFS_ERR_BUSY);
     CHECK(a0==EFS_OK&&a2==EFS_ERR_BUSY&&b0==EFS_ERR_BUSY&&b2==EFS_OK,"each wins one group: BOTH transactions must abort (mutual abort, no winner)");}
    CHECK(finish(&w,&t1,EFS_TXN_ABORT)==EFS_OK&&finish(&w,&t2,EFS_TXN_ABORT)==EFS_OK,"both ABORT+RESOLVE");
    CHECK(!intent(&w,0)&&!intent(&w,1)&&!intent(&w,2)&&!intent(&w,3)&&efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_OK&&efs_txn_key_guarded(w.kv,w.kb,w.kbl)==EFS_OK,"nothing left standing");
    CHECK(value(&w,0)==7&&value(&w,3)==7,"no row changed");
    efs_kv_mem_free(w.kv);

    puts("# 6 a PREPARE entry that applies AFTER its ABORT RESOLVE (straggler)");
    fresh(&w);
    CHECK(finish(&w,&t1,EFS_TXN_ABORT)==EFS_OK,"ABORT decided and resolved, nothing prepared yet");
    rc=g0(&w,&t1,w.ka,w.kal,w.ra,7);
    printf("note  straggler entry verdict=%d; guard stands=%d intents row0=%d row1=%d row2=%d (1 = stands until the recovery scan)\n",
           rc,efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_ERR_BUSY,intent(&w,0),intent(&w,1),intent(&w,2));
    CHECK(efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_ERR_BUSY&&intent(&w,0),"the straggler left the guard and an intent standing");
    {struct efs_txn_pending_rec recs[8];uint32_t cnt=0;
     CHECK(efs_txn_scan_pending(w.kv,SH,recs,8,&cnt)==EFS_OK&&cnt==1,"efs_txn_scan_pending on the session/inode shard finds the transaction (guard and intent)");
     struct efs_txn_parts p=parts3();uint8_t cmd[32];pack_resolve(cmd,&t1,SH,EFS_TXN_ABORT);
     CHECK(apply_txn_cmd(&w.h,cmd,22)==EFS_OK&&efs_txn_key_guarded(w.kv,w.ka,w.kal)==EFS_OK&&!intent(&w,0),"a recovery RESOLVE(ABORT) of that shard removes the guard and the intent");(void)p;}
    efs_kv_mem_free(w.kv);
    printf("%s (%d failed checks)\n",failures?"txn batch mixed kinds FAIL":"txn batch mixed kinds: guard + exclusive members in one entry, one refusal does not refuse the entry, ABORT + RESOLVE cleans it, two sessions abort PASS",failures);
    return failures?1:0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-txn-batch-mixed-') as d:
    p = Path(d)/'t.c'; p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-Wall', '-Wextra',
                   '-Wno-unused-function', '-I' + str(root/'include'), str(p), libefs(), '-pthread', '-lm', '-ldl',
                   '-o', str(p.with_suffix(''))], check=True)
    sys.exit(subprocess.run([str(p.with_suffix(''))]).returncode)
