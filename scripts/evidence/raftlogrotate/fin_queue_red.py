#!/usr/bin/env python3
"""raftlogrotate piece 2 (item b): ready transactions wait in the finisher's ring behind one slow item.

Usage: python3 scripts/evidence/raftlogrotate/fin_queue_red.py   (any host with cc; Python 3.9 or later)
Page: docs/status/2026-12/raftlogrotate-lock-20261204.md. Evidence for the page, not a gate test.

The real host_fin_thread, host_fin_take, host_fin_one, host_resolve_send, host_txn_retire_many and
pack_retire are cut from src/server/raft_host.c (tests/csrc.py) and run on one thread against a scripted
cluster with a simulated clock: usleep() advances it and does not sleep, so the counts are exact.
The ring holds, in this order:
  item 0, slow: a transaction whose COMMIT DECIDE answered BUSY and was then lost to a leader change
          (retire_only 0, no decision readable); the coordinator group elects a leader after ELECTION
          polls. host_fin_one polls the decision every HOST_FIN_POLL_US until HOST_FIN_DECIDE_NS, then
          decides ABORT and resolves.
  items 1..N, ready: half HOST_FIN_ABORT (a coordinator whose DECIDE failed: its call already returned an
          error and its PREPAREs hold the names until the ABORT is resolved), half retire-only (finished).
          Each would finish at once if taken.
Count: ready items finished only after the slow item finished, and each one's wait in the ring
(simulated time from enqueue at t=0 to its finish). Second case: the slow item's RESOLVE answers BUSY until
HOST_FIN_MAX_NS. Exit 1 when any ready item waited behind the slow one (the devel behaviour).
"""
import os, shlex, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import csrc  # noqa: E402

s = csrc.module('raft_host')


def function(head):
    a = s.index(head)
    return s[a:s.index('\n}', a) + 2]


for need in ('#define HOST_FIN_MAX_NS (10ull * 1000000000ull)', '#define HOST_FIN_POLL_US 5000',
             '#define HOST_FIN_ABORT 2'):
    assert need in s, need
N = int(os.environ.get('N', '8'))
code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
void efs_telemetry_log(int critical, const char *format, ...) {(void)critical;(void)format;}
#define EFS_OK 0
#define EFS_ERR_NOT_FOUND -2
#define EFS_ERR_PROTO -7
#define EFS_ERR_BUSY -13
#define EFS_ERR_STALE -14
#define EFS_ERR_NOT_PRIMARY -15
#define EFS_TXN_COMMIT 1
#define EFS_TXN_ABORT 2
#define EFS_TXN_MAX_PART 4
#define HOST_DECIDE_MAX 64
#define HOST_FIN_ABORT 2
#define HOST_FIN_MAX_NS (10ull*1000000000ull)
#define HOST_FIN_DECIDE_NS (1000000000ull)
#define HOST_FIN_POLL_US 5000
#define EFS_MD_CMD_DECIDE 9
#define EFS_MD_CMD_RESOLVE 10
#define EFS_MD_CMD_TXN_RETIRE 83
#define EFS_MD_CMD_TXN_BATCH 88
#define EFS_MD_TXN_BATCH_MAX 96u
#define HOST_RETIRE_LEN 29u
#define HOST_FIN_MAX 1024
#define NITEMS (1 + N_READY)
#define SENT NITEMS /* a last retire-only item: when it is retired every earlier item was handled */
struct efs_txid {uint8_t bytes[16];};
struct efs_txn_parts {uint8_t n; uint32_t shard[EFS_TXN_MAX_PART];};
struct host_fin_item {struct efs_txid t; struct efs_txn_parts parts; uint32_t coord; uint64_t born_ns; int retire_only;};
struct efs_raft_host {int fin_running; uint64_t fin_dropped, fin_done, fin_aborted; void *kv;
 struct host_fin_item *fin; uint32_t fin_head, fin_n; pthread_mutex_t fin_mu; pthread_cond_t fin_cv;};
static uint64_t clock_ns;
static uint64_t now_ns(void){return clock_ns;}
static int usleep(unsigned us){clock_ns += (uint64_t)us*1000; return 0;}
static uint8_t efs_raft_shard_group(uint32_t s){return (s&1)?0:2;}
/* The transaction id's first byte travels in every command, so the scripted cluster knows which item it is. */
static uint32_t pack_decide(uint8_t *o,const struct efs_txid *t,uint32_t c,int d,const struct efs_txn_parts *p){(void)c;(void)p;o[0]=EFS_MD_CMD_DECIDE;o[1]=(uint8_t)d;o[3]=t->bytes[0];return 23;}
static void pack_resolve(uint8_t *o,const struct efs_txid *t,uint32_t sh,int d){o[0]=EFS_MD_CMD_RESOLVE;o[1]=(uint8_t)d;o[2]=(uint8_t)sh;o[3]=t->bytes[0];}
static int election, decided[NITEMS + 1], resolve_busy_slow, finished[NITEMS + 1];
static uint64_t done_at[NITEMS + 1];
static __thread int host_verdict_read;
static struct efs_raft_host H;
static void finish(int id){if(!finished[id]){finished[id]=1;done_at[id]=clock_ns;if(id==SENT)H.fin_running=0;}}
static int host_bg_propose(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,int verdict){
 (void)h;(void)g;(void)n;(void)verdict;int id=cmd[3];
 if(id==0&&election>0){election--;return EFS_ERR_NOT_PRIMARY;}
 if(cmd[0]==EFS_MD_CMD_DECIDE){if(decided[id]&&decided[id]!=cmd[1])return EFS_ERR_PROTO;decided[id]=cmd[1];return EFS_OK;}
 if(id==0&&resolve_busy_slow){host_verdict_read=1;return EFS_ERR_BUSY;}
 return EFS_OK;}
static int host_hosts(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 1;}
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){(void)h;(void)g;(void)hint;return EFS_OK;}
static int efs_txn_decision_get(void *kv,uint32_t c,const struct efs_txid *t,int *d){(void)kv;(void)c;int id=t->bytes[0];
 if(!decided[id])return EFS_ERR_NOT_FOUND;*d=decided[id];return EFS_OK;}
static void host_txn_retire(struct efs_raft_host *h,const struct efs_txid *t,uint32_t c){(void)h;(void)c;finish(t->bytes[0]);}
''' + function('struct host_retire {') + r''';
static void wr32be(uint8_t *p,uint32_t v){for(int i=0;i<4;i++)p[i]=(uint8_t)(v>>(24-8*i));}
static void wr64be(uint8_t *p,uint64_t v){wr32be(p,(uint32_t)(v>>32));wr32be(p+4,(uint32_t)v);}
static void host_retire_send(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t clen,uint32_t n){
 (void)h;(void)g;(void)clen;
 if(n==1&&cmd[0]==EFS_MD_CMD_TXN_RETIRE){finish(cmd[1]);return;}
 for(uint32_t i=0;i<n;i++)finish(cmd[4+31*i+2+1]);}
''' + function('static void pack_retire(') + '\n' + function('static void host_txn_retire_many(') + '\n' \
    + function('static uint32_t host_fin_take(') + '\n' + function('static int host_resolve_send(') + '\n' \
    + function('static void host_fin_one(') + '\n' + function('static void *host_fin_thread(') + r'''
static struct host_fin_item ring[HOST_FIN_MAX];
static int run(const char *label,int slow_busy){
 memset(&H,0,sizeof(H));memset(decided,0,sizeof(decided));memset(finished,0,sizeof(finished));
 clock_ns=0;election=200;resolve_busy_slow=slow_busy;
 H.fin_running=1;H.fin=ring;pthread_mutex_init(&H.fin_mu,NULL);pthread_cond_init(&H.fin_cv,NULL);
 for(int i=0;i<=SENT;i++){struct host_fin_item *it=&ring[i];memset(it,0,sizeof(*it));it->t.bytes[0]=(uint8_t)i;
  it->parts.n=2;it->parts.shard[0]=1;it->parts.shard[1]=2;it->coord=1;it->born_ns=0;
  it->retire_only=i==0?0:i==SENT?1:(i&1)?HOST_FIN_ABORT:1;}
 H.fin_n=SENT+1;
 pthread_t th;assert(!pthread_create(&th,NULL,host_fin_thread,&H));
 /* the thread ends when the sentinel is retired */
 assert(!pthread_join(th,NULL));
 int behind=0,dropped=0;uint64_t worst=0,first=UINT64_MAX;
 for(int i=1;i<NITEMS;i++){
  if(!finished[i]){dropped++;behind++;continue;} /* past its own HOST_FIN_MAX_NS when taken: left to recovery */
  if(done_at[i]>0)behind++; /* enqueued at 0; a ready item alone finishes at 0 */
  if(done_at[i]>worst)worst=done_at[i];if(done_at[i]<first)first=done_at[i];}
 if(first==UINT64_MAX)first=0;
 printf("fin queue %s: slow item %s at %llu ms; ready items %d (abort %d, retire-only %d): %d waited behind it, %d of them dropped unresolved (past HOST_FIN_MAX_NS when taken); "
        "resolved ones: ring wait min %llu ms max %llu ms\n",label,finished[0]?"finished":"dropped",
        (unsigned long long)((finished[0]?done_at[0]:done_at[SENT])/1000000),NITEMS-1,(NITEMS-1+1)/2,(NITEMS-1)/2,behind,dropped,
        (unsigned long long)(first/1000000),(unsigned long long)(worst/1000000));
 return behind;}
int main(void){
 int a=run("decision lost (COMMIT truncated by a leader change)",0);
 int b=run("RESOLVE answers BUSY until HOST_FIN_MAX_NS",1);
 if(a||b){printf("fin queue: FAIL, %d and %d ready items waited behind one slow item\n",a,b);return 1;}
 puts("fin queue: PASS");return 0;}
'''
code = code.replace('N_READY', str(N))
with tempfile.TemporaryDirectory(prefix='efs-fin-queue-') as d:
    src = Path(d) / 't.c'
    src.write_text(code)
    exe = src.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu99', '-Wall', '-Wextra', '-Werror',
                   '-Wno-unused-function', '-pthread', str(src), '-o', str(exe)], check=True)
    raise SystemExit(subprocess.run([str(exe)], timeout=60).returncode)
