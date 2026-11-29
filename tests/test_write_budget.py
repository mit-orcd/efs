#!/usr/bin/env python3
"""The production data entry points (FUSE write and write_buf, the flush+REPORT
and the pressure flush) scope one inherited call budget, and run in a wait scope
(K171) that ends where that budget does."""
from pathlib import Path
import re,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('efs_fuse')
def fn(name):
 m=re.search(r'^(?:static )?int '+name+r'\([^;]+?\)\n\{',s,re.M)
 return s[m.start():s.index('\n}',m.end())+2]
flags=['-D_GNU_SOURCE','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(root/'src/client/progress.c'),'-pthread']
code=r'''
#include <stdint.h>
#include <stddef.h>
#include <sys/types.h>
#include <errno.h>
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <pthread.h>
#include "progress.h"
struct fuse_file_info {int flags;};struct fuse_bufvec {int unused;};
static uint64_t deadline,seen,now=1000;static int calls,write_result=-EIO,sync_calls,sync_result,sync_data;
uint64_t efs_net_deadline_ms(void) {return deadline;} /* progress.c */
/* In a wait scope that ends where the budget does. */
static int scoped(void) {struct efs_wait_scope *s=efs_wait_current();return s&&s->absolute_ms==deadline;}
static int efs_dcache_trace_on(void) {return 0;}
static uint64_t efs_file_ino(struct fuse_file_info *fi,int unused) {(void)fi;(void)unused;return 42;}
static int fuse_fsync_run(int ino,int data,struct fuse_file_info *fi,const char *caller) {(void)ino;(void)fi;assert(!strcmp(caller,"o_sync")&&deadline==seen&&scoped());sync_calls++;sync_data=data;return sync_result;}
static size_t fuse_buf_size(struct fuse_bufvec *b) {(void)b;return 4096;}
static uint64_t stats_now_ms(void) {return now;}
static uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
static int efs_client_rpc_past_deadline(void) {return deadline&&now>=deadline;}
/* K176: nothing is refused as full here (test_k170_open_flush.py covers that). */
static uint64_t efs_client_put_refused(void) {return 0;}
static int efs_client_put_cluster_full(void) {return 0;}
static int efs_client_put_full_since(uint64_t mark) {(void)mark;return 0;}
static int efs_client_session_fenced(void) {return 0;}
static int efs_fuse_write_run(const char *p,const char *b,size_t n,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)n;(void)o;(void)f;assert(scoped());seen=deadline;calls++;return write_result;}
static int efs_fuse_write_buf_run(const char *p,struct fuse_bufvec *b,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)o;(void)f;assert(scoped());seen=deadline;calls++;return write_result;}
'''+fn('fuse_write_admission_error')+fn('efs_fuse_sync_write_result')+fn('efs_fuse_write')+fn('efs_fuse_write_buf')+r'''
#define FUSE_PRESSURE_CONTENDED 1
static struct efs_qlock stripe;
static struct efs_qlock *append_mu(uint64_t ino) {(void)ino;return &stripe;}
static void efs_buf_pressure_watch(struct efs_qlock *m,int on) {(void)m;(void)on;}
static void efs_buf_pressure_unlock(struct efs_qlock *m) {efs_qlock_unlock(m);}
static int pressure_flush_locked(uint64_t ino) {(void)ino;assert(scoped());seen=deadline;return 7;}
static int efs_append_flush_report_run(struct fuse_file_info *fi,uint64_t ino,uint64_t prev,uint64_t started) {
 (void)fi;(void)ino;(void)prev;(void)started;assert(scoped());seen=deadline;return 8;}
struct efs_buf_pressure_waiter {int registered;};
static void efs_buf_pressure_end(void *w) {(void)w;}
static int append_flush_room_run(const char *c,uint64_t ino,uint64_t prev,struct efs_buf_pressure_waiter *w) {(void)c;(void)w;return efs_append_flush_report_run(NULL,ino,prev,stats_now_ms());}
'''+fn('efs_append_flush_report')+fn('fuse_pressure_flush')+r'''
static int flush_report(void) {return efs_append_flush_report(NULL,42);}
static int pressure(void) {return fuse_pressure_flush(42);}
static void flushes(void) {
 int (*entry[2])(void)={flush_report,pressure};
 for(int i=0;i<2;i++) {
  deadline=0;seen=0;assert(entry[i]()==8-i&&seen==31000&&!deadline&&!efs_wait_current());
  deadline=1100;assert(entry[i]()==8-i&&seen==1100&&deadline==1100&&!efs_wait_current());
  /* Inside another entry's scope, as at the unit cap. */
  struct efs_wait_scope outer;efs_wait_scope_enter(&outer,deadline);
  assert(entry[i]()==8-i&&efs_wait_current()==&outer);efs_wait_scope_leave(&outer);
 }
 deadline=0;
}
int main(void) {
 assert(!efs_qlock_init(&stripe));
 flushes();
 assert(efs_fuse_write(NULL,NULL,1,0,NULL)==-EIO&&seen==31000&&!deadline);
 deadline=1100;assert(efs_fuse_write_buf(NULL,NULL,0,NULL)==-EIO&&seen==1100&&deadline==1100);
 deadline=1000;assert(efs_fuse_write(NULL,NULL,1,0,NULL)==-EAGAIN&&deadline==1000&&calls==2);
 assert(efs_fuse_write_buf(NULL,NULL,0,NULL)==-EAGAIN&&deadline==1000&&calls==2);
 deadline=0;write_result=4096;struct fuse_file_info fi={0};
 assert(efs_fuse_write(NULL,NULL,4096,0,&fi)==4096 && !sync_calls && !deadline);
 fi.flags=O_DSYNC;
 assert(efs_fuse_write(NULL,NULL,4096,0,&fi)==4096 && sync_calls==1 && sync_data && !deadline);
 fi.flags=O_SYNC|O_APPEND;
 assert(efs_fuse_write_buf(NULL,NULL,0,&fi)==4096 && sync_calls==2 && !sync_data && !deadline);
 sync_result=-EIO;
 assert(efs_fuse_write(NULL,NULL,4096,0,&fi)==-EIO && sync_calls==3 && !deadline);
 sync_result=0;write_result=-ENOSPC;
 assert(efs_fuse_write_buf(NULL,NULL,0,&fi)==-ENOSPC && sync_calls==3);
 write_result=0;
 assert(efs_fuse_write(NULL,NULL,0,0,&fi)==0 && sync_calls==3);
 assert(!efs_wait_current());
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-write-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror',str(p),'-o',str(p.with_suffix(''))]+flags,check=True)
 result=subprocess.run([str(p.with_suffix(''))],capture_output=True,text=True)
 assert result.returncode==0,result.stderr
 assert result.stderr.count('write-admission-fail ')==2
 assert 'entry=write stage=entry-deadline ino=42 size=1' in result.stderr
 assert 'entry=write_buf stage=entry-deadline ino=42 size=0' in result.stderr
 assert result.stderr.count('rc=-'+str(__import__('errno').EAGAIN))==2
print('data call budgets and wait scopes: all four entries, nested restoration, synchronous publication/failure and expired refusal PASS')

# Exercise the actual admission wrappers as well as the public deadline scopes.
admit_code = code[:code.index('static int efs_fuse_write_run(')]
admit_code = admit_code.replace('struct fuse_file_info {int flags;}', 'struct fuse_file_info {int flags; uint64_t fh;}')
admit_code += r'''
static int report_rc,buffer_rc,report_released,buffer_released,stored;
static int fuse_validate_write_extent(off_t o,size_t n) {(void)o;(void)n;return 0;}
static int virt_kind(uint64_t i) {(void)i;return 0;}
static int fuse_odirect_unaligned(struct fuse_file_info *f,off_t o,size_t n) {(void)f;(void)o;(void)n;return 0;}
static int efs_wb_inode_stalled(uint64_t i) {(void)i;return 0;}
static uint64_t fuse_chunk_size(void) {return 65536;}
static int efs_client_report_admit(uint64_t n) {assert(n>0);return report_rc;}
static int fuse_stat_errno(int rc) {return rc;}
static int fuse_write_admit(size_t n) {assert(n);return buffer_rc;}
static void efs_client_report_unreserve(void) {report_released++;}
static void efs_buf_unreserve(void) {buffer_released++;}
/* A pass a unit gate refuses, `gated` times; the real wait struct, a stubbed wait. */
#define FUSE_UNIT_GATED INT_MIN
static int gated,gate_rc,gate_waits;
static int efs_fuse_write_admitted(const char *p,const char *b,size_t n,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)o;(void)f;if(gated){gated--;return FUSE_UNIT_GATED;}stored++;return (int)n;}
static int efs_fuse_write_buf_admitted(const char *p,struct fuse_bufvec *b,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)o;(void)f;if(gated){gated--;return FUSE_UNIT_GATED;}stored++;return 4096;}
static struct efs_wait *gate_wait;
static int efs_client_unit_gate_wait(uint64_t i,uint64_t o,uint64_t n,struct efs_wait *w) {
 assert(i==42&&!o&&n==4096);
 /* Nothing is held across the wait. */
 assert(report_released==buffer_released&&report_released==gate_waits+1);
 assert(!gate_wait||gate_wait==w);gate_wait=w;
 if(!w->since_ms)efs_wait_begin(w);
 gate_waits++;return gate_rc;
}
'''+fn('fuse_write_admission_error')+fn('fuse_unit_gate_wait')+fn('efs_fuse_write_pass')+fn('efs_fuse_write_run')+fn('efs_fuse_write_buf_pass')+fn('efs_fuse_write_buf_run')+r'''
int main(void) {
 struct fuse_file_info fi={.fh=42};struct fuse_bufvec buf={0};
 for(int mode=0;mode<2;mode++) {
  report_released=buffer_released=stored=0;report_rc=-EAGAIN;buffer_rc=0;
  int rc=mode?efs_fuse_write_buf_run(NULL,&buf,0,&fi):efs_fuse_write_run(NULL,NULL,4096,0,&fi);
  assert(rc==-EAGAIN&&!report_released&&!buffer_released&&!stored);
  report_rc=0;buffer_rc=-ENOMEM;
  rc=mode?efs_fuse_write_buf_run(NULL,&buf,0,&fi):efs_fuse_write_run(NULL,NULL,4096,0,&fi);
  assert(rc==-ENOMEM&&report_released==1&&!buffer_released&&!stored);
  buffer_rc=0;
  rc=mode?efs_fuse_write_buf_run(NULL,&buf,0,&fi):efs_fuse_write_run(NULL,NULL,4096,0,&fi);
  assert(rc==4096&&report_released==2&&buffer_released==1&&stored==1);
  /* Refused twice at a unit gate: credits given back before each wait, one wait across the passes. */
  report_released=buffer_released=stored=gate_waits=0;gate_wait=0;gated=2;gate_rc=EFS_OK;
  rc=mode?efs_fuse_write_buf_run(NULL,&buf,0,&fi):efs_fuse_write_run(NULL,NULL,4096,0,&fi);
  assert(rc==4096&&gate_waits==2&&report_released==3&&buffer_released==3&&stored==1);
  /* The wait gives up: the write is refused, nothing accepted. */
  report_released=buffer_released=stored=gate_waits=0;gate_wait=0;gated=1;gate_rc=EFS_ERR_BUSY;
  rc=mode?efs_fuse_write_buf_run(NULL,&buf,0,&fi):efs_fuse_write_run(NULL,NULL,4096,0,&fi);
  assert(rc==-EAGAIN&&gate_waits==1&&report_released==1&&buffer_released==1&&!stored);
 }
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-write-admission-') as d:
 p=Path(d)/'t.c';p.write_text(admit_code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-Wno-unused-variable',str(p),'-o',str(p.with_suffix(''))]+flags,check=True)
 result=subprocess.run([str(p.with_suffix(''))],check=True,capture_output=True,text=True)
 assert result.stderr.count('write-admission-fail ')==6
 assert result.stderr.count('stage=unit-gate ino=42 size=4096')==2
 for entry in ('write','write_buf'):
  for stage in ('report','buffer'):
   assert f'entry={entry} stage={stage} ino=42 size=4096' in result.stderr
print('write admission attribution: both production wrappers preserve refusal, no acceptance and credit release PASS')
