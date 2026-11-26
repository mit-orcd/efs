#!/usr/bin/env python3
"""K171: the data a held unit still owes is flushed under the caller's deadline, not the REPORT's 8 s.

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
struct run { int rc, resolved; uint64_t takes; };
static struct run plan[4];
static uint64_t seen_deadline[4], seen_end[4], flush_deadline, flush_takes, wait_takes;
static int runs, flushes;
static uint64_t report_clock_ms(void){return now;}
uint64_t efs_client_rpc_resolve_budget_ms(void){return 8000;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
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
static int report_dirty_ino_run(efs_ino_t ino,int sync,uint64_t end,int *resolved){
 (void)ino;(void)sync;assert(runs<4);
 seen_deadline[runs]=deadline;seen_end[runs]=end;
 now+=plan[runs].takes;*resolved=plan[runs].resolved;return plan[runs++].rc;
}
''' + extract('report_dirty_ino_complete') + r'''
static void reset(uint64_t outer){
 memset(plan,0,sizeof(plan));runs=flushes=0;now=1000;deadline=outer;
 flush_takes=wait_takes=flush_deadline=0;
}
#define HELD (struct run){EFS_ERR_AGAIN,0,20}
#define DONE (struct run){EFS_OK,0,20}
#define PARTIAL(ms) (struct run){EFS_ERR_STALE,1,ms}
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
 /* K38/K45: recovery of a PARTIAL receipt renews nothing, also after a held round. */
 reset(31000);plan[0]=HELD;plan[1]=PARTIAL(9000);plan[2]=DONE;flush_takes=11000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==3 && flushes==1);
 assert(seen_deadline[2]==28020 && seen_end[2]==28020);
 /* A held unit found by the recovery run gets its own flush and REPORT bounds. */
 reset(31000);plan[0]=PARTIAL(9000);plan[1]=HELD;plan[2]=DONE;flush_takes=9000;
 assert(report_dirty_ino_complete(7,1,1)==EFS_OK && runs==3 && flush_deadline==31000);
 assert(seen_deadline[1]==17000 && seen_deadline[2]==27020 && seen_end[2]==31000);
 /* Pressure publication still leaves held units dirty. */
 reset(31000);plan[0]=HELD;
 assert(report_dirty_ino_complete(7,1,0)==EFS_OK && runs==1 && !flushes && deadline==31000);
 puts("K171 held unit: data under the caller's deadline, each new REPORT its own 8 s, receipt recovery unrenewed PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-held-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
