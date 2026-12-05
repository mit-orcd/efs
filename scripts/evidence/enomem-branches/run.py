#!/usr/bin/env python3
"""Bounded native branch discrimination; not a natural FUSE reproduction.
Uses unchanged production admission/pool code with deterministic pressure adapters.
Run from any directory: python3 scripts/evidence/enomem-branches/run.py
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile, sys, hashlib, platform, json, argparse
root=Path(__file__).resolve().parents[3]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source-id',help='full 40-hex commit ID of a verified source archive')
args=parser.parse_args()
if args.source_id is not None and not re.fullmatch(r'[0-9a-f]{40}',args.source_id):
    parser.error('--source-id must be a full lowercase 40-hex commit ID')
if (root/'.git').exists():
    top=Path(subprocess.check_output(['git','rev-parse','--show-toplevel'],cwd=root,text=True).strip()).resolve()
    if top!=root:parser.error('Git metadata does not identify this source root')
    source_id=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
    if args.source_id is not None and args.source_id!=source_id:
        parser.error('--source-id does not match Git HEAD')
    source_identity='git-head'
else:
    if args.source_id is None:parser.error('source archive requires explicit --source-id')
    source_id=args.source_id
    source_identity='caller-supplied-archive; archive hash verification required'
sys.path.insert(0,str(root/"tests"))
import csrc
s=csrc.module('efs_fuse','PRESSURE_WAIT_SOURCE')
def fn(name):
    m=re.search(r'^(?:static )?int '+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,name
    return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <pthread.h>
#include <errno.h>
#include "src/client/progress.c"
#include "src/client/put_full.h"
static int fail_calloc, fail_setspecific;
static void *test_calloc(size_t n,size_t z){return fail_calloc?NULL:calloc(n,z);}
static int test_setspecific(pthread_key_t k,const void *v){return fail_setspecific?ENOMEM:pthread_setspecific(k,v);}
#define efs_buf_pressure_wait native_pressure_wait
#define calloc test_calloc
#define pthread_setspecific test_setspecific
#include "src/client/bufpool.c"
uint64_t efs_dcache_puts_done(void){return 0;}
#undef calloc
#undef pthread_setspecific
#undef efs_buf_pressure_wait
#define FUSE_PRESSURE_CONTENDED 1
#define HELD_BYTES (32u << 20)
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
static struct efs_qlock stripe;
static uint64_t now,deadline,ready_at;
static unsigned waits,flushes,selected,reports;
static int locked,inflight,storage_rc,report_rc;
static unsigned char *owned;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_session_fenced(void){return 0;}
int efs_client_rpc_past_deadline(void){return deadline && now>=deadline;}
/* These pool/TLS/flush controls have no member reporting a full store. K176's
 * remembered-full verdict must stay absent, so it cannot mask their errno. */
int efs_client_put_cluster_full(void){return 0;}
uint64_t efs_client_put_refused(void){return 0;}
int efs_client_put_full_since(uint64_t mark){assert(mark==0);return 0;}
int efs_client_put_full_ask(int claim){assert(claim==0 || claim==1);return 0;}
void efs_client_put_full_asked(void){}
static uint64_t stats_now_ms(void){return now;}
static uint64_t fuse_chunk_size(void){return EFS_CHUNK_SIZE;}
static struct efs_qlock *append_mu(efs_ino_t ino){assert(ino==42);return &stripe;}
#define append_lock_try(i,op,w) ({struct efs_qlock *q_=append_mu(i);if(w)efs_buf_pressure_watch(q_,1);int r_=efs_qlock_trylock(q_,i,op);if(!r_&&(w))efs_buf_pressure_watch(q_,0);r_;}) /* clientflush piece 3 */
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static int fuse_pressure_kick(void){return 1;}
void efs_rdcache_trim(void){}
void efs_dcache_trim_metadata(void){}
efs_ino_t efs_dcache_pressure_ino(efs_ino_t after){selected++;return !inflight && after<42?42:0;}
static void release_body(void){
 assert(owned && owned[0]==0xa5 && owned[HELD_BYTES-1]==0x5a);
 efs_buf_free(owned,HELD_BYTES);owned=NULL;
}
int efs_dcache_flush_pressure_ino(efs_ino_t ino){
 assert(ino==42 && t_drain==1);flushes++;return storage_rc;
}
int efs_client_report_pressure_ino(efs_ino_t ino){
 assert(ino==42 && t_drain==1);reports++;
 if(!report_rc)release_body();
 return report_rc;
}
static int efs_test_pressure_wait(uint64_t end){
 waits++;
 assert(t_pressure_waiter);
 now=ready_at && ready_at<end?ready_at:end;
 if(ready_at && now>=ready_at){
  if(locked){efs_buf_pressure_unlock(&stripe);locked=0;}
  if(inflight && owned)release_body();
 }
 return now>=end?EFS_ERR_BUSY:EFS_OK;
}
#define efs_buf_pressure_wait efs_test_pressure_wait
'''+fn('pressure_flush_locked')+fn('fuse_pressure_flush')+fn('fuse_write_admit_run')+fn('fuse_write_admit')+r'''
static void reset(uint64_t end,uint64_t ready,int pending){
 assert(!owned && !g_live && !g_reserved && !g_meta_reserved && !t_drain);
 now=1;deadline=end;ready_at=ready;waits=flushes=selected=0;storage_rc=0;
 inflight=pending;owned=efs_buf_alloc(HELD_BYTES);assert(owned);
 owned[0]=0xa5;owned[HELD_BYTES-1]=0x5a;
 if(!inflight){assert(!efs_qlock_lock(&stripe,42,"test"));locked=1;}
}
static void cleanup(int admitted){
 assert(!t_drain);
 if(admitted){
  assert(g_reserved==2u*1024*1024 && g_meta_reserved==4*EFS_DCACHE_ENTRY_BUDGET);
  assert(!owned && !g_live);efs_buf_unreserve();
 }else{
  assert(!g_reserved && !g_meta_reserved);
  if(owned)release_body();
 }
 if(locked){efs_qlock_unlock(&stripe);locked=0;}
 assert(!g_live && !g_reserved && !g_meta_reserved);
}
int main(int argc,char **argv){
 assert(argc==3);
 int mode=atoi(argv[1]);size_t size=(size_t)strtoull(argv[2],NULL,10);
 assert(!setenv("EFS_DCACHE_HARD_BYTES","33554432",1));
 assert(!efs_qlock_init(&stripe));
 reset(30001,901,0);
 /* The real pool is full. Key, allocation and TLS installation refusal are
  * injected independently before any thread credit owner has been created. */
 assert(!t_credit_owner);
 if(mode==1)g_credit_key_error=EAGAIN;
 if(mode==2)fail_calloc=1;
 if(mode==3)fail_setspecific=1;
 if(mode==4)storage_rc=EFS_ERR_NOMEM;
 if(mode==5)ready_at=0;
 if(mode==6)report_rc=EFS_ERR_NOMEM;
 int rc=fuse_write_admit(size);
 if(mode>=1 && mode<=3){
  assert(rc==-ENOMEM && !selected && !waits && !flushes);
  assert(!t_credit_owner && owned && now==1);
 }else if(mode==4 || mode==6){
  /* K170: a flush cut by NOMEM is REPORTed too (mode 4 publishes and frees the body). */
  assert(rc==-ENOMEM && flushes==1 && waits==1 && (mode==6)==(owned!=NULL) && now==901);
  assert(t_credit_owner && reports==1);
 }else if(mode==5){
  assert(rc==-EAGAIN && !flushes && waits==1 && owned && now==30001);
 }else{
  assert(mode==0 && rc==0 && flushes==1 && waits==1 && !owned && now==901);
  uint64_t chunks=(size+EFS_CHUNK_SIZE-1)/EFS_CHUNK_SIZE+2;
  assert(g_reserved==chunks*4*EFS_CHUNK_SIZE);
  assert(g_meta_reserved==chunks*EFS_DCACHE_ENTRY_BUDGET);
  efs_buf_unreserve();
 }
 assert(deadline==30001 && !t_drain && !t_pressure_waiter);
 printf("mode=%d size=%zu rc=%d waits=%u flushes=%u elapsed=%llu PASS\n",
        mode,size,rc,waits,flushes,(unsigned long long)(now-1));
 cleanup(0);
}

'''
with tempfile.TemporaryDirectory(prefix='efs-pressure-wait-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root),'-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    for mode in range(7):
        for size in (4,7,262144,1048528):
            subprocess.run([str(p.with_suffix('')),str(mode),str(size)],check=True,timeout=5)
    print(json.dumps({"source":source_id,"source_identity":source_identity,"platform":platform.platform(),"compiler":subprocess.check_output(shlex.split(os.environ.get('CC','cc'))+["--version"],text=True).splitlines()[0],"generated_c_sha256":hashlib.sha256(code.encode()).hexdigest(),"binary_sha256":hashlib.sha256(p.with_suffix('').read_bytes()).hexdigest(),"cases":28,"scope":"deterministic branch fixture; natural reproduction NOTRUN"},sort_keys=True))
