#!/usr/bin/env python3
"""Actual legacy CLOSE case queues own-group debt; no apply-time lane drain.
Controlled lease/txn/reclaim collaborators; real memory KV/key routing.
Optional EFS_CLOSE_ARTIFACT_DIR retains C, binary, commands, exits and hashes.
"""
from pathlib import Path
import contextlib, hashlib, json, os, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
source=csrc.module('raft_host')
def function(head):
    a=source.index(head);return source[a:source.index('\n}',a)+2]
new='static int host_lease_close_guard(' in source
fixture=r'''
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "efs/raft.h"
#include "efs/lock.h"
#include "efs/txn.h"
#include "efs/meta_cmd.h"
#include "efs/delegation.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
struct efs_raft_host {struct efs_kv *kv;pthread_mutex_t wait_mu;};
int efs_delegation_mirror_valid(uint8_t group,const uint8_t *cmd,uint32_t len)
{(void)group;(void)cmd;(void)len;assert(0 && "CLOSE entered mirror validation");return EFS_ERR_INVAL;}
static int guard_rc, writes, signaled, close_rc, reclaim_rc=EFS_ERR_BUSY;
static int step_rc,step_calls;
static uint64_t rd64be(const uint8_t *p){uint64_t n=0;for(unsigned i=0;i<8;i++)n=n<<8|p[i];return n;}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static void wr64be(uint8_t *p,uint64_t n){for(unsigned i=0;i<8;i++)p[i]=n>>(56-8*i);}
static void own(const uint8_t *k,uint32_t n){assert(n>=3 && efs_raft_shard_group((uint32_t)k[0]<<8|k[1])==efs_raft_shard_group(123));}
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *row)
{(void)kv;assert(ino==123);memset(row,0,sizeof(*row));row->ino=ino;row->generation=7;row->nlink=1;return EFS_OK;}
int efs_lease_any(struct efs_kv *kv,efs_ino_t ino,uint64_t gen)
{(void)kv;(void)ino;(void)gen;return 0;}
int efs_lock_drop_file(struct efs_kv *kv,efs_ino_t ino,uint64_t gen)
{(void)kv;(void)ino;(void)gen;return EFS_OK;}
int efs_txn_key_exclusive(struct efs_kv *kv,const uint8_t *key,uint32_t len)
{(void)kv;own(key,len);return guard_rc;}
int efs_meta_apply_append_drain_file(struct efs_kv *kv,efs_ino_t ino)
{(void)kv;(void)ino;assert(0 && "direct foreign lane drain");return EFS_ERR_IO;}
int efs_meta_apply_reclaim(struct efs_kv *kv,efs_ino_t ino)
{(void)kv;assert(ino==123);return reclaim_rc;}
int efs_lease_close(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch)
{(void)kv;(void)uuid;assert(ino==123 && gen==7 && epoch==1);writes++;return close_rc;}
static void lock_wait_signal_locked(struct efs_raft_host *h,efs_ino_t ino)
{(void)h;assert(ino==123);signaled++;}
static int checked_put(void *ctx,const uint8_t *key,uint32_t n,const uint8_t *v,uint32_t vn)
{own(key,n);return efs_kv_put(ctx,key,n,v,vn);}
static int checked_get(void *ctx,const uint8_t *key,uint32_t n,uint8_t *v,uint32_t *vn)
{own(key,n);return efs_kv_get(ctx,key,n,v,vn);}
static int checked_del(void *ctx,const uint8_t *key,uint32_t n)
{own(key,n);return efs_kv_del(ctx,key,n);}
'''
if not new:
    fixture+='#define EFS_MD_CMD_CLOSE_CLEANUP 32\n'  # baseline source's retired symbolic constant
if new:
    fixture+=function('static int host_lease_close_guard(')
fixture+=function('static int host_lease_close_effects(')
if 'static int apply_close_step_cmd(' in source:
    fixture+='\nint efs_close_step_apply(struct efs_kv *kv,efs_ino_t ino,const uint8_t identity[EFS_CLOSE_STEP_VALUE],unsigned phase) {(void)kv;(void)identity;(void)phase;assert(ino==123);step_calls++;return step_rc;}\n'
    fixture+=function('static int apply_close_step_cmd(')
fixture+='\nstatic int txn_batch_frame_check(const uint8_t *cmd,uint32_t n,uint8_t group,int *foreign) {(void)cmd;(void)n;(void)group;*foreign=0;return 0;}\n'
fixture+=function('static int host_tag_bad(')
if 'static int apply_close_step_cmd(' not in source:
    fixture+='\nstatic int apply_close_step_cmd(struct efs_raft_host *h,const uint8_t *cmd,uint32_t n,uint8_t group) {(void)h;(void)cmd;(void)n;(void)group;return EFS_ERR_UNSUPPORTED;}\n'
a=source.index('    case EFS_MD_SESS_LEASE_CLOSE:',source.index('static int apply_session_cmd('))
b=source.index('    case EFS_MD_SESS_LEASE_EDGE_DEFERRED:',a)
fixture+='''
#define HOST_SESS_LEASE_LEN 38
static int apply_close(struct efs_raft_host *h,const uint8_t *cmd,uint32_t clen,uint64_t index) {
 uint32_t epoch=0;efs_ino_t ino=0;uint64_t gen=0;uint8_t uuid[16]={0};
 int rc=EFS_ERR_UNSUPPORTED,required_failure=0; (void)index;
 switch(cmd[1]) {
'''+source[a:b]+'''
 default:return EFS_ERR_UNSUPPORTED;
 }
 (void)required_failure;return rc;
}
int main(void) {
 struct efs_kv *base=efs_kv_mem_create();assert(base);
 const struct efs_kv_ops ops={.get=checked_get,.put=checked_put,.del=checked_del};
 struct efs_kv kv={.ops=&ops,.ctx=base};struct efs_raft_host h={.kv=&kv};
 assert(!pthread_mutex_init(&h.wait_mu,NULL));
 uint8_t cmd[38]={EFS_MD_CMD_SESSION,EFS_MD_SESS_LEASE_CLOSE};cmd[21]=1;
 wr64be(cmd+22,123);wr64be(cmd+30,7);
 /* Baseline reaches the direct drain and aborts before this can pass. */
 assert(!apply_close(&h,cmd,sizeof(cmd),41));
 uint8_t key[EFS_KV_KEY_MAX],value[EFS_CLOSE_STEP_VALUE],old[EFS_CLOSE_STEP_VALUE];uint32_t kn=0,vn=sizeof(value);
 assert(!efs_kv_key_reap(efs_kv_anchor_shard(123),123,key,&kn));key[2]=EFS_KV_KIND_CLOSE_STEP;
 assert(!efs_kv_get(base,key,kn,value,&vn) && vn==sizeof(value));
 assert(rd64be(value)==7 && rd64be(value+28)==41 && !rd32be(value+24));
 assert(efs_close_step_identity_valid(value));
 for(unsigned i=8;i<28;i++)assert(value[i]==0);
 memcpy(old,value,sizeof(old));
 assert(!apply_close(&h,cmd,sizeof(cmd),42));vn=sizeof(value);
 assert(!efs_kv_get(base,key,kn,value,&vn) && memcmp(old,value,sizeof(old)) && rd64be(value+28)==42);
 int before=writes;guard_rc=EFS_ERR_BUSY;
 assert(apply_close(&h,cmd,sizeof(cmd),43)==EFS_ERR_BUSY && writes==before);
 vn=sizeof(value);assert(!efs_kv_get(base,key,kn,value,&vn) && rd64be(value+28)==42);
 guard_rc=0;close_rc=EFS_ERR_IO;
 assert(apply_close(&h,cmd,sizeof(cmd),44)==EFS_ERR_IO);vn=sizeof(value);
 assert(!efs_kv_get(base,key,kn,value,&vn) && rd64be(value+28)==42);
 /* Epoch-zero is an internal domain, not an invalid client identity alias. */
 value[8]=1;assert(!efs_close_step_identity_valid(value));value[8]=0;
 memset(value+28,0,8);assert(!efs_close_step_identity_valid(value));
 uint8_t retired[2]={EFS_MD_CMD_SESSION,0};
 const uint8_t gone[]={EFS_MD_SESS_LEASE_DROP,EFS_MD_SESS_LEASE_EDGE,EFS_MD_SESS_LEASE_PROBE};
 for(unsigned i=0;i<sizeof gone;i++){retired[1]=gone[i];assert(host_tag_bad(0,retired,2));}
 retired[1]=EFS_MD_SESS_LEASE_EDGE_DEFERRED;assert(!host_tag_bad(0,retired,2));
 retired[1]=EFS_MD_SESS_LEASE_PROBE_DEFERRED;assert(!host_tag_bad(0,retired,2));retired[0]=32;
 assert(host_tag_bad(0,retired,1));
 uint8_t step[46]={EFS_MD_CMD_CLOSE_STEP};wr64be(step+1,123);memcpy(step+9,old,sizeof(old));step[45]=EFS_CLOSE_STEP_LOCKS;
 int signals=signaled;step_rc=EFS_ERR_BUSY;
 assert(apply_close_step_cmd(&h,step,sizeof(step),efs_raft_shard_group(123))==EFS_ERR_BUSY && signaled==signals);
 step_rc=EFS_OK;
 assert(!apply_close_step_cmd(&h,step,sizeof(step),efs_raft_shard_group(123)) && signaled==signals+1 && "applied lock phase wakes waiters");
 step[45]=EFS_CLOSE_STEP_RETIRE;
 assert(!apply_close_step_cmd(&h,step,sizeof(step),efs_raft_shard_group(123)) && signaled==signals+1);
 int calls=step_calls;assert(apply_close_step_cmd(&h,step,sizeof(step),efs_raft_shard_group(123)^2)==EFS_ERR_INVAL && step_calls==calls);
 assert(!pthread_mutex_destroy(&h.wait_mu));efs_kv_mem_free(base);
 puts("close apply: own-group debt, unique log-index identity, owner before lease effect; retired unsafe tags PASS");
}
'''
artifact=os.environ.get('EFS_CLOSE_ARTIFACT_DIR')
if artifact:Path(artifact).mkdir(parents=True,exist_ok=False)
with (contextlib.nullcontext(artifact) if artifact else tempfile.TemporaryDirectory(prefix='efs-close-effects-')) as d:
    p=Path(d)/'test.c';p.write_text(fixture);binary=p.with_suffix('')
    command=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function',
        '-I'+str(root/'include'),str(p),str(root/'src/kv/kv_mem.c'),str(root/'src/kv/kv_key.c'),'-pthread','-o',str(binary)]
    def run(command,label):
        result=subprocess.run(command,text=True,capture_output=True)
        print(result.stdout,end='');print(result.stderr,end='',file=__import__('sys').stderr)
        if artifact:(Path(d)/(label+'.json')).write_text(json.dumps({'command':command,'exit':result.returncode,
            'stdout':result.stdout,'stderr':result.stderr},indent=2))
        return result.returncode
    if run(command,'compile'):raise SystemExit(2)
    if artifact:(Path(d)/'SHA256SUMS').write_text(''.join(hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.name+'\n' for f in (p,binary)))
    raise SystemExit(1 if run([str(binary)],'run') else 0)
