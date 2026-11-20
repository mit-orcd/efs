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
#define HOST_LOCK_IDENT_LEN 81
struct efs_kv;
'''+cut('struct host_lock_wait {','\n};\n')+r'''
struct efs_raft_host {pthread_mutex_t wait_mu;struct host_lock_wait *wait_head,*wait_tail;int running,leader;struct efs_kv*kv;};
static int receipt_known;
static int host_is_leader(struct efs_raft_host*h,uint8_t g){(void)g;return h->leader;}
static int host_leader_hint(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return -1;}
static int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;return 0;}
int efs_lock_blocked(struct efs_kv*kv,const struct efs_lock_req*r,struct efs_lock_owner*hit){(void)kv;(void)r;(void)hit;return 1;}
static int pack_lock_cmd(uint8_t*o,uint32_t*n,uint8_t k,const struct efs_lock_req*r){(void)o;(void)n;(void)k;(void)r;return 0;}
static int host_propose_wait(struct efs_raft_host*h,uint8_t g,const uint8_t*c,uint32_t n,int*hint){(void)h;(void)g;(void)c;(void)n;(void)hint;return 0;}
static uint32_t efs_kv_inode_shard(efs_ino_t i){(void)i;return 0;}
static int efs_meta_apply_opid_probe(struct efs_kv*kv,uint32_t sh,const struct efs_opid*id,struct efs_opid_reply*rp){(void)kv;(void)sh;(void)id;
 if(!__atomic_load_n(&receipt_known,__ATOMIC_ACQUIRE)){return 0;}
 rp->rc=EFS_OK;return 1;}
'''+''.join(cut(n) for n in ('static int lock_wait_queued_locked(','static int lock_wait_is_head_locked(','static void lock_wait_signal_locked(','static void lock_wait_unlink_locked(','static void lock_wait_put_locked(','static int lock_wait_finish(','static int host_lock_wait('))+r'''
static struct efs_raft_host h={.wait_mu=PTHREAD_MUTEX_INITIALIZER,.running=1,.leader=1};
static struct efs_lock_req req;
struct res{int rc,hint;pthread_t t;};
static void*run(void*a){struct res*r=a;r->rc=host_lock_wait(&h,0,&req,&r->hint);return NULL;}
static void settle(int want){for(int i=0;i<4000;i++){pthread_mutex_lock(&h.wait_mu);unsigned refs=h.wait_head?h.wait_head->refs:0;uint64_t j=h.wait_head?h.wait_head->joins:0;pthread_mutex_unlock(&h.wait_mu);if(refs==(unsigned)want||(want<0&&j>0))return;usleep(1000);}}
int main(void){
 req.ino=42;req.generation=1;req.domain=EFS_LOCK_FLOCK;req.type=EFS_LOCK_EX;req.start=0;req.end=UINT64_MAX;req.owner.id=500;req.owner.epoch=1;req.owner.uuid[0]=1;
 req.request.id.seq=5;req.request.id.session_epoch=1;req.request.id.client_uuid[0]=1;req.request.id.client_uuid[15]=0x80;req.request.ack=4;
 struct res o={0},a={0},b={0},c={0};
 assert(!pthread_create(&o.t,NULL,run,&o));settle(1);                /* the owner queues */
 assert(!pthread_create(&a.t,NULL,run,&a));settle(2);                /* first resend parks */
 assert(!pthread_create(&b.t,NULL,run,&b));
 assert(!pthread_join(a.t,NULL));                                      /* the newer resend releases the older one */
 assert(a.rc==EFS_ERR_BUSY);
 pthread_mutex_lock(&h.wait_mu);assert(h.wait_head&&h.wait_head->refs==2);pthread_mutex_unlock(&h.wait_mu); /* owner + exactly one joiner */
 assert(!pthread_create(&c.t,NULL,run,&c));assert(!pthread_join(b.t,NULL));assert(b.rc==EFS_ERR_BUSY);
 pthread_mutex_lock(&h.wait_mu);assert(h.wait_head->refs==2);pthread_mutex_unlock(&h.wait_mu);
 __atomic_store_n(&receipt_known,1,__ATOMIC_RELEASE);
 assert(!pthread_join(o.t,NULL)&&!pthread_join(c.t,NULL));assert(o.rc==EFS_OK&&c.rc==EFS_OK);
 /* leader loss releases a parked joiner too */
 receipt_known=0;h.leader=1;struct res o2={0},j={0};req.request.id.seq=6;
 assert(!pthread_create(&o2.t,NULL,run,&o2));settle(1);assert(!pthread_create(&j.t,NULL,run,&j));settle(2);
 h.leader=0;assert(!pthread_join(j.t,NULL));assert(!pthread_join(o2.t,NULL));assert(j.rc==EFS_ERR_NOT_PRIMARY||j.rc==EFS_ERR_BUSY);
 puts("WAIT join: one live joiner per identity, newer resend releases the older, owner answers the newest, leader loss releases PASS");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-u4-wait-join-') as d:
 p=Path(d)/'t.c';p.write_text(code);exe=p.with_suffix('')
 cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread']+cflags()+['-I'+str(root/'include'),str(p),'-o',str(exe)]
 q=subprocess.run(cmd,capture_output=True,text=True);assert q.returncode==0,q.stderr[:3000]
 r=subprocess.run(wrap()+[str(exe)],capture_output=True,text=True,timeout=60);print(r.stdout,end='');assert r.returncode==0,(r.stderr)
