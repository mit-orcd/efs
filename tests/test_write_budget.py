#!/usr/bin/env python3
"""The production data entry points (FUSE write and write_buf, the flush+REPORT
and the pressure flush) set no total of their own (K171, D64): they keep a
caller's deadline, run in a wait scope that ends only where that deadline does,
and a write() without O_NONBLOCK never answers EAGAIN."""
from pathlib import Path
import re,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('efs_fuse')
def fn(name):
 m=re.search(r'^(?:static )?int '+name+r'\([^;]+?\)\n\{',s,re.M)
 return s[m.start():s.index('\n}',m.end())+2]
# K236 C1: both write entry points end a shared-mode write through the one function that discards a failed call's
# bytes; a mounted test reaches only the entry libfuse picks.
for name, size in (('efs_fuse_write', 'size'), ('efs_fuse_write_buf', 'buf ? fuse_buf_size(buf) : 0')):
 body=fn(name)
 assert 'int staged = rc == 0 && use.shared, listed = staged ? efs_dcache_shared_write_begin(ino) : -1;' in body, name
 assert re.search(r'if \(staged\)\n\s+rc = shared_write_finish\(ino, fi, offset, '+re.escape(size)+r', rc, shared_cookie,\s+&failed_shared_report\);\n\s+efs_dcache_shared_write_end\(listed\);', body), name
 assert 'shared_write_publish' not in body, name
 # the full call table refuses the call before a byte is staged (R1)
 assert "efs_dcache_shared_write_begin(ino) : -1;\n    if (staged && listed < 0) /* K236: no cell of the call table came free: nothing is staged */\n        staged = 0, rc = -EIO;\n" in body, name
 # one shared write of a file at a time: taken before the refresh, given back after the discard
 lock='rc = efs_rc_to_errno(efs_delegation_write_begin(&use));'
 assert body.index(lock) < body.index('rc = shared_write_refresh(') < body.index('rc = shared_write_finish(') < body.index('efs_dcache_shared_write_end(listed);\n    efs_delegation_write_end(&use);'), name
finish=fn('shared_write_finish')
assert 'rc = shared_write_publish(ino, rc, cookie, unknown);' in finish and 'efs_dcache_take_back(ino, ' in finish
# K236: a shared O_APPEND call settles its own reservation: kept on success, abandoned and discarded when it returned -1
assert finish.index('if (fi && (fi->flags & O_APPEND)) {') < finish.index('append_shared_end(rc > 0, &off, &len)') < finish.index('} else if (rc < 0 && cs && size && offset >= 0)')
for name in ('efs_fuse_write', 'efs_fuse_write_buf'):
 body=fn(name)
 assert body.index('if (staged && fi && (fi->flags & O_APPEND))\n        append_shared_begin();') < body.index('rc = shared_write_finish('), name
refresh=fn('shared_write_refresh')
assert refresh.index('efs_dcache_taken_back_pending(ino, first, end)') < refresh.index('efs_append_flush_report("shared-entry", ino)') < refresh.index('efs_dcache_drop_if_clean(ino, ci)')
flags=['-D_GNU_SOURCE','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(root/'src/client/progress.c'),'-pthread']
sole_writer = r'''
#include "efs_fuse/delegation.h"

/* The existing workload has one writer. Exercise the entry and leave
 * around its original write, including failures before any bytes move. */
static int active_delegation;
int efs_delegation_enter(struct fuse_file_info *fi, struct efs_delegation_use *use)
{
    (void)fi;
    assert(!use->shared && !active_delegation);
    active_delegation = 1;
    return EFS_OK;
}
void efs_delegation_leave(struct efs_delegation_use *use)
{
    assert(!use->shared && active_delegation);
    active_delegation = 0;
}
void efs_delegation_flush_unknown(struct fuse_file_info *fi,uint64_t cookie)
{
    (void)fi; (void)cookie; assert(0 && "sole writer captured a shared error");
}
static int shared_write_finish(efs_ino_t ino,struct fuse_file_info *fi,off_t off,size_t size,int rc,uint64_t cookie,int *unknown)
{
    (void)ino; (void)fi; (void)off; (void)size; (void)rc; (void)cookie; (void)unknown;
    assert(0 && "sole writer finished a shared write"); return EFS_ERR_IO;
}
int efs_dcache_shared_write_begin(efs_ino_t ino) { (void)ino; assert(0 && "sole writer listed a shared write"); return -1; }
void append_shared_begin(void) { assert(0 && "sole writer kept a shared append"); }
int efs_delegation_write_begin(struct efs_delegation_use *use) { (void)use; return 0; }
void efs_delegation_write_end(struct efs_delegation_use *use) { (void)use; }
void efs_dcache_shared_write_end(int cell) { assert(cell < 0); }
static int shared_write_refresh(efs_ino_t ino, struct fuse_file_info *fi, off_t off, size_t size, uint64_t *cookie)
{
    (void)ino; (void)fi; (void)off; (void)size; (void)cookie;
    assert(0 && "sole writer entered shared refresh");
    return EFS_ERR_IO;
}
int efs_append_flush_report(const char *, efs_ino_t);
static int efs_rc_to_errno(int rc) { assert(rc == EFS_OK); return 0; }
'''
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
struct efs_wb_description {int unused;};static struct efs_wb_description wbd;static uint64_t cursor;
struct efs_file_handle {struct efs_wb_description *errors;};static struct efs_file_handle fh={&wbd};
static struct efs_file_handle *efs_file_handle(const struct fuse_file_info *fi) {(void)fi;return &fh;}
static uint64_t efs_wb_description_cursor(struct efs_wb_description *d) {(void)d;return cursor;}
static void efs_wb_description_rearm(struct efs_wb_description *d,uint64_t c) {(void)d;if(c<cursor)cursor=c;}
static int fuse_fsync_run(int ino,int data,struct fuse_file_info *fi,const char *caller) {cursor++;/* efs_file_sync_error reads the description's error: its cursor moves */(void)ino;(void)fi;assert(!strcmp(caller,"o_sync")&&deadline==seen&&scoped());sync_calls++;sync_data=data;return sync_result;}
static size_t fuse_buf_size(struct fuse_bufvec *b) {(void)b;return 4096;}
static uint64_t stats_now_ms(void) {return now;}
static uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
static __attribute__((unused)) void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
static int efs_client_rpc_past_deadline(void) {return deadline&&now>=deadline;}
/* K176: nothing is refused as full here (test_k170_open_flush.py covers that). */
static uint64_t efs_client_put_refused(void) {return 0;}
static int efs_client_put_cluster_full(void) {return 0;}
static int efs_client_put_full_since(uint64_t mark) {(void)mark;return 0;}
static int efs_client_session_fenced(void) {return 0;}
static int efs_fuse_write_run(const char *p,const char *b,size_t n,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)n;(void)o;(void)f;assert(scoped());seen=deadline;calls++;return write_result;}
static int efs_fuse_write_buf_run(const char *p,struct fuse_bufvec *b,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)o;(void)f;assert(scoped());seen=deadline;calls++;return write_result;}
/* Outside a FUSE request: the interrupt cases are below. */
static __attribute__((unused)) void fuse_interrupt_watch(void) {}
static __attribute__((unused)) int fuse_interrupt_end(int rc) {return rc;}
typedef uint64_t fuse_ino_t;
#define fills_chunk(n) ((void)(n),0)
void efs_delegation_more_coming(struct fuse_file_info *fi) {(void)fi;}
'''+sole_writer+r'''
static int removal_result,removals;
static int fuse_kill_write_privileges(fuse_ino_t i,struct fuse_file_info *f,size_t n,off_t o) {(void)i;(void)f;(void)n;(void)o;assert(scoped());removals++;return removal_result;}
'''+fn('fuse_write_admission_error')+fn('efs_fuse_sync_write_result')+fn('fuse_write_errno')+fn('fuse_write_remove_privileges')+fn('efs_fuse_write')+fn('efs_fuse_write_buf')+r'''
#define FUSE_PRESSURE_CONTENDED 1
static struct efs_qlock stripe;
static struct efs_qlock *append_mu(uint64_t ino) {(void)ino;return &stripe;}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ({struct efs_qlock *q_=append_mu(i);if(w)efs_buf_pressure_watch(q_,1);int r_=efs_qlock_trylock(q_,i,op);if(!r_&&(w))efs_buf_pressure_watch(q_,0);r_;})
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static void efs_buf_pressure_watch(struct efs_qlock *m,int on) {(void)m;(void)on;}
static void efs_buf_pressure_unlock(struct efs_qlock *m) {efs_qlock_unlock(m);}
static int pressure_flush_locked(uint64_t ino) {(void)ino;assert(scoped());seen=deadline;return 7;}
static int efs_append_flush_report_run(struct fuse_file_info *fi,uint64_t ino,uint64_t prev,uint64_t started) {
 (void)fi;(void)ino;(void)prev;(void)started;assert(scoped());seen=deadline;return 8;}
struct efs_buf_pressure_waiter {int registered;};
static void efs_buf_pressure_end(void *w) {(void)w;}
static int put_win_own_scope(int on){(void)on;return 0;} static void put_win_own_restore(void *w){(void)w;} /* K171 rule B: test_k170_open_flush.py */
static int append_flush_room_run(const char *c,uint64_t ino,uint64_t prev,struct efs_buf_pressure_waiter *w) {(void)c;(void)w;return efs_append_flush_report_run(NULL,ino,prev,stats_now_ms());}
'''+fn('efs_append_flush_report')+fn('fuse_pressure_flush')+r'''
static int flush_report(void) {return efs_append_flush_report("test",42);}
static int pressure(void) {return fuse_pressure_flush(42);}
static void flushes(void) {
 int (*entry[2])(void)={flush_report,pressure};
 for(int i=0;i<2;i++) {
  deadline=0;seen=1;assert(entry[i]()==8-i&&!seen&&!deadline&&!efs_wait_current()); /* no total of its own */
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
 seen=1;assert(efs_fuse_write(0,NULL,1,0,NULL)==-EIO&&!seen&&!deadline);
 deadline=1100;assert(efs_fuse_write_buf(0,NULL,0,NULL)==-EIO&&seen==1100&&deadline==1100);
 seen=1;assert(efs_fuse_write(0,NULL,1,0,NULL)==-EIO&&seen==1100&&deadline==1100);
 /* D64: what the run could not do in time or room is EIO, and EAGAIN only with O_NONBLOCK; no other errno moves. */
 deadline=0;struct fuse_file_info nb={.flags=O_NONBLOCK};
 write_result=-EAGAIN;assert(efs_fuse_write(0,NULL,1,0,NULL)==-EIO&&efs_fuse_write_buf(0,NULL,0,NULL)==-EIO);
 assert(efs_fuse_write(0,NULL,1,0,&nb)==-EAGAIN&&efs_fuse_write_buf(0,NULL,0,&nb)==-EAGAIN);
 write_result=-ENOSPC;assert(efs_fuse_write(0,NULL,1,0,NULL)==-ENOSPC);
 /* A caller's deadline already past: the same two answers, and nothing runs. */
 deadline=1000;calls=0;assert(efs_fuse_write(0,NULL,1,0,NULL)==-EIO&&efs_fuse_write_buf(0,NULL,0,NULL)==-EIO);
 assert(efs_fuse_write(0,NULL,1,0,&nb)==-EAGAIN&&efs_fuse_write_buf(0,NULL,0,&nb)==-EAGAIN&&deadline==1000&&!calls);
 /* The privilege removal runs first, in the scope: refused, nothing runs, and EBUSY is no answer of write(). */
 deadline=0;calls=0;removals=0;removal_result=-EBUSY;assert(efs_fuse_write(0,NULL,1,0,NULL)==-EIO&&efs_fuse_write_buf(0,NULL,0,NULL)==-EIO);
 assert(efs_fuse_write(0,NULL,1,0,&nb)==-EAGAIN&&efs_fuse_write_buf(0,NULL,0,&nb)==-EAGAIN&&removals==4&&!calls);
 removal_result=0;
 deadline=0;write_result=4096;struct fuse_file_info fi={0};
 assert(efs_fuse_write(0,NULL,4096,0,&fi)==4096 && !sync_calls && !deadline);
 fi.flags=O_DSYNC;
 assert(efs_fuse_write(0,NULL,4096,0,&fi)==4096 && sync_calls==1 && sync_data && !deadline);
 fi.flags=O_SYNC|O_APPEND;
 assert(efs_fuse_write_buf(0,NULL,0,&fi)==4096 && sync_calls==2 && !sync_data && !deadline);
 sync_result=-EIO;
  /* D53: the bytes are stored whatever the sync did: the count, never an error behind stored bytes */
 cursor=5; assert(efs_fuse_write(0,NULL,4096,0,&fi)==4096 && sync_calls==3 && !deadline);
 /* ...and the description's one-time error stays for the next fsync()/close(): the cursor is where it was */
 assert(cursor==5);
 sync_result=0;cursor=5;assert(efs_fuse_write(0,NULL,4096,0,&fi)==4096 && cursor==6);sync_result=-EIO;sync_calls--;
 sync_result=0;write_result=-ENOSPC;
 assert(efs_fuse_write_buf(0,NULL,0,&fi)==-ENOSPC && sync_calls==3);
 write_result=0;
 assert(efs_fuse_write(0,NULL,0,0,&fi)==0 && sync_calls==3);
 assert(!efs_wait_current());
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-write-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror',str(p),'-o',str(p.with_suffix(''))]+flags,check=True)
 result=subprocess.run([str(p.with_suffix(''))],capture_output=True,text=True)
 assert result.returncode==0,result.stderr
 assert result.stderr.count('write-admission-fail ')==4
 assert 'entry=write stage=entry-deadline ino=42 size=1' in result.stderr
 assert 'entry=write_buf stage=entry-deadline ino=42 size=0' in result.stderr
 assert result.stderr.count('rc=-'+str(__import__('errno').EAGAIN))==4 # the line names the refusal, not the errno answered
print('data call budgets and wait scopes: all four entries, nested restoration, synchronous publication/failure and expired refusal PASS')

# Exercise the actual admission wrappers as well as the public deadline scopes.
admit_code = code[:code.index('static int efs_fuse_write_run(')]
admit_code = admit_code.replace('struct fuse_file_info {int flags;}', 'struct fuse_file_info {int flags; uint64_t fh;}')
# K172: here the store refuses as the case says.
for name, body in (('uint64_t efs_client_put_refused(void)', '{return refusals;}'),
                   ('int efs_client_put_cluster_full(void)', '{return final_full;}'),
                   ('int efs_client_put_full_since(uint64_t mark)', '{return refusals!=mark;}'),
                   ('int efs_client_session_fenced(void)', '{return fenced;}')):
    admit_code, n = re.subn(r'^static ' + re.escape(name) + r' \{.*$', lambda _: 'static ' + name + ' ' + body, admit_code, flags=re.M)
    assert n == 1, name
admit_code = admit_code.replace('/* K176: nothing is refused', 'static uint64_t refusals;static int final_full,fenced;\n/* K176: nothing is refused')
admit_code += r'''
static int report_rc,buffer_rc,report_released,buffer_released,stored;
static int fuse_validate_write_extent(off_t o,size_t n) {(void)o;(void)n;return 0;}
static int virt_kind(uint64_t i) {(void)i;return 0;}
static int fuse_odirect_unaligned(struct fuse_file_info *f,off_t o,size_t n) {(void)f;(void)o;(void)n;return 0;}
static int efs_wb_inode_stalled(uint64_t i) {(void)i;return 0;}
static uint64_t fuse_chunk_size(void) {return 65536;}
static int efs_client_report_admit(uint64_t n) {assert(n>0);return report_rc;}
static int fuse_stat_errno(int rc) {return rc;}
struct efs_buf_pressure_waiter {int registered;};
static void efs_buf_pressure_end(void *w) {(void)w;}
static void efs_client_put_full_asked(void) {}
static int run_passes,late_pass; /* the admission that runs out of time, 0 none */
static int fuse_write_admit_run(size_t n,struct efs_buf_pressure_waiter *w) {(void)w;assert(n);return ++run_passes==late_pass?-EAGAIN:buffer_rc;}
static void efs_client_report_unreserve(void) {report_released++;}
static void efs_buf_unreserve(void) {buffer_released++;}
/* A pass a unit gate refuses, `gated` times; the real wait struct, a stubbed wait. */
#define FUSE_UNIT_GATED INT_MIN
static int gated,gate_rc,gate_waits,refuse_in_pass; /* the store refuses during a gated pass */
static int efs_fuse_write_admitted(const char *p,const char *b,size_t n,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)o;(void)f;if(gated){gated--;if(refuse_in_pass){refusals++;refuse_in_pass=0;}return FUSE_UNIT_GATED;}stored++;return (int)n;}
static int efs_fuse_write_buf_admitted(const char *p,struct fuse_bufvec *b,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)o;(void)f;if(gated){gated--;if(refuse_in_pass){refusals++;refuse_in_pass=0;}return FUSE_UNIT_GATED;}stored++;return 4096;}
static struct efs_wait *gate_wait;
static unsigned gate_ends;
static void efs_client_unit_gate_end(struct efs_wait *w) {gate_ends++;if(w->since_ms)efs_wait_end(w,NULL);}
static int efs_client_unit_gate_wait(uint64_t i,uint64_t o,uint64_t n,struct efs_wait *w) {
 assert(i==42&&!o&&n==4096);
 /* Nothing is held across the wait. */
 assert(report_released==buffer_released&&report_released==gate_waits+1);
 assert(!gate_wait||gate_wait==w);gate_wait=w;
 if(!w->since_ms)efs_wait_begin(w);
 gate_waits++;return gate_rc;
}
'''+fn('fuse_write_admission_error')+fn('fuse_write_full')+fn('fuse_write_admit')+fn('fuse_unit_gate_wait')+fn('efs_fuse_write_pass')+fn('efs_fuse_write_run')+fn('efs_fuse_write_buf_pass')+fn('efs_fuse_write_buf_run')+r'''
/* K172: one write whose first pass is gated; refused before the call in every case, which never counts. */
static int gated_write(const char *name,int mode,int refuse,int final,int fence,int wait_rc,int late) {
 struct fuse_file_info fi={.fh=42};struct fuse_bufvec buf={0};
 report_released=buffer_released=stored=gate_waits=run_passes=0;gate_wait=0;gated=1;
 refusals++;refuse_in_pass=refuse;final_full=final;fenced=fence;gate_rc=wait_rc;late_pass=late;
 fprintf(stderr,"case %s %d\n",name,mode);
 int rc=mode?efs_fuse_write_buf_run(NULL,&buf,0,&fi):efs_fuse_write_run(NULL,NULL,4096,0,&fi);
 assert(!stored&&gate_waits==1&&buffer_released==1&&report_released==(late?2:1));
 return rc;
}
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
  report_released=buffer_released=stored=gate_waits=0;gate_wait=0;gated=2;gate_rc=EFS_OK;gate_ends=0;
  rc=mode?efs_fuse_write_buf_run(NULL,&buf,0,&fi):efs_fuse_write_run(NULL,NULL,4096,0,&fi);
  assert(rc==4096&&gate_waits==2&&report_released==3&&buffer_released==3&&stored==1&&gate_ends==1);
  /* The wait gives up: the write is refused, nothing accepted. */
  report_released=buffer_released=stored=gate_waits=0;gate_wait=0;gated=1;gate_rc=EFS_ERR_BUSY;
  rc=mode?efs_fuse_write_buf_run(NULL,&buf,0,&fi):efs_fuse_write_run(NULL,NULL,4096,0,&fi);
  assert(rc==-EAGAIN&&gate_waits==1&&report_released==1&&buffer_released==1&&!stored);
 }
 for(int mode=0;mode<2;mode++) {
  /* The gate wait fails: ENOSPC for a refusal during the call or a final verdict; not for a fenced session. */
  assert(gated_write("B1",mode,1,0,0,EFS_ERR_BUSY,0)==-ENOSPC);
  assert(gated_write("B2",mode,0,0,0,EFS_ERR_BUSY,0)==-EAGAIN);
  assert(gated_write("B3",mode,0,1,0,EFS_ERR_BUSY,0)==-ENOSPC);
  assert(gated_write("B4",mode,1,1,1,EFS_ERR_BUSY,0)==-EAGAIN);
  /* Refused during the first pass only; the wait succeeds and the second pass runs out of time. */
  assert(gated_write("B5",mode,1,0,0,EFS_OK,2)==-ENOSPC);
  assert(gated_write("B5n",mode,0,0,0,EFS_OK,2)==-EAGAIN);
 }
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-write-admission-') as d:
 p=Path(d)/'t.c';p.write_text(admit_code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-Wno-unused-variable',str(p),'-o',str(p.with_suffix(''))]+flags,check=True)
 result=subprocess.run([str(p.with_suffix(''))],capture_output=True,text=True)
 assert result.returncode==0,result.stderr
 plain,*cases=result.stderr.split('case ')
 assert plain.count('write-admission-fail ')==6
 assert plain.count('stage=unit-gate ino=42 size=4096')==2
 # ENOSPC prints no admission line; EAGAIN names its stage.
 lines={'B1':[],'B2':['unit-gate'],'B3':[],'B4':['unit-gate'],'B5':[],'B5n':['buffer']}
 assert len(cases)==2*len(lines)
 for case in cases:
  assert re.findall(r'write-admission-fail .*?stage=(\S+)',case)==lines[case.split()[0]],case
 for entry in ('write','write_buf'):
  for stage in ('report','buffer'):
   assert f'entry={entry} stage={stage} ino=42 size=4096' in result.stderr
print('write admission attribution: both production wrappers preserve refusal, no acceptance and credit release PASS')

# K171 step 2: a pending SIGKILL, and nothing else, ends the waits of write(), write_buf() and fsync().
def maybe(name):
    m = re.search(r'^(?:static )?(?:int|void) ' + name + r'\([^;]+?\)\n\{', s, re.M)
    return s[m.start():s.index('\n}', m.end()) + 2] if m else ''
parser = maybe('status_sigkill_pending')
kill_code = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <sys/types.h>
#include <errno.h>
#include <assert.h>
#include <signal.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <pthread.h>
#include "progress.h"
struct fuse_file_info {int flags;};struct fuse_bufvec {int unused;};
typedef uint64_t fuse_ino_t;
#define fills_chunk(n) ((void)(n),0)
void efs_delegation_more_coming(struct fuse_file_info *fi) {(void)fi;}
'''+sole_writer+r'''
int efs_append_flush_report(const char *why, efs_ino_t ino)
{
    (void)why; (void)ino;
    assert(0 && "sole writer attempted a shared publication");
    return EFS_ERR_IO;
}
typedef struct fake_req *fuse_req_t;
struct fuse_ctx {pid_t pid;};
typedef void (*fuse_interrupt_func_t)(fuse_req_t,void *);
static __thread fuse_req_t t_req;
static struct fake_req {struct fuse_ctx ctx;fuse_interrupt_func_t func;void *data;int interrupted,sets,clears;} req={.ctx={4242}};
static const struct fuse_ctx *fuse_req_ctx(fuse_req_t r) {return &r->ctx;}
/* As libfuse: registering on a request already interrupted calls at once. */
static void fuse_req_interrupt_func(fuse_req_t r,fuse_interrupt_func_t func,void *data) {
 r->func=func;r->data=data;if(func){r->sets++;if(r->interrupted)func(r,data);}else r->clears++;}
static void interrupt_now(void) {req.interrupted=1;if(req.func)req.func(&req,req.data);}
static const char *status;static int opens;
static FILE *status_fopen(const char *path,const char *mode) {
 assert(!strcmp(path,"/proc/4242/status")&&mode[0]=='r');opens++;
 if(!status){errno=ENOENT;return NULL;}
 return fmemopen((void *)status,strlen(status),"r");}
static uint64_t deadline;
uint64_t efs_net_deadline_ms(void) {return deadline;} /* progress.c */
static uint64_t stats_now_ms(void) {return 1000;}
static uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
static int efs_client_rpc_past_deadline(void) {return 0;}
static int efs_dcache_trace_on(void) {return 0;}
static uint64_t efs_file_ino(struct fuse_file_info *fi,int unused) {(void)fi;(void)unused;return 42;}
static size_t fuse_buf_size(struct fuse_bufvec *b) {(void)b;return 4096;}
static int fuse_write_admission_error(const char *e,const char *st,int rc,size_t n,off_t o,const struct fuse_file_info *f) {(void)e;(void)st;(void)n;(void)o;(void)f;return rc;}
/* The call under test: the interrupt arrives while it runs, then it answers `result`. */
static int arrive,result,saw_cancel,runs,sync_result,sync_arrive,sync_saw;
static const char *later;static int saw_before; /* what the status says by the call's next look */
static int at_once; /* cancelled by the callback itself: it alone can wake a sleep */
static int body(void) {runs++;if(arrive){interrupt_now();at_once=efs_wait_current()->rec->cancelled;}if(later){saw_before=efs_wait_cancelled();status=later;}saw_cancel=efs_wait_cancelled();return result;}
/* The attribute read before a non-root write(): a wait of the call, as the RPC's attempts are. */
static int ask_arrive,asks;
static int fuse_kill_write_privileges(fuse_ino_t i,struct fuse_file_info *f,size_t n,off_t o) {
 (void)i;(void)f;(void)n;(void)o;assert(!runs);asks++;
 struct efs_wait w;efs_wait_begin(&w);
 if(ask_arrive){interrupt_now();at_once=efs_wait_current()->rec->cancelled;}
 int over=ask_arrive&&efs_wait_over(&w);efs_wait_end(&w,NULL);return over?-EBUSY:0;}
static int efs_fuse_write_run(const char *p,const char *b,size_t n,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)n;(void)o;(void)f;return body();}
static int efs_fuse_write_buf_run(const char *p,struct fuse_bufvec *b,off_t o,struct fuse_file_info *f) {(void)p;(void)b;(void)o;(void)f;return body();}
static struct efs_progress *rec_seen[2];static int phases;
struct efs_wb_description {int unused;};static struct efs_wb_description wbd2;
struct efs_file_handle {struct efs_wb_description *errors;};static struct efs_file_handle fh2={&wbd2};
uint64_t efs_delegation_flush_begin(struct fuse_file_info *fi){(void)fi;return 0;}
static struct efs_file_handle *efs_file_handle(const struct fuse_file_info *fi) {(void)fi;return &fh2;}
static uint64_t efs_wb_description_cursor(struct efs_wb_description *d) {(void)d;return 0;}
static void efs_wb_description_rearm(struct efs_wb_description *d,uint64_t c) {(void)d;(void)c;}
static int fuse_fsync_run(fuse_ino_t ino,int data,struct fuse_file_info *fi,const char *caller) {
 (void)ino;(void)data;(void)fi;(void)caller;if(sync_arrive){interrupt_now();at_once=efs_wait_current()->rec->cancelled;}if(later){saw_before=efs_wait_cancelled();status=later;}sync_saw=efs_wait_cancelled();
 /* Both phases' own scopes report into the call's record, so one cancel covers them. */
 for(int i=0;i<2;i++){struct efs_wait_scope x;efs_wait_scope_enter(&x,0);rec_seen[i]=efs_wait_record();efs_wait_scope_leave(&x);}
 phases++;return sync_result;}
''' + parser + maybe('sigkill_pending').replace('fopen(', 'status_fopen(') + \
    maybe('fuse_call_interrupted').replace('fopen(', 'status_fopen(') + maybe('fuse_interrupt_watch') + maybe('fuse_interrupt_end') + \
    fn('efs_fuse_sync_write_result') + fn('fuse_write_errno') + fn('fuse_write_remove_privileges') + fn('efs_fuse_write') + fn('efs_fuse_write_buf') + fn('efs_fuse_fsync_ino') + r'''
#define KILL_PENDING "Name:\tcp\nSigPnd:\t0000000000000100\nShdPnd:\t0000000000000000\n"
static void reset(const char *text) {
 req.func=NULL;req.interrupted=req.sets=req.clears=0;later=NULL;saw_before=at_once=0;ask_arrive=asks=0;status=text;opens=runs=arrive=sync_arrive=saw_cancel=sync_saw=phases=0;sync_result=0;result=-EIO;t_req=&req;}
static int call(int entry,struct fuse_file_info *fi) {
 struct fuse_bufvec buf={0};
 int rc=entry==0?efs_fuse_write(0,NULL,4096,0,fi):entry==1?efs_fuse_write_buf(0,&buf,0,fi):efs_fuse_fsync_ino(42,0,fi);
 assert(!efs_wait_current()&&!deadline);return rc;}
int main(void) {
 struct fuse_file_info fi={0},sync={.flags=O_SYNC};
 for(int entry=0;entry<3;entry++) {
  int *at=entry==2?&sync_arrive:&arrive,*saw=entry==2?&sync_saw:&saw_cancel;
  int *res=entry==2?&sync_result:&result;
  /* Killed while it runs: its waits are cancelled and a failure is EINTR. */
  reset(KILL_PENDING);*at=1;*res=-EIO;assert(call(entry,&fi)==-EINTR&&*saw&&opens==1&&req.sets==1&&req.clears==1&&!req.func);
  assert(at_once);
  /* Interrupted before it registered: the same, from inside the registration. */
  reset(KILL_PENDING);req.interrupted=1;*res=-EAGAIN;assert(call(entry,&fi)==-EINTR&&*saw&&opens==1);
  /* What was accepted stays accepted. */
  reset(KILL_PENDING);*at=1;*res=entry==2?0:4096;assert(call(entry,&fi)==(entry==2?0:4096)&&*saw);
  /* An ordinary signal, a SIGKILL pending only for the process, no such line, no such file: nothing changes. */
  const char *no[]={"SigPnd:\t0000000000000200\n","SigPnd:\t0000000000000000\nShdPnd:\t0000000000000100\n","Name:\tcp\n",NULL};
  for(int i=0;i<4;i++){reset(no[i]);*at=1;*res=-EIO;assert(call(entry,&fi)==-EIO&&!*saw&&opens>1&&req.clears==1);}
  /* The ordinary signal alone: the call returns its own count. */
  reset(no[0]);*at=1;*res=entry==2?0:4096;assert(call(entry,&fi)==(entry==2?0:4096)&&!*saw);
  /* An ordinary signal, then SIGKILL: no second interrupt comes, and the next look reads it. */
  reset(no[0]);*at=1;later=KILL_PENDING;*res=-EIO;assert(call(entry,&fi)==-EINTR&&!at_once&&!saw_before&&*saw&&req.sets==1);
  /* Nobody interrupted: the file is not read. */
  reset(KILL_PENDING);*res=-EIO;assert(call(entry,&fi)==-EIO&&!opens&&req.sets==1&&req.clears==1);
  /* No request (not a FUSE call): nothing is registered. */
  reset(KILL_PENDING);t_req=NULL;*res=-EIO;assert(call(entry,&fi)==-EIO&&!req.sets&&!req.clears);
 }
 /* Killed during the attribute read: the write() ends there, EINTR, and takes no byte. */
 for(int entry=0;entry<2;entry++) {
  reset(KILL_PENDING);ask_arrive=1;result=4096;assert(call(entry,&fi)==-EINTR&&asks==1&&!runs&&at_once&&req.sets==1&&req.clears==1);
  /* An ordinary signal there changes nothing. */
  reset("SigPnd:\t0000000000000200\n");ask_arrive=1;result=4096;assert(call(entry,&fi)==4096&&asks==1&&runs==1);
 }
 /* fsync(): one record for the flush and the proof. */
 reset(KILL_PENDING);assert(!call(2,&fi)&&phases==1&&rec_seen[0]&&rec_seen[0]==rec_seen[1]);
 /* O_SYNC write(): data accepted, the kill arrives in its fsync, which fails. */
 reset(KILL_PENDING);result=4096;sync_result=-EIO;sync_arrive=1;assert(call(0,&sync)==4096&&sync_saw&&req.sets==1&&req.clears==1);
#ifdef HAVE_PARSER
 /* The mask is hexadecimal and SIGKILL is its ninth bit; a long line before it does not hide it. */
 static char longer[2000]="Groups:\t";for(int i=0;i<150;i++)strcat(longer,"65534 ");strcat(longer,"\nSigPnd:\tfffffffffffffeff\n");
 const struct {const char *text;int pending;} mask[]={{"SigPnd:\t0000000000000100\n",1},{"SigPnd:\tffffffffffffffff\n",1},
  {"SigPnd:\t0000000000000080\n",0},{"SigPnd:\t0000000000000200\n",0},{"SigPnd:\t1000000000000000\n",0},{longer,0},{"SigPnd:\n",0}};
 for(unsigned i=0;i<sizeof(mask)/sizeof(mask[0]);i++){FILE *f=fmemopen((void *)mask[i].text,strlen(mask[i].text),"r");assert(f&&status_sigkill_pending(f)==mask[i].pending);fclose(f);}
 strcpy(strstr(longer,"SigPnd:"),"SigPnd:\t0000000000000100\n");
 {FILE *f=fmemopen(longer,strlen(longer),"r");assert(f&&status_sigkill_pending(f)==1);fclose(f);}
#endif
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-write-interrupt-') as d:
 p=Path(d)/'t.c';p.write_text(kill_code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-Wno-unused-variable']+(['-DHAVE_PARSER'] if parser else [])+[str(p),'-o',str(p.with_suffix(''))]+flags,check=True)
 result=subprocess.run([str(p.with_suffix(''))],capture_output=True,text=True)
 assert result.returncode==0,result.stderr
print('interrupt: only a pending SIGKILL cancels write, write_buf and fsync; a failure then answers EINTR PASS')
