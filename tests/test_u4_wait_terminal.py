#!/usr/bin/env python3
"""WAIT terminal state-machine and actual client admission; no wire/live claim."""
from pathlib import Path
import os,tempfile,json,hashlib
import test_u4_flock_receipt as fixture
root=Path(__file__).resolve().parents[1]
source=Path(os.environ.get('EFS_U4_CLIENT_SOURCE',root/'src/client/inode_rpc.c')).read_text()
prefix=fixture.code[:fixture.code.index('int main(void)')]
# The shared fixture adapts missing baseline APIs to original bodies only.
prefix+=r'''
#define EFS_OPID_INFLIGHT EFS_OPID_REPLY_CACHE
static struct efs_lock_req wrequest(uint64_t seq,uint64_t ack,uint64_t owner){return request(seq,ack,owner);}
static struct {uint64_t opid_inflight[EFS_OPID_INFLIGHT],opid_next;uint8_t opid_uuid[16];uint32_t opid_epoch;} g_client;
static void opid_seed_locked(void){if(!g_client.opid_next){g_client.opid_next=1;g_client.opid_uuid[0]=1;g_client.opid_epoch=1;}}
'''+fixture.fn(source,'static int opid_take_locked(')
fixture.code=prefix+r'''
static void admission_capacity(void){
 enum { slots=EFS_OPID_REPLY_CACHE };
 struct efs_opid_req q[slots+1];int low=opid_take_locked(&q[0],NULL);assert(low>=0&&q[0].id.seq==1);
 struct efs_kv*kv=efs_kv_mem_create();assert(kv);seed(kv,42);
 /* Retire known higher replies locally while retaining the low WAIT slot.
  * They remain cached remotely because contiguous ACK cannot pass WAIT. */
 for(int i=1;i<slots;i++){int slot=opid_take_locked(&q[i],NULL);assert(slot>=0&&q[i].id.seq==(uint64_t)i+1&&q[i].ack==0);struct efs_lock_req r=request(q[i].id.seq,q[i].ack,700);assert(efs_lock_wait_cancel(kv,&r)==EFS_ERR_AGAIN);g_client.opid_inflight[slot]=0;}
 uint64_t next=g_client.opid_next;assert(opid_take_locked(&q[slots],NULL)<0&&g_client.opid_next==next);
 struct efs_lock_req r=request(1,0,500);assert(efs_lock_wait_cancel(kv,&r)==EFS_ERR_AGAIN);
 /* a WAIT receipt leaves the ordinary window of the same session untouched */
 struct efs_opid_reply reply;assert(efs_meta_apply_opid_probe_wait(kv,efs_kv_inode_shard(42),&q[0].id,&reply)==1&&reply.rc==EFS_ERR_AGAIN);
 {struct efs_lock_req w1=wrequest(slots+8,slots,500);struct efs_opid_reply rp;assert(!efs_meta_apply_opid_probe_wait(kv,efs_kv_inode_shard(42),&w1.request.id,&rp));assert(efs_lock_wait_cancel(kv,&w1)==EFS_ERR_AGAIN);assert(!efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(42),&w1.request.id,&rp));assert(efs_meta_apply_opid_probe_wait(kv,efs_kv_inode_shard(42),&w1.request.id,&rp)==1);}
 /* Only a proved terminal result permits release and advancing ACK. */
 g_client.opid_inflight[low]=0;int slot=opid_take_locked(&q[slots],NULL);assert(slot>=0&&q[slots].id.seq==slots+1&&q[slots].ack==slots);
 efs_kv_mem_free(kv);
}

static void wait_log_commands(void){
 struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1,.wait_mu=PTHREAD_MUTEX_INITIALIZER};seed(h.kv,42);
 struct efs_lock_req holder=request(0,0,600),wait=wrequest(1,0,500);memset(&holder.request,0,sizeof(holder.request));assert(!efs_lock_grant(h.kv,&holder));
 uint8_t cmd[HOST_LOCK_IDENT_LEN];uint32_t n=0;int hint=-1;
 assert(!pack_lock_cmd(cmd,&n,EFS_MD_LOCK_WAIT_GRANT,&wait)&&n==HOST_LOCK_IDENT_LEN);
 assert(host_propose_wait(&h,efs_raft_shard_group(efs_kv_inode_shard(42)),cmd,n,&hint)==EFS_ERR_AGAIN);
 struct efs_opid_reply reply;assert(!efs_meta_apply_opid_probe_wait(h.kv,efs_kv_inode_shard(42),&wait.request.id,&reply));
 assert(!pack_lock_cmd(cmd,&n,EFS_MD_LOCK_WAIT_CANCEL,&wait));
 assert(host_propose_wait(&h,(uint8_t)(efs_raft_shard_group(efs_kv_inode_shard(42))+1),cmd,n,&hint)==EFS_ERR_INVAL);
 assert(host_propose_wait(&h,efs_raft_shard_group(efs_kv_inode_shard(42)),cmd,n,&hint)==EFS_ERR_AGAIN);
 assert(!efs_lock_release(h.kv,&holder));h.kv=restart(h.kv);
 assert(!pack_lock_cmd(cmd,&n,EFS_MD_LOCK_WAIT_GRANT,&wait));assert(apply_lock_cmd(&h,cmd,n,1)==EFS_ERR_AGAIN);assert(!efs_lock_count(h.kv,42,1));
 assert(apply_lock_cmd(&h,cmd,HOST_LOCK_LEN,1)==EFS_ERR_UNSUPPORTED);
 memset(&wait.request,0,sizeof(wait.request));assert(pack_lock_cmd(cmd,&n,EFS_MD_LOCK_WAIT_GRANT,&wait)==EFS_ERR_INVAL);
 wait=wrequest(2,0,500);assert(!pack_lock_cmd(cmd,&n,EFS_MD_LOCK_WAIT_GRANT,&wait));assert(!apply_lock_cmd(&h,cmd,n,1));
 assert(!pack_lock_cmd(cmd,&n,EFS_MD_LOCK_WAIT_CANCEL,&wait));assert(!apply_lock_cmd(&h,cmd,n,1));assert(efs_lock_count(h.kv,42,1)==1);
 efs_kv_mem_free(h.kv);pthread_mutex_destroy(&h.wait_mu);
}
int main(void){
 struct efs_kv*kv=efs_kv_mem_create();assert(kv);seed(kv,42);
 struct efs_lock_req holder=request(0,0,600),wait=wrequest(1,0,500);memset(&holder.request,0,sizeof(holder.request));
 assert(!efs_lock_grant(kv,&holder));
 assert(efs_lock_wait_grant(kv,&wait)==EFS_ERR_AGAIN);
 struct efs_opid_reply reply;assert(!efs_meta_apply_opid_probe_wait(kv,efs_kv_inode_shard(42),&wait.request.id,&reply));
 assert(!efs_lock_release(kv,&holder));assert(!efs_lock_wait_grant(kv,&wait));
 /* GRANT wins: delayed CANCEL and duplicate GRANT return the same OK. */
 kv=restart(kv);assert(!efs_lock_wait_cancel(kv,&wait));assert(efs_lock_count(kv,42,1)==1);
 struct efs_lock_req un=request(2,0,500);assert(!efs_lock_release(kv,&un));assert(!efs_lock_wait_grant(kv,&wait));assert(!efs_lock_count(kv,42,1));
 /* CANCEL wins before or after a conflicting attempt: no later grant. */
 wait=wrequest(3,0,500);assert(!efs_lock_grant(kv,&holder));assert(efs_lock_wait_grant(kv,&wait)==EFS_ERR_AGAIN);assert(efs_lock_wait_cancel(kv,&wait)==EFS_ERR_AGAIN);
 assert(!efs_lock_release(kv,&holder));kv=restart(kv);assert(efs_lock_wait_grant(kv,&wait)==EFS_ERR_AGAIN);assert(!efs_lock_count(kv,42,1));
 wait=wrequest(4,0,500);assert(!efs_kv_mem_fail_next_batch(kv));assert(efs_lock_wait_cancel(kv,&wait)==EFS_ERR_IO);assert(!efs_meta_apply_opid_probe_wait(kv,efs_kv_inode_shard(42),&wait.request.id,&reply));assert(!efs_lock_wait_grant(kv,&wait));
 struct efs_lock_req invalid=wait;memset(&invalid.request,0,sizeof(invalid.request));assert(efs_lock_wait_grant(kv,&invalid)==EFS_ERR_INVAL);
 efs_kv_mem_free(kv);admission_capacity();wait_log_commands();puts("WAIT SM: pending conflict, GRANT/CANCEL ordering, duplicates after unlock/restart, failed batch, actual bounded client admission PASS");
}
'''
def run(d):
 fixture.run(d)
 p=d/'record.json';record=json.loads(p.read_text())
 record['client_source_sha256']=hashlib.sha256(source.encode()).hexdigest()
 record['test_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
 p.write_text(json.dumps(record,indent=2)+'\n')
if __name__=='__main__':
 if os.environ.get('EFS_U4_RAW_DIR'):
  d=Path(os.environ['EFS_U4_RAW_DIR']);d.mkdir(parents=True,exist_ok=False);run(d)
 else:
  with tempfile.TemporaryDirectory(prefix='efs-u4-wait-') as d:run(Path(d))
