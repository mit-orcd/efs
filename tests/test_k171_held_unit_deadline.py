#!/usr/bin/env python3
"""K171: the data a held unit still owes is flushed under the caller's deadline, not the REPORT's 8 s; the
unit gate is raised for a scoped REPORT of one file and gone after the loop.

Runs the production report_dirty_ino_complete (src/client/write.c) against a fake clock: the REPORT run, the
unit wait and the flush are stubs that advance time and obey the thread deadline. K171_WRITE_SOURCE selects
another write.c (the devel control and the mutants, scripts/evidence/k171/held_unit_mutants.py)."""
from pathlib import Path
import os
import re
import shlex
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = Path(os.environ.get('K171_WRITE_SOURCE', root / 'src/client/write.c')).read_text()


def extract(name):
    m = re.search(r'^(?:static )?int ' + name + r'\([^;]+?\)\n\{', source, re.M)
    assert m, name
    return source[m.start():source.index('\n}', m.end()) + 2]


code = r'''
#include "efs/common.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static uint64_t now, deadline;
/* One entry per REPORT run: its answer, how long it takes, and the two deadlines it was given. */
struct run { int rc, resolved; uint64_t takes; int noprog; };
static struct run plan[4];
static uint64_t seen_deadline[4], seen_end[4], flush_deadline, flush_takes, wait_takes;
static int runs, flushes;
/* The unit gate as complete drives it (test_k171_unit_gate.py runs the real one). */
struct unit_gate { int up; };
static __thread struct unit_gate *t_unit_gate;
struct efs_progress{int unused;};static __thread struct efs_progress *t_bg_report;
static __thread __attribute__((unused)) uint32_t t_run_progress;
static __thread __attribute__((unused)) int t_shape_capped;
static uint32_t t_report_unsized;
static void report_refused_end(efs_ino_t ino, int rc, int foreground) { (void)ino; (void)rc; (void)foreground; } /* D86: the discard, not under test here */
static int raises, drops_up, shaping[4], gate_up[4];
static int cur_up, up_at_wait;
static __attribute__((unused)) void unit_gate_raise(struct unit_gate *g,uint64_t i){assert(i==7&&!g->up);g->up=1;cur_up=1;raises++;}
static __attribute__((unused)) void unit_gate_drop(struct unit_gate *g){drops_up+=g->up;g->up=0;cur_up=0;}
static uint64_t report_clock_ms(void){return now;}
/* The REPORT's wait of a wait scope, as complete sees it: begun by the run,
 * over B after that. */
#define B 30000u
struct efs_wait { uint64_t since_ms; };
static int scoped, ended;
static struct efs_wait *seen_wait[4];
static uint64_t seen_since[4];
static void *efs_wait_current(void){return scoped?&scoped:0;}
static uint64_t efs_wait_until(struct efs_wait *w,const void *s){assert(scoped&&!s&&w->since_ms);return w->since_ms+B;}
static void efs_wait_end(struct efs_wait *w,const void *s){assert(scoped&&w&&!s);ended++;}
static __attribute__((unused)) int own_wait_expired(struct efs_wait *w){return now>=efs_wait_until(w,0);}
uint64_t efs_client_rpc_resolve_budget_ms(void){return 8000;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_last_answer(uint32_t *n, uint32_t *s) { *n = 0; *s = 0; } /* K237 */
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){return deadline && now>=deadline;}
void efs_client_put_settle_kick(void){}
/* Takes its time unless the deadline cuts it. */
static int spend(uint64_t takes){
 if(deadline && now+takes>deadline){now=deadline;return EFS_ERR_BUSY;}
 now+=takes;return EFS_OK;
}
static int unit_wait_idle(efs_ino_t i){(void)i;return spend(wait_takes);}
int efs_dcache_flush_ino(efs_ino_t i){(void)i;flushes++;flush_deadline=deadline;return spend(flush_takes);}
int efs_dcache_flush_all(void){return efs_dcache_flush_ino(0);}
static int full_now, full_since, fenced;
static __attribute__((unused)) uint64_t efs_client_put_refused(void){return 5;}
static __attribute__((unused)) int efs_client_put_cluster_full(void){return full_now;}
static __attribute__((unused)) int efs_client_put_full_since(uint64_t mark){assert(mark==5);return full_since;}
static __attribute__((unused)) int efs_client_session_fenced(void){return fenced;}
static int no_progress;
/* K237: the held-unit round that applied nothing waits for a change; the change comes change_in ms into the wait
 * (0: it never comes, and the wait lasts to the caller's deadline). */
static uint64_t gen_now, change_in;
static int change_waits, change_slept;
static __attribute__((unused)) uint64_t unit_change_gen(void){return gen_now;}
static __attribute__((unused)) int unit_wait_change(uint64_t seen,struct efs_wait *w,int *slept){
 (void)w;*slept=0;change_waits++;up_at_wait=cur_up;
 if(gen_now!=seen)return EFS_OK;
 *slept=1;change_slept++;
 if(change_in){int rc=spend(change_in);if(rc==EFS_OK)gen_now++;return rc;}
 return spend(1ull<<40);
}
static int report_dirty_ino_run(efs_ino_t ino,int sync,uint64_t end,int *resolved,struct efs_wait *applied){
 (void)ino;(void)sync;assert(runs<4);t_run_progress=!(no_progress||plan[runs].noprog);
 seen_deadline[runs]=deadline;seen_end[runs]=end;
 seen_wait[runs]=applied;seen_since[runs]=applied?applied->since_ms:0;
 shaping[runs]=t_unit_gate!=0;gate_up[runs]=t_unit_gate&&t_unit_gate->up;
 if(applied && !applied->since_ms)applied->since_ms=now;
 now+=plan[runs].takes;*resolved=plan[runs].resolved;return plan[runs++].rc;
}
''' + extract('report_dirty_ino_complete') + r'''
static void reset(uint64_t outer){
 no_progress=0;memset(plan,0,sizeof(plan));runs=flushes=0;now=1000;deadline=outer;
 flush_takes=wait_takes=flush_deadline=0;scoped=ended=0;raises=drops_up=0;cur_up=0;up_at_wait=-1;change_in=0;change_waits=change_slept=0;
}
#define HELD (struct run){EFS_ERR_AGAIN,0,20,0}
#define DONE (struct run){EFS_OK,0,20,0}
#define IDLE (struct run){EFS_ERR_AGAIN,0,2,1} /* applied nothing: a few ms, as the sixteen rounds of K237 took */
#define PARTIAL(ms) (struct run){EFS_ERR_STALE,1,ms,0}
int main(void){
 /* close (30 s): the held unit's data takes 11 s. */
 reset(31000);plan[0]=HELD;plan[1]=DONE;flush_takes=11000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==2 && flushes==1);
 assert(flush_deadline==31000);                                   /* the caller's, not the REPORT's */
 assert(seen_deadline[0]==9000 && seen_end[0]==17000);
 assert(seen_deadline[1]==20020 && seen_end[1]==28020);           /* a new 8 s and allowance */
 assert(deadline==31000);
 /* The unit wait runs under the caller's deadline too, and both new bounds are clipped by it. */
 reset(31000);plan[0]=HELD;plan[1]=DONE;wait_takes=12000;flush_takes=13000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK);
 assert(seen_deadline[1]==31000 && seen_end[1]==31000);
 /* The caller's deadline still ends the call. */
 reset(31000);plan[0]=HELD;flush_takes=40000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_ERR_BUSY && runs==1 && now==31000 && deadline==31000);
 /* A caller with no deadline keeps the one 8 s: nothing else would end the wait. */
 reset(0);plan[0]=HELD;flush_takes=11000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_ERR_BUSY && runs==1 && now==9000 && deadline==0);
 reset(0);plan[0]=HELD;plan[1]=DONE;flush_takes=100;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && seen_deadline[1]==9000 && seen_end[1]==17000);
 /* K190 piece C: a whole-mount REPORT with no deadline (the unmount drain) gets 8 s for each REPORT. */
 reset(0);plan[0]=HELD;plan[1]=HELD;plan[2]=DONE;flush_takes=7000;
 assert(report_dirty_ino_complete(0,1,1)==EFS_OK && runs==3 && seen_deadline[1]==16020 && seen_deadline[2]==23040);
 /* K190 piece C (D64): a whole-mount round that applied nothing ends the attempt: no wait, no flush, no second REPORT. */
 reset(0);plan[0]=HELD;plan[1]=DONE;no_progress=1;flush_takes=100;
 assert(report_dirty_ino_complete(0,1,1)==EFS_ERR_BUSY && runs==1 && flushes==0);
 /* K237 (D64): rounds that applied nothing wait for a change, not for sixteen spins. Twice IDLE, the state moves
  * 300 ms into each wait: the caller waited, and returned 0. Before the fix: no wait, 16 rounds, BUSY. */
 reset(31000);plan[0]=IDLE;plan[1]=IDLE;plan[2]=DONE;change_in=300;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==3 && change_slept==2 && now>=1000+2*300);
 /* The unit gate is not up while the REPORT waits for a change (a write() at it would wait as long: EAGAIN to a blocking
  * write), and is up again for the run after it. */
 reset(31000);scoped=1;plan[0]=IDLE;plan[1]=DONE;change_in=300;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && change_slept==1 && up_at_wait==0 && raises==2 && gate_up[1] && !t_unit_gate);
 /* More idle rounds than the old cap of sixteen, each ended by a change: the count is not the bound. */
 reset(60000);change_in=50;for(int k=0;k<3;k++)plan[k]=IDLE;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK);
 /* A change that never comes: the caller's error only when its own budget ends, not after a few ms. */
 reset(31000);plan[0]=IDLE;plan[1]=DONE;
 assert(report_dirty_ino_complete(7,1,1)==EFS_ERR_BUSY && runs==1 && now==31000 && change_slept==1);
 /* A round that applied something does not wait. */
 reset(31000);plan[0]=HELD;plan[1]=HELD;plan[2]=DONE;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==3 && change_waits==0);
 /* K38/K45: recovery of a PARTIAL receipt renews nothing, also after a held round. */
 reset(31000);plan[0]=HELD;plan[1]=PARTIAL(9000);plan[2]=DONE;flush_takes=11000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==3 && flushes==1);
 assert(seen_deadline[2]==28020 && seen_end[2]==28020);
 /* A held unit found by the recovery run gets its own flush and REPORT bounds. */
 reset(31000);plan[0]=PARTIAL(9000);plan[1]=HELD;plan[2]=DONE;flush_takes=9000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==3 && flush_deadline==31000);
 assert(seen_deadline[1]==17000 && seen_deadline[2]==27020 && seen_end[2]==31000);
 /* K201: records still held when the caller's time is over are ENOSPC's on a full store, whether the cluster is
  * full now or a store was refused during this call, and stay EBUSY otherwise or once the session is fenced. */
 const struct { int now_, since_, fenced_, want; } full[] = {
  {0,0,0,EFS_ERR_BUSY},{1,0,0,EFS_ERR_QUOTA},{0,1,0,EFS_ERR_QUOTA},{1,1,1,EFS_ERR_BUSY}};
 for(int k=0;k<4;k++){
  reset(31000);plan[0]=(struct run){EFS_ERR_AGAIN,0,31000,0};
  full_now=full[k].now_;full_since=full[k].since_;fenced=full[k].fenced_;
  assert(report_dirty_ino_complete(7,1,1)==full[k].want && runs==1);
 }
 full_now=full_since=fenced=0;
 /* Pressure publication still leaves held units dirty. */
 reset(31000);plan[0]=HELD;
 assert(report_dirty_ino_complete(7,1,0)==EFS_OK && runs==1 && !flushes && deadline==31000);
 /* Wait scope: no 8 s on the thread; the runs get the caller's deadline and
  * one wait per publication. */
 reset(31000);scoped=1;plan[0]=HELD;plan[1]=DONE;flush_takes=11000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==2 && flush_deadline==31000 && deadline==31000);
 assert(seen_deadline[0]==31000 && seen_end[0]==31000 && seen_deadline[1]==31000 && seen_end[1]==31000);
 assert(seen_wait[0] && seen_wait[1]==seen_wait[0]);
 assert(!seen_since[0] && !seen_since[1] && ended==2);            /* the second begins its own */
 /* With no thread deadline nothing here sets one: the unit wait follows the
  * writers, and the flush has its own waits. */
 reset(0);scoped=1;plan[0]=HELD;plan[1]=DONE;flush_takes=40000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==2 && !flush_deadline && !seen_deadline[1] && !seen_since[1]);
 /* The gate: raised before the held-unit wait, kept for the shape of the next
  * run (which lifts it), and gone after the loop on every way out. The first
  * run has the gate to flag (K201), not yet raised. */
 reset(31000);scoped=1;plan[0]=HELD;plan[1]=HELD;plan[2]=DONE;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && raises==1 && shaping[0] && !gate_up[0] && gate_up[1] && gate_up[2] && drops_up==1 && !t_unit_gate);
 reset(31000);scoped=1;plan[0]=HELD;flush_takes=40000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_ERR_BUSY && raises==1 && drops_up==1);
 /* None for a whole-mount REPORT, a caller without a wait scope or a receipt
  * recovery. */
 reset(31000);scoped=1;plan[0]=HELD;plan[1]=DONE;
 assert(report_dirty_ino_complete(0,1,1)==EFS_OK && !raises && !gate_up[1]);
 reset(31000);plan[0]=HELD;plan[1]=DONE;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && !raises && !gate_up[1]);
 reset(31000);scoped=1;plan[0]=PARTIAL(20);plan[1]=DONE;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && !raises);
 /* A recovery shares the wait of the run whose receipt it resolved ... */
 reset(0);scoped=1;plan[0]=PARTIAL(9000);plan[1]=DONE;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==2 && seen_wait[1]==seen_wait[0] && seen_since[1]==1000);
 /* ... and is not sent once that wait is over: the verdict stays. */
 reset(0);scoped=1;plan[0]=PARTIAL(B);plan[1]=DONE;
 assert(report_dirty_ino_complete(7,1,1)==EFS_ERR_STALE && runs==1);
 /* A publication that waits for nobody has no wait. */
 reset(31000);scoped=1;plan[0]=DONE;
 assert(report_dirty_ino_complete(7,0,1)==EFS_OK && !seen_wait[0] && seen_deadline[0]==31000 && !ended);
 puts("K171 held unit: data under the caller's deadline, each new REPORT its own 8 s, receipt recovery unrenewed, in a wait scope its own wait instead PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-held-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
