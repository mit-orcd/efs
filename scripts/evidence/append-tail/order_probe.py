#!/usr/bin/env python3
"""Source-based counterexamples to moving current unit admission before reserve.
PASS verifies counterexamples, not an append fix. No RPC or storage is executed.
"""
from pathlib import Path
import os
import shlex
import subprocess
import tempfile

root = Path(__file__).resolve().parents[3]
s = (root / 'src/client/write.c').read_text()
a = s.index('#define UNIT_BUCKETS 256u')
b = s.index('static int unit_chunk_state', a)
block = s[a:b]
code = r'''
#include "client_internal.h"
#include <assert.h>
#include <pthread.h>
#include <stdlib.h>
#include <stdio.h>
#include <time.h>
#define CS 131072u
static uint32_t data_chunk_size(void){return CS;}
void efs_buf_pressure_progress(void){}
/* Deterministic expiry: proves the waiter sees a live unit without sleeping. */
uint64_t efs_net_deadline_ms(void){return 1;} /* progress.c */
struct unit_gate{struct unit_gate *next;efs_ino_t ino;int up;struct efs_watch watch;};
''' + block + r'''
static struct efs_unit_writer w;
#define BEGIN(i,o,n) efs_client_unit_begin(i,o,n,&w)
#define END(i,o,n) efs_client_unit_end(i,o,n,&w)
int main(void){
 /* A guessed offset says one chunk; the authoritative offset crosses two. */
 assert(BEGIN(1,0,2)==EFS_OK);
 assert(!unit_find(1,0));
 assert(BEGIN(1,CS-1,2)==EFS_OK);
 struct unit_ino *u=unit_find(1,0);
 assert(u && u->n==1 && u->span[0].lo==0 && u->span[0].hi==1);
 END(1,CS-1,2);
 puts("PASS counterexample: guessed one-chunk admission omits actual unit");

 /* An idle unpublished 64-chunk span. A guessed disjoint range admits;
  * the actual offset bridges it into 65 chunks and must drain. */
 assert(BEGIN(2,0,(uint64_t)EFS_PUB_UNIT_MAX*CS)==EFS_OK);
 END(2,0,(uint64_t)EFS_PUB_UNIT_MAX*CS);
 uint64_t guess=(uint64_t)(EFS_PUB_UNIT_MAX+10)*CS;
 assert(BEGIN(2,guess,2*CS)==EFS_OK);
 END(2,guess,2*CS);
 uint64_t actual=(uint64_t)(EFS_PUB_UNIT_MAX-1)*CS;
 assert(BEGIN(2,actual,2*CS)==EFS_ERR_AGAIN);
 puts("PASS counterexample: pre-reserve guess cannot exclude overlap drain");

 /* Starting a real unit before work which needs synchronous REPORT makes
  * its own live writer part of the wait set. Ending the unit removes it. */
 assert(BEGIN(3,0,2*CS)==EFS_OK);
 assert(unit_wait_idle(3)==EFS_ERR_BUSY);
 END(3,0,2*CS);
 assert(unit_wait_idle(3)==EFS_OK);
 puts("PASS counterexample: prestarted unit blocks its own idle wait");
 for(unsigned i=0;i<UNIT_BUCKETS;i++){
  struct unit_ino *p=g_units[i];
  while(p){struct unit_ino *next=p->next;free(p->span);free(p);p=next;}
 }
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-order-') as tmp:
    source = Path(tmp) / 'probe.c'
    source.write_text(code)
    binary = source.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                   ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread',
                    '-I'+str(root/'include'), '-I'+str(root/'src/client'), '-D_GNU_SOURCE', str(source),
                    str(root/'src/client/progress.c'), '-o', str(binary)] +
                   shlex.split(os.environ.get('EXTRA_CFLAGS', '')),
                   check=True, timeout=30)
    subprocess.run([str(binary)], check=True, timeout=5)
