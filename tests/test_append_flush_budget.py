#!/usr/bin/env python3
"""Actual append flush refuses expired work even when its stripe is free."""
from pathlib import Path
import os,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('efs_fuse')
def fn(p):
 a=s.index(p);return s[a:s.index('\n}',a)+2]
code=r'''
#include "client_internal.h"
void efs_buf_pressure_unlock(struct efs_qlock *l){efs_qlock_unlock(l);}
#include <errno.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <assert.h>
struct fuse_file_info{int unused;};
#define APPEND_MU_N 64
static uint64_t deadline;static int dirty,sync_rc,flush_rc,expire_sync;static unsigned flushes,reports,syncs;
static struct efs_qlock stripe;
static uint64_t now_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
/* Deterministic phase clock; RPC deadlines still use the real monotonic clock. */
static uint64_t stats_now_ms(void){static uint64_t t;return t+=40;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
int efs_client_rpc_past_deadline(void){return deadline&&now_ms()>=deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
static int virt_kind(efs_ino_t n){(void)n;return 0;}
static int efs_ino_has_unpublished(efs_ino_t n){(void)n;return dirty;}
static int efs_wb_sync_ino(efs_ino_t n){(void)n;syncs++;if(expire_sync)deadline=now_ms();return sync_rc;}
static struct efs_qlock *append_mu(efs_ino_t n){(void)n;return &stripe;}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ((void)(w),efs_qlock_trylock(append_mu(i),i,op))
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
int efs_dcache_flush_ino(efs_ino_t n){(void)n;flushes++;return flush_rc;}
int efs_client_report_dirty_ino(efs_ino_t n,int sync){(void)n;(void)sync;reports++;return EFS_OK;}
'''+fn('static int efs_append_flush_report_run(')+r'''
static void reset(void){dirty=1;sync_rc=flush_rc=expire_sync=0;flushes=reports=syncs=0;deadline=now_ms()+100;}
int main(void){assert(!efs_qlock_init(&stripe));reset();deadline=now_ms();assert(efs_append_flush_report_run(NULL,42,deadline,0)==EFS_ERR_BUSY&&!syncs&&!flushes&&!reports);
 reset();expire_sync=1;assert(efs_append_flush_report_run(NULL,42,deadline,0)==EFS_ERR_BUSY&&syncs==1&&!flushes&&!reports);
 reset();assert(!efs_qlock_lock(&stripe,1,"test"));deadline=now_ms()+10;assert(efs_append_flush_report_run(NULL,42,deadline,0)==EFS_ERR_BUSY&&!flushes&&!reports);efs_qlock_unlock(&stripe);
 reset();sync_rc=EFS_ERR_IO;assert(efs_append_flush_report_run(NULL,42,deadline,0)==EFS_ERR_IO&&!flushes);
 reset();flush_rc=EFS_ERR_IO;assert(efs_append_flush_report_run(NULL,42,deadline,0)==EFS_ERR_IO&&flushes==1&&!reports);assert(!efs_qlock_trylock(&stripe,1,"test"));efs_qlock_unlock(&stripe);
 reset();assert(!efs_append_flush_report_run(NULL,42,deadline,0)&&flushes==1&&reports==1);
 reset();dirty=0;deadline=now_ms();assert(!efs_append_flush_report_run(NULL,42,deadline,0)&&!syncs&&!flushes);return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-flush-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),str(root/'src/client/progress.c'),'-o',str(p.with_suffix(''))],check=True)
 env=dict(os.environ);env.pop('EFS_RPC_PROF',None)
 quiet=subprocess.run([str(p.with_suffix(''))],check=True,timeout=5,env=env,capture_output=True,text=True)
 assert 'CLOSE-PROF' not in quiet.stderr
 prof=subprocess.run([str(p.with_suffix(''))],check=True,timeout=5,env=dict(env,EFS_RPC_PROF='1'),capture_output=True,text=True)
 assert prof.stderr.count('CLOSE-PROF')==2,prof.stderr
 assert 'total_ms=200 wb_ms=40 append_lock_ms=80 put_ms=40 report_ms=40' in prof.stderr,prof.stderr
print('append flush: expired/free/contended stripe, post-drain expiry and failed-flush retention PASS')
