#!/usr/bin/env python3
"""Joined WAIT retries: one live joiner per identity (a newer resend releases the older one), and the
owner's completion answers the newest. Real host_lock_wait text; queue, receipt and leader seams stubbed.
EFS_U4_HOST_SOURCE selects an alternate raft_host.c (mutants)."""
from pathlib import Path
import os,shlex,subprocess,sys,tempfile
from sanitize_env import cflags,wrap
root=Path(__file__).resolve().parents[1]
src=Path(os.environ.get('EFS_U4_HOST_SOURCE',root/'src/server/raft_host.c')).read_text()
def cut(x,y='\n}\n'):
 a=src.index(x)
 while src.index(';',a)<src.index('{',a) and not x.startswith('struct'):a=src.index(x,a+1)
 return src[a:src.index(y,a)+len(y)]
code=r'''
#define _GNU_SOURCE
#include "efs/opid.h"
#include "efs/lock.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <limits.h>
#include <unistd.h>
#define HOST_LOCK_WAIT_MS 50
#define HOST_LOCK_ORDER_AT 81
#define HOST_LOCK_IDENT_LEN (HOST_LOCK_ORDER_AT + 16 + 8 * EFS_LOCK_EXC_MAX)
struct efs_kv;
'''+cut('struct host_lock_wait {','\n};\n')+r'''
struct efs_raft_host {pthread_mutex_t wait_mu;struct host_lock_wait *wait_head,*wait_tail;uint64_t wait_grants;int running,leader;struct efs_kv*kv;};
static void lock_wait_publish_locked(struct efs_raft_host*h){(void)h;} /* the EFS_FAULTS queue-state hook (K120) */
static void efs_telemetry_log(int c,const char*f,...){(void)c;(void)f;}
static int owner_seen;static pthread_mutex_t om=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t oc=PTHREAD_COND_INITIALIZER;
static int host_is_leader(struct efs_raft_host*h,uint8_t g){(void)g;return __atomic_load_n(&h->leader,__ATOMIC_ACQUIRE);}
static int host_leader_hint(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return -1;}
static int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;return 0;}
static int blocked=1,proposals,commit;
int efs_lock_blocked(struct efs_kv*kv,const struct efs_lock_req*r,struct efs_lock_owner*hit){(void)kv;(void)r;(void)hit;return blocked;}
static int pack_lock_cmd(uint8_t*o,uint32_t*n,uint8_t k,const struct efs_lock_req*r){(void)o;(void)n;(void)k;(void)r;return 0;}
static int receipt_known;
static int host_propose_wait(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,int*hint){(void)h;(void)g;(void)c;(void)n;(void)hint;proposals++;if(commit)__atomic_store_n(&receipt_known,1,__ATOMIC_RELEASE);return 0;}
static uint32_t efs_kv_inode_shard(efs_ino_t i){(void)i;return 0;}
static int efs_meta_apply_opid_probe_wait(struct efs_kv*kv,uint32_t sh,const struct efs_opid*id,struct efs_opid_reply*rp){(void)kv;(void)sh;(void)id;
 if(!__atomic_exchange_n(&owner_seen,1,__ATOMIC_ACQ_REL)){pthread_mutex_lock(&om);pthread_cond_broadcast(&oc);pthread_mutex_unlock(&om);} /* the owner has queued and reached its first probe */
 if(!__atomic_load_n(&receipt_known,__ATOMIC_ACQUIRE)){return 0;}
 rp->rc=EFS_OK;return 1;}
'''+''.join(cut(n) for n in ('static int lock_wait_queued_locked(','static int lock_wait_is_head_locked(','static void lock_wait_signal_locked(','static void lock_wait_unlink_locked(','static void lock_wait_put_locked(','static int lock_wait_finish(','static int host_lock_wait('))+r'''
static struct efs_raft_host h={.wait_mu=PTHREAD_MUTEX_INITIALIZER,.running=1,.leader=1};
static struct efs_lock_req req;
struct res{int rc,hint;pthread_t t;};
static void*run(void*a){struct res*r=a;r->rc=host_lock_wait(&h,0,&req,&r->hint);return NULL;}
/* Event-driven: the owner posts a condition from its first probe (after it queued); a joiner broadcasts the wait's cv after it counted itself. */
static void owner_ready(void){pthread_mutex_lock(&om);while(!__atomic_load_n(&owner_seen,__ATOMIC_ACQUIRE))pthread_cond_wait(&oc,&om);pthread_mutex_unlock(&om);}
static int qlen(void){int n=0;pthread_mutex_lock(&h.wait_mu);for(struct host_lock_wait*w=h.wait_head;w;w=w->next)n++;pthread_mutex_unlock(&h.wait_mu);return n;}
static void joiners(uint64_t n){pthread_mutex_lock(&h.wait_mu);assert(h.wait_head); /* owner_ready() ran: the owner queued before it probed */while(h.wait_head->joins<n)pthread_cond_wait(&h.wait_head->cv,&h.wait_mu);pthread_mutex_unlock(&h.wait_mu);}
int main(void){
 req.ino=42;req.generation=1;req.domain=EFS_LOCK_FLOCK;req.type=EFS_LOCK_EX;req.start=0;req.end=UINT64_MAX;req.owner.id=500;req.owner.epoch=1;req.owner.uuid[0]=1;
 req.request.id.seq=5;req.request.id.session_epoch=1;req.request.id.client_uuid[0]=1;req.request.ack=4;
 struct res o={0},a={0},b={0},c={0};
 assert(!pthread_create(&o.t,NULL,run,&o));owner_ready();                /* the owner queues */
 assert(!pthread_create(&a.t,NULL,run,&a));joiners(1);assert(qlen()==1);                /* first resend parks on the owner: no second queue position (K120) */
 assert(!pthread_create(&b.t,NULL,run,&b));
 assert(!pthread_join(a.t,NULL));                                      /* the newer resend releases the older one */
 assert(a.rc==EFS_ERR_BUSY);
 pthread_mutex_lock(&h.wait_mu);assert(h.wait_head&&h.wait_head->refs==2&&!h.wait_head->next);pthread_mutex_unlock(&h.wait_mu); /* owner + exactly one joiner, one queue position */
 assert(!pthread_create(&c.t,NULL,run,&c));assert(!pthread_join(b.t,NULL));assert(b.rc==EFS_ERR_BUSY);
 pthread_mutex_lock(&h.wait_mu);assert(h.wait_head->refs==2);pthread_mutex_unlock(&h.wait_mu);
 __atomic_store_n(&receipt_known,1,__ATOMIC_RELEASE);
 assert(!pthread_join(o.t,NULL)&&!pthread_join(c.t,NULL));assert(o.rc==EFS_OK&&c.rc==EFS_OK);
 /* leader loss releases a parked joiner too */
 __atomic_store_n(&receipt_known,0,__ATOMIC_RELEASE);__atomic_store_n(&owner_seen,0,__ATOMIC_RELEASE);struct res o2={0},j={0};req.request.id.seq=6;
 assert(!pthread_create(&o2.t,NULL,run,&o2));owner_ready();assert(!pthread_create(&j.t,NULL,run,&j));joiners(1);
 __atomic_store_n(&h.leader,0,__ATOMIC_RELEASE);assert(!pthread_join(j.t,NULL));assert(!pthread_join(o2.t,NULL));assert(j.rc==EFS_ERR_NOT_PRIMARY||j.rc==EFS_ERR_BUSY);
 /* K120: a grant committed, its reply lost: the resend answers from the receipt and never proposes a second grant */
 __atomic_store_n(&h.leader,1,__ATOMIC_RELEASE);__atomic_store_n(&receipt_known,0,__ATOMIC_RELEASE);blocked=0;commit=1;proposals=0;req.request.id.seq=7;
 struct res g1={0},g2={0};assert(!pthread_create(&g1.t,NULL,run,&g1)&&!pthread_join(g1.t,NULL));assert(g1.rc==EFS_OK&&proposals==1&&qlen()==0);
 assert(!pthread_create(&g2.t,NULL,run,&g2)&&!pthread_join(g2.t,NULL));assert(g2.rc==EFS_OK&&proposals==1&&qlen()==0);
 puts("WAIT join: one live joiner per identity, newer resend releases the older, owner answers the newest, leader loss releases PASS");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-u4-wait-join-') as d:
 p=Path(d)/'t.c';p.write_text(code);exe=p.with_suffix('')
 cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread']+cflags()+['-I'+str(root/'include'),str(p),'-o',str(exe)]
 q=subprocess.run(cmd,capture_output=True,text=True);assert q.returncode==0,q.stderr[:3000]
 r=subprocess.run(wrap()+[str(exe)],capture_output=True,text=True,timeout=60);print(r.stdout,end='');assert r.returncode==0,(r.stderr)
