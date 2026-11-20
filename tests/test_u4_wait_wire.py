#!/usr/bin/env python3
"""Retained owner -> actual WAIT codec/handler/host/log/KV, transport/queue seams."""
from pathlib import Path
import os,tempfile,json,hashlib
import test_u4_flock_receipt as server
import test_u4_wait_owner as client
root=Path(__file__).resolve().parents[1]
code=server.code[:server.code.index('int main(void)')]+client.code[:client.code.index('struct transport{')].replace('#include "client_internal.h"','#include "'+str(root/'src/client/client_internal.h')+'"')
stub='static void set_inode_rc(struct efs_msg_inode_reply*out,int rc,int hint){(void)hint;host_rc=rc;out->status=rc?EFS_INODE_RPC_ERROR:EFS_INODE_RPC_OK;}'
code=code.replace(stub,server.fn(server.host,'static uint8_t rc_to_inode_status(')+'\nstatic void set_inode_rc(struct efs_msg_inode_reply*out,int rc,int hint){(void)hint;host_rc=rc;out->status=rc_to_inode_status(rc);}')
code+='void efs_client_session_fence(int rc){(void)rc;}\n'+server.fn(client.source,'static int rpc_status_to_efs(')+r'''
static int drop,omit_proof,bad_generation,bad_sequence,bad_marker;
static int rpc_send_recv_admitted(uint32_t shard,const struct efs_opid*id,uint8_t type,const void*body,uint32_t bytes,uint8_t expect,void*out,uint32_t size,uint32_t cap,uint32_t*copied){assert(shard==efs_kv_inode_shard(42)&&id->seq&&type==EFS_MSG_INODE_FLOCK&&expect==EFS_MSG_INODE_FLOCK_REPLY&&size==sizeof(struct efs_msg_inode_reply)&&!cap&&!copied);struct efs_msg_inode_reply r=dispatch((void*)body,bytes);if(drop){drop=0;return EFS_ERR_NET;}if(omit_proof)r.inode.nlink=0;if(bad_generation)r.inode.generation++;if(bad_sequence)r.inode.ino++;if(bad_marker)r.inode.nlink=2;memcpy(out,&r,size);return EFS_OK;}
int efs_client_rpc_identity_revoked(const struct efs_opid*id,int*revoked){(void)id;*revoked=0;return EFS_OK;}
'''+server.fn(client.source,'int efs_client_wait_submit_rpc(')+r'''
static void begin_wait(struct efs_client_wait_request*r){assert(!efs_client_wait_begin(r,1,42,1,EFS_FLOCK_EX|EFS_FLOCK_WAIT,500,0,UINT64_MAX));}
static struct efs_msg_inode_reply control(struct efs_client_wait_request*r,uint8_t action,int legacy){uint8_t packet[sizeof(struct efs_msg_inode_flock)+EFS_FLOCK_RANGE_LEN+EFS_OPID_WIRE_LEN+EFS_FLOCK_WAIT_EXTRA_LEN];struct efs_msg_inode_flock req={.export_id=1,.ino=r->ino,.op=r->op|EFS_FLOCK_RETAINED,.owner=r->owner};memcpy(packet,&req,sizeof(req));uint8_t*p=packet+sizeof(req);memcpy(p,&r->start,8);memcpy(p+8,&r->end,8);efs_opid_req_pack(&r->q,p+16);memcpy(p+16+EFS_OPID_WIRE_LEN,&r->generation,8);p[16+EFS_OPID_WIRE_LEN+8]=action;return dispatch(packet,legacy?sizeof(req)+16+EFS_SESS_WIRE_LEN:sizeof(packet));}
#define WSLOT(s) g_client.wait_inflight[(s)-EFS_OPID_INFLIGHT]
int main(void){struct efs_raft_host h={.kv=efs_kv_mem_create(),.running=1,.wait_mu=PTHREAD_MUTEX_INITIALIZER};g_host=&h;seed(h.kv,42);allow_wait=1;
 struct efs_client_wait_request r={0};begin_wait(&r);int slot=r.slot;struct efs_msg_inode_reply p=control(&r,EFS_FLOCK_WAIT_PROBE,0);assert(p.status==EFS_INODE_RPC_BUSY&&!p.inode.nlink&&!proposals);p=control(&r,0,1);assert(p.status==EFS_INODE_RPC_INVAL&&!proposals);
 /* the old form (a blocking WAIT in the ordinary space) is refused before anything is proposed */
 struct efs_client_wait_request old=r;efs_opid_session_uuid(old.q.id.client_uuid,r.q.id.client_uuid);p=control(&old,EFS_FLOCK_WAIT_SUBMIT,0);assert(p.status==EFS_INODE_RPC_INVAL&&!proposals);p=control(&old,EFS_FLOCK_WAIT_CANCEL,0);assert(p.status==EFS_INODE_RPC_INVAL&&!proposals);
 drop=1;assert(efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_NET&&!r.complete&&WSLOT(slot)&&efs_lock_count(h.kv,42,1)==1);int before=proposals;
 hosted=0;assert(!efs_client_wait_cancel(&r,efs_client_wait_submit_rpc,NULL));hosted=1;assert(r.complete&&r.slot==-1&&!WSLOT(slot)&&proposals==before&&efs_lock_count(h.kv,42,1)==1);
 admission=EFS_ERR_FENCED;int fenced_before=proposals;p=control(&r,EFS_FLOCK_WAIT_SUBMIT,0);assert(p.status==EFS_INODE_RPC_OK&&p.inode.nlink==EFS_FLOCK_WAIT_KNOWN&&proposals==fenced_before);struct efs_client_wait_request future=r;future.q.id.seq++;p=control(&future,EFS_FLOCK_WAIT_SUBMIT,0);assert(p.status==EFS_INODE_RPC_FENCED&&!p.inode.nlink&&proposals==fenced_before);admission=0;
 struct efs_lock_req unlock=request(0,0,500);memset(&unlock.request,0,sizeof(unlock.request));assert(!efs_lock_release(h.kv,&unlock));h.kv=restart(h.kv);p=control(&r,EFS_FLOCK_WAIT_SUBMIT,0);assert(p.status==EFS_INODE_RPC_OK&&p.inode.nlink==EFS_FLOCK_WAIT_KNOWN&&!efs_lock_count(h.kv,42,1));assert(!efs_client_wait_reset(&r));
 struct efs_lock_req holder=request(0,0,600);memset(&holder.request,0,sizeof(holder.request));assert(!efs_lock_grant(h.kv,&holder));begin_wait(&r);slot=r.slot;
 assert(efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_BUSY&&!r.complete&&WSLOT(slot));assert(efs_client_wait_cancel(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_AGAIN&&r.complete&&!WSLOT(slot));assert(!efs_lock_release(h.kv,&holder));p=control(&r,0,0);assert(p.status==EFS_INODE_RPC_LOCKED&&p.inode.nlink==1&&!efs_lock_count(h.kv,42,1));assert(!efs_client_wait_reset(&r));
 begin_wait(&r);bad_generation=1;assert(efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_PROTO&&!r.complete);bad_generation=0;bad_sequence=1;assert(efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_PROTO&&!r.complete);bad_sequence=0;bad_marker=1;assert(efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_PROTO&&!r.complete);bad_marker=0;omit_proof=1;assert(efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_BUSY&&!r.complete);omit_proof=0;assert(!efs_client_wait_cancel(&r,efs_client_wait_submit_rpc,NULL)&&r.complete);

 assert(efs_lock_count(h.kv,42,1)==1);assert(!efs_client_wait_reset(&r));
 assert(!efs_client_wait_begin(&r,1,42,1,EFS_FLOCK_UN,500,0,UINT64_MAX));slot=r.slot;drop=1;
 assert(efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_NET&&!r.complete&&!efs_lock_count(h.kv,42,1));
 assert(efs_client_wait_cancel(&r,efs_client_wait_submit_rpc,NULL)==EFS_ERR_INVAL&&!r.complete&&g_client.opid_inflight[slot]);
 assert(!efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL)&&r.complete&&!g_client.opid_inflight[slot]);
 struct efs_lock_req later=request(0,0,500);memset(&later.request,0,sizeof(later.request));assert(!efs_lock_grant(h.kv,&later));
 p=control(&r,EFS_FLOCK_WAIT_SUBMIT,0);assert(p.status==EFS_INODE_RPC_OK&&p.inode.nlink==1&&efs_lock_count(h.kv,42,1)==1);
 efs_kv_mem_free(h.kv);pthread_mutex_destroy(&h.wait_mu);puts("WAIT wire: pinned generation/full identity, pure probe, legacy refusal, forwarding, lost grant/cancel race, restart and exact proof parsing PASS");}
'''
server.code=code

def run(d):
 try:server.run(d)
 finally:
  p=d/'record.json'
  if p.exists():
   r=json.loads(p.read_text());r['client_source_sha256']=hashlib.sha256(client.source.encode()).hexdigest();r['test_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();p.write_text(json.dumps(r,indent=2)+'\n')
if __name__=='__main__':
 if os.environ.get('EFS_U4_RAW_DIR'):
  d=Path(os.environ['EFS_U4_RAW_DIR']);d.mkdir(parents=True,exist_ok=False);run(d)
 else:
  with tempfile.TemporaryDirectory(prefix='efs-u4-wait-wire-') as d:run(Path(d))
