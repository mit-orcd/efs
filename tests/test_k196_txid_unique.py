#!/usr/bin/env python3
"""K196: a member never issues one transaction id twice, even when two threads read the same nanosecond.

The production fill_txid, compiled with a clock that stands still (the hold point). Eight threads take ids at once; no
two may be equal, also after any change of bytes 8 and 9, which callers vary to pick a coordinator shard. The id keeps
the clock as its first word and the issuing node in its second (K148).
"""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc
source = csrc.module('raft_host')
begin = source.index('#define HOST_TXID_NODE ')
fill = source.index('static void fill_txid(', begin)
production = source[begin:source.index('\n}', fill) + 2]
code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define EFS_RAFT_MAX_PEERS 256
struct efs_txid {uint8_t bytes[16];};
struct efs_raft_host {uint32_t raft_id;uint64_t boot_id,salt;};
#define CLOCK_HELD 1790000000123456789ull
static uint64_t now_ns(void){return CLOCK_HELD;}
''' + production + r'''
enum {THREADS=8,EACH=20000};
static struct efs_raft_host host={.raft_id=3,.boot_id=7,.salt=0x1122334455667788ull};
static struct efs_txid ids[THREADS*EACH];
static void *take(void *arg){
 struct efs_txid *out=arg;
 for(int i=0;i<EACH;i++)fill_txid(&host,&out[i]);
 return NULL;
}
static int order(const void *a,const void *b){return memcmp(a,b,sizeof(struct efs_txid));}
int main(void){
 pthread_t t[THREADS];
 for(int i=0;i<THREADS;i++)assert(!pthread_create(&t[i],NULL,take,ids+i*EACH));
 for(int i=0;i<THREADS;i++)assert(!pthread_join(t[i],NULL));
 for(int i=0;i<THREADS*EACH;i++){
  uint64_t first,second;
  memcpy(&first,ids[i].bytes,8);memcpy(&second,ids[i].bytes+8,8);
  assert(first==CLOCK_HELD);
  assert(second&HOST_TXID_NODE);
  assert(((second>>48)&0xff)==3);
  ids[i].bytes[8]=ids[i].bytes[9]=0;
 }
 qsort(ids,THREADS*EACH,sizeof(ids[0]),order);
 unsigned same=0;
 for(int i=1;i<THREADS*EACH;i++)same+=!order(&ids[i-1],&ids[i]);
 if(same){fprintf(stderr,"K196 txid: %u of %d ids repeat an earlier one\n",same,THREADS*EACH);return 1;}
 printf("K196 txid: PASS (%d ids at one clock reading, all distinct)\n",THREADS*EACH);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k196-', dir=os.environ.get('TMPDIR')) as work:
    c, exe = Path(work) / 'txid.c', Path(work) / 'txid'
    c.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                   str(c), '-o', str(exe)], check=True)
    raise SystemExit(subprocess.run([str(exe)], timeout=20).returncode)
