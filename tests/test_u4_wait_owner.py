#!/usr/bin/env python3
"""Actual retained WAIT owner and ACK admission; transport callback seam only."""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,tempfile
from sanitize_env import cflags,wrap
root=Path(__file__).resolve().parents[1]
path=Path(os.environ.get('EFS_U4_WAIT_CLIENT_SOURCE',root/'src/client/inode_rpc.c'));source=path.read_text()
def fn(name):
 a=source.index(name);return source[a:source.index('\n}',a)+2]+'\n'
code=r'''
#include "client_internal.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
struct efs_client g_client;
static pthread_mutex_t opid_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t opid_cv=PTHREAD_COND_INITIALIZER;
static int expired;
int efs_client_rpc_past_deadline(void){return expired;}
uint64_t efs_client_rpc_deadline_ms(void){return 0;}
static void opid_seed_locked(void){if(!g_client.opid_next){g_client.opid_next=1;g_client.opid_uuid[0]=1;g_client.opid_epoch=1;}}
'''+''.join(fn(n) for n in ('static int opid_take_locked(','static int opid_try_begin(','static void opid_end(','static void opid_refresh_ack(','int efs_client_wait_begin(','static int wait_request_complete(','int efs_client_wait_resume(','int efs_client_wait_cancel(','int efs_client_wait_reset('))+r'''
struct transport{int calls,known,rc,cancel;struct efs_opid id;};
static int submit(void*ctx,const struct efs_client_wait_request*r,int cancel,int*known){struct transport*t=ctx;t->calls++;assert(cancel==t->cancel);assert(r->ino==42&&r->generation==9&&r->owner==500&&r->start==10&&r->end==20&&r->export_id==1&&r->op==(EFS_FLOCK_EX|EFS_FLOCK_WAIT|EFS_FLOCK_FCNTL));assert(!memcmp(&r->q.id,&t->id,sizeof(t->id))&&r->q.ack<r->q.id.seq);*known=t->known;return t->rc;}
static int begin(struct efs_client_wait_request*r){return efs_client_wait_begin(r,1,42,9,EFS_FLOCK_EX|EFS_FLOCK_WAIT|EFS_FLOCK_FCNTL,500,10,20);}
int main(void){struct efs_client_wait_request r={0};struct transport t={0};assert(!begin(&r));t.id=r.q.id;int slot=r.slot;assert(slot>=0&&g_client.opid_inflight[slot]==r.q.id.seq);
 assert(efs_client_wait_resume(&r,submit,&t)==EFS_ERR_BUSY);assert(!r.complete&&r.active&&r.attempted&&r.slot==slot&&g_client.opid_inflight[slot]);
 assert(efs_client_wait_reset(&r)==EFS_ERR_BUSY);assert(begin(&r)==EFS_ERR_BUSY);
 t.rc=EFS_ERR_NET;assert(efs_client_wait_resume(&r,submit,&t)==EFS_ERR_NET);assert(!r.complete&&g_client.opid_inflight[slot]);
 expired=1;int calls=t.calls;assert(efs_client_wait_cancel(&r,submit,&t)==EFS_ERR_NET&&r.cancel_requested);assert(t.calls==calls&&g_client.opid_inflight[slot]);expired=0;
 t.cancel=1;assert(efs_client_wait_resume(&r,submit,&t)==EFS_ERR_NET&&!r.complete);
 t.known=2;t.rc=EFS_ERR_AGAIN;assert(efs_client_wait_resume(&r,submit,&t)==EFS_ERR_PROTO&&!r.complete);
 t.known=1;t.rc=EFS_ERR_NET;assert(efs_client_wait_resume(&r,submit,&t)==EFS_ERR_PROTO&&!r.complete);
 t.rc=EFS_ERR_AGAIN;assert(efs_client_wait_resume(&r,submit,&t)==EFS_ERR_AGAIN&&r.complete&&r.slot==-1&&!g_client.opid_inflight[slot]);calls=t.calls;
 assert(efs_client_wait_resume(&r,NULL,NULL)==EFS_ERR_AGAIN&&t.calls==calls);assert(efs_client_wait_cancel(&r,NULL,NULL)==EFS_ERR_AGAIN);assert(!efs_client_wait_reset(&r));
 /* A late GRANT is kept as its terminal result, never compensated here. */
 assert(!begin(&r));t=(struct transport){.id=r.q.id,.rc=EFS_ERR_NET};assert(efs_client_wait_resume(&r,submit,&t)==EFS_ERR_NET);t.cancel=1;t.known=1;t.rc=EFS_OK;assert(!efs_client_wait_cancel(&r,submit,&t)&&r.complete);assert(t.calls==2);assert(!efs_client_wait_reset(&r));
 /* Never-sent cancellation can retire locally, with no transport call. */
 assert(!begin(&r));slot=r.slot;assert(efs_client_wait_cancel(&r,NULL,NULL)==EFS_ERR_AGAIN&&r.complete&&!g_client.opid_inflight[slot]);assert(!efs_client_wait_reset(&r));
 struct efs_client_wait_request owners[EFS_OPID_INFLIGHT+1]={0};for(unsigned i=0;i<EFS_OPID_INFLIGHT;i++)assert(!begin(&owners[i]));assert(begin(&owners[EFS_OPID_INFLIGHT])==EFS_ERR_BUSY&&!owners[EFS_OPID_INFLIGHT].active);
 for(unsigned i=0;i<EFS_OPID_INFLIGHT;i++){assert(efs_client_wait_cancel(&owners[i],NULL,NULL)==EFS_ERR_AGAIN);}assert(!begin(&owners[EFS_OPID_INFLIGHT]));assert(efs_client_wait_cancel(&owners[EFS_OPID_INFLIGHT],NULL,NULL)==EFS_ERR_AGAIN);
 assert(efs_client_wait_begin(&r,1,42,0,EFS_FLOCK_EX|EFS_FLOCK_WAIT,500,0,UINT64_MAX)==EFS_ERR_INVAL);
 puts("WAIT owner: immutable identity/FileID/body, bounded admission, sticky cancellation, deadline/unknown ACK retention, exact proof retirement and no compensating unlock PASS");}
'''
def run(d):
 p=d/'owner.c';p.write_text(code);(d/'client-source.c').write_text(source);exe=d/'owner'
 cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),str(root/'src/sim/opid.c'),'-o',str(exe)]+cflags()
 record={'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'header_sha256':hashlib.sha256((root/'src/client/client_internal.h').read_bytes()).hexdigest(),'test_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'harness_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'compile':cmd,'run':wrap()+[str(exe)]}
 r=subprocess.run(cmd,capture_output=True,text=True);record['build_exit']=r.returncode;(d/'build.log').write_text(r.stdout+r.stderr)
 if not r.returncode:
  r=subprocess.run(record['run'],capture_output=True,text=True,timeout=5);record['run_exit']=r.returncode;(d/'run.log').write_text(r.stdout+r.stderr);record['binary_sha256']=hashlib.sha256(exe.read_bytes()).hexdigest()
 (d/'record.json').write_text(json.dumps(record,indent=2)+'\n');assert record.get('build_exit')==0,(d/'build.log').read_text();assert record.get('run_exit')==0,(d/'run.log').read_text();print((d/'run.log').read_text(),end='')
if __name__=='__main__':
 if os.environ.get('EFS_U4_RAW_DIR'):
  d=Path(os.environ['EFS_U4_RAW_DIR']);d.mkdir(parents=True,exist_ok=False);run(d)
 else:
  with tempfile.TemporaryDirectory(prefix='efs-u4-wait-owner-') as d:run(Path(d))
