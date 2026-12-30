#!/usr/bin/env python3
"""W64: a coordinator whose DECIDE ABORT fails across a leader change hands the
transaction to the finisher, which re-proposes ABORT at the new leader and
RESOLVEs it promptly instead of leaving PREPAREs for the 5 s recovery scan.
A11 finding 2: a COMMIT whose DECIDE failed across a leader change
(NOT_PRIMARY) is handed off the same way; decide-once keeps a COMMIT that
survived (PROTO, resolved as COMMIT). A BUSY COMMIT keeps the read-only
finish, which decides ABORT itself once no decision appeared within
HOST_FIN_DECIDE_NS (the COMMIT entry was truncated).
K283: a re-drive (host_decision_drive, host_fin_one) of 64 participants is one
TXN_BATCH entry per group; anything but all-OK falls back to the per-shard loop."""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
def function(head):
    a = s.index(head)
    return s[a:s.index('\n}', a) + 2]
assert '#define HOST_FIN_ABORT 2' in s
# the K29 builder, as it is in the source
BATCH = s[s.index('#define HOST_TXN_BATCH_BYTES'):s.index('#if EFS_FAULTS\n/* K121 test hook')]
# the definition, not the forward declaration above host_resolve_shards
resolve_batch = s[s.rindex('static int host_resolve_batch('):]
resolve_batch = resolve_batch[:resolve_batch.index('\n}') + 2]
code = r'''
#include <assert.h>
static int host_request_proposed __attribute__((unused)); static inline int host_request_stale(void) { return 0; } /* K664 */
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
#include <string.h>
#define EFS_OK 0
#define EFS_ERR_NOT_FOUND -2
#define EFS_ERR_IO -6
#define EFS_ERR_NOMEM -3
#define EFS_ERR_INVAL -4
#define EFS_ERR_OVERFLOW -5
#include <stdlib.h>
#define EFS_ERR_PROTO -7
#define EFS_ERR_BUSY -13
#define EFS_ERR_STALE -14
#define EFS_ERR_NOT_PRIMARY -15
#define EFS_TXN_COMMIT 1
#define EFS_TXN_ABORT 2
#define EFS_TXN_MAX_PART 144
#define HOST_NGROUPS 3
#define APPLY_LOG(...) ((void)0)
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
struct efs_txid {uint8_t bytes[16];};
struct efs_txn_parts {uint8_t n; uint32_t shard[EFS_TXN_MAX_PART];};
struct host_fin_item {struct efs_txid t; struct efs_txn_parts parts; uint32_t coord; uint64_t born_ns; int retire_only;};
struct efs_raft_host {int fin_running; uint64_t fin_dropped, fin_done, fin_aborted; void *kv;
 struct host_fin_item *fin; uint32_t fin_head, fin_n;};
struct host_resize_ctx {struct efs_raft_host *host; int *hint;};
static uint64_t clock_ns;
static uint64_t now_ns(void){return clock_ns;}
static int usleep(unsigned us){clock_ns += (uint64_t)us*1000; return 0;}
static uint8_t efs_raft_shard_group(uint32_t s){return (s&1)?0:2;}
static uint32_t efs_txn_coordinator(const struct efs_txid *t,const struct efs_txn_parts *p){(void)t;return p->shard[0];}
static uint32_t pack_decide(uint8_t *o,const struct efs_txid *t,uint32_t c,int d,const struct efs_txn_parts *p){(void)t;(void)c;(void)p;o[0]=EFS_MD_CMD_DECIDE;o[1]=(uint8_t)d;return 23;}
static void pack_resolve(uint8_t *o,const struct efs_txid *t,uint32_t sh,int d){(void)t;memset(o,0,22);o[0]=EFS_MD_CMD_RESOLVE;o[1]=(uint8_t)d;o[2]=(uint8_t)sh;}
/* Scripted cluster: the coordinator group has no leader for `election` polls. */
static int election, decided, resolved[256], propose_calls, finished_kind=-1, retired;
static int forced_rc, bad_sh, bad_rc, busy_left;
static __thread int host_verdict_read;
static int host_bg_propose(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,int verdict){
 (void)h;(void)g;(void)n;assert(verdict==1);propose_calls++;
 if(forced_rc)return forced_rc;
 if(election>0){election--;return EFS_ERR_NOT_PRIMARY;}
 if(cmd[0]==EFS_MD_CMD_DECIDE){if(decided && decided!=cmd[1])return EFS_ERR_PROTO;decided=cmd[1];return EFS_OK;}
 assert(cmd[0]==EFS_MD_CMD_RESOLVE && decided && cmd[1]==decided);if(cmd[2]==bad_sh){if(bad_rc==EFS_ERR_BUSY){host_verdict_read=1;if(busy_left--<=0){resolved[cmd[2]]++;return EFS_OK;}}return bad_rc;}resolved[cmd[2]]++;return EFS_OK;
}
/* The batched path. batch_on=0 refuses its proposal, so the cases written for the per-shard loop still run it.
 * An entry applies as apply_txn_batch_cmd does: a refused command does not stop those behind it, and the entry's
 * verdict is the first non-OK one. Group 2 is led elsewhere: a thread serving a forward may not forward to it
 * (host_forward_refused); lost: the forward gets no answer, so there is no ref. */
static int batch_on, entries, verdict, wait_rc, lost;
static __thread int host_serving_forward;
struct host_idx_ref {uint8_t group; uint64_t idx, term;};
static int host_propose(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,uint64_t *idx,uint64_t *term,int *hint){
 (void)h;(void)n;(void)idx;(void)term;(void)hint;
 if(!batch_on||(g==2&&(host_serving_forward||lost)))return EFS_ERR_NOT_PRIMARY;
 assert(cmd[0]==EFS_MD_CMD_TXN_BATCH&&cmd[1]==EFS_MD_CMD_RESOLVE);entries++;
 for(uint32_t i=0,at=4;i<(uint32_t)(cmd[2]<<8|cmd[3]);i++,at+=2+22){const uint8_t *c=cmd+at+2;
  assert(c[0]==EFS_MD_CMD_RESOLVE&&c[1]==decided&&efs_raft_shard_group(c[2])==g);
  if(c[2]==bad_sh){if(!verdict)verdict=bad_rc;}else resolved[c[2]]++;}
 return EFS_OK;}
static int host_command_cohort_add(struct efs_raft_host *h,struct host_idx_ref *r,const uint8_t *c,uint32_t n,int *hint){
 (void)h;(void)r;(void)c;(void)n;(void)hint;assert(!"a re-drive uses no cohort");return EFS_ERR_IO;}
static int host_wait_refs(struct efs_raft_host *h,struct host_idx_ref *r,int n,int *hint){
 (void)h;(void)r;(void)hint;assert(n==entries);return wait_rc?wait_rc:verdict;}
static int host_hosts(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 1;}
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){(void)h;(void)g;(void)hint;return EFS_OK;}
static int efs_txn_decision_get(void *kv,uint32_t c,const struct efs_txid *t,int *d){(void)kv;(void)c;(void)t;if(!decided)return EFS_ERR_NOT_FOUND;*d=decided;return EFS_OK;}
static void host_txn_retire(struct efs_raft_host *h,const struct efs_txid *t,uint32_t c){(void)h;(void)t;(void)c;retired++;}
static int propose_wait_rc;
static int host_propose_wait(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t n,int *hint){(void)h;(void)g;(void)cmd;(void)n;(void)hint;return propose_wait_rc;}
static void host_fin_add(struct efs_raft_host *h,const struct efs_txid *t,const struct efs_txn_parts *p,uint32_t c,int mode){(void)h;(void)t;(void)p;(void)c;finished_kind=mode;}
''' + function('struct host_retire {') + r''';
static void wr32be(uint8_t *p,uint32_t v){for(int i=0;i<4;i++)p[i]=(uint8_t)(v>>(24-8*i));}
static void wr64be(uint8_t *p,uint64_t v){wr32be(p,(uint32_t)(v>>32));wr32be(p+4,(uint32_t)v);}
static unsigned nsend;
static struct {uint8_t group; uint32_t clen, n; uint8_t cmd[4 + 96 * 31];} sent[8];
static void host_retire_send(struct efs_raft_host *h,uint8_t g,const uint8_t *cmd,uint32_t clen,uint32_t n){
 (void)h;assert(nsend<8&&clen<=sizeof(sent[0].cmd));sent[nsend].group=g;sent[nsend].clen=clen;sent[nsend].n=n;
 memcpy(sent[nsend++].cmd,cmd,clen);}
static struct host_fin_item ring[HOST_FIN_MAX];
static void push(struct efs_raft_host *h,int kind,uint32_t coord,uint8_t id){
 struct host_fin_item *it=&ring[(h->fin_head+h->fin_n++)%HOST_FIN_MAX];
 memset(it,0,sizeof(*it));it->t.bytes[0]=id;it->coord=coord;it->retire_only=kind;}
''' + function('static void pack_retire(') + '\n' + function('static void host_txn_retire_many(') + '\n' \
    + function('static uint32_t host_fin_take(') + '\n' + function('static int host_resolve_send(') + '\n' \
    + BATCH + resolve_batch + '\n' + function('struct host_resolve_miss {') + ';\n' \
    + function('static int host_resolve_shards(') + '\n' + function('static int host_decision_drive(') + '\n' \
    + function('static void host_fin_one(') + '\n' + function('static int host_resize_decide(') + r'''
static void reset(void){election=decided=propose_calls=retired=forced_rc=bad_sh=bad_rc=busy_left=0;batch_on=entries=verdict=wait_rc=lost=0;memset(resolved,0,sizeof(resolved));finished_kind=-1;clock_ns=0;}
int main(void){
 struct efs_raft_host h={.fin_running=1};int hint=-1;
 struct efs_txn_parts parts={3,{1,2,5}};struct efs_txid t={{0}};
 struct host_resize_ctx ctx={&h,&hint};
 /* Coordinator's ABORT hits the step-down: handed off, never a plain finish. */
 for(int rc=-15;rc>=-15;rc--){reset();propose_wait_rc=EFS_ERR_NOT_PRIMARY;
  assert(host_resize_decide(&ctx,&t,&parts,EFS_TXN_ABORT)==EFS_ERR_NOT_PRIMARY&&finished_kind==HOST_FIN_ABORT);}
 reset();propose_wait_rc=EFS_ERR_BUSY;assert(host_resize_decide(&ctx,&t,&parts,EFS_TXN_ABORT)==EFS_ERR_BUSY&&finished_kind==HOST_FIN_ABORT);
 reset();propose_wait_rc=EFS_ERR_IO;assert(host_resize_decide(&ctx,&t,&parts,EFS_TXN_ABORT)==EFS_ERR_IO&&finished_kind==HOST_FIN_ABORT);
 /* Decided elsewhere / reclaimed: nothing to hand off. */
 reset();propose_wait_rc=EFS_ERR_PROTO;host_resize_decide(&ctx,&t,&parts,EFS_TXN_ABORT);assert(finished_kind==-1);
 reset();propose_wait_rc=EFS_ERR_STALE;host_resize_decide(&ctx,&t,&parts,EFS_TXN_ABORT);assert(finished_kind==-1);
 /* A BUSY COMMIT keeps the read-only finish; a COMMIT lost to the step-down
  * (NOT_PRIMARY, IO) is handed off as ABORT; decided or reclaimed: nothing. */
 reset();propose_wait_rc=EFS_ERR_BUSY;host_resize_decide(&ctx,&t,&parts,EFS_TXN_COMMIT);assert(finished_kind==0);
 reset();propose_wait_rc=EFS_ERR_NOT_PRIMARY;host_resize_decide(&ctx,&t,&parts,EFS_TXN_COMMIT);assert(finished_kind==HOST_FIN_ABORT);
 reset();propose_wait_rc=EFS_ERR_IO;host_resize_decide(&ctx,&t,&parts,EFS_TXN_COMMIT);assert(finished_kind==HOST_FIN_ABORT);
 reset();propose_wait_rc=EFS_ERR_PROTO;host_resize_decide(&ctx,&t,&parts,EFS_TXN_COMMIT);assert(finished_kind==-1);
 reset();propose_wait_rc=EFS_ERR_STALE;host_resize_decide(&ctx,&t,&parts,EFS_TXN_COMMIT);assert(finished_kind==-1);
 reset();propose_wait_rc=EFS_OK;host_resize_decide(&ctx,&t,&parts,EFS_TXN_COMMIT);assert(finished_kind==-1);
 reset();propose_wait_rc=EFS_OK;host_resize_decide(&ctx,&t,&parts,EFS_TXN_ABORT);assert(finished_kind==-1);
 /* Finisher: ABORT survives a ~1 s election and resolves every participant well inside 5 s. */
 struct host_fin_item it={.t=t,.parts=parts,.coord=1,.born_ns=0,.retire_only=HOST_FIN_ABORT};
 reset();election=50;host_fin_one(&h,&it);
 assert(decided==EFS_TXN_ABORT&&resolved[1]==1&&resolved[2]==1&&resolved[5]==1&&retired==1);
 assert(clock_ns<2000000000ull);
 /* Already decided ABORT by recovery: idempotent, still resolves. */
 reset();decided=EFS_TXN_ABORT;host_fin_one(&h,&it);assert(resolved[5]==1&&retired==1);
 /* K148: the item a recovery leaves (read the verdict, then resolve): an ABORT someone else decided is taken,
  * and a RESOLVE with no leader is retried until one answers; no DECIDE of its own, well inside the grace. */
 {struct host_fin_item left=it;left.retire_only=0;reset();decided=EFS_TXN_ABORT;election=50;host_fin_one(&h,&left);
  assert(decided==EFS_TXN_ABORT&&resolved[1]==1&&resolved[2]==1&&resolved[5]==1&&retired==1&&propose_calls==53);
  assert(clock_ns<HOST_FIN_DECIDE_NS);}
 /* Already decided COMMIT (a COMMIT that survived the step-down): resolve COMMIT, never ABORT. */
 reset();decided=EFS_TXN_COMMIT;host_fin_one(&h,&it);assert(decided==EFS_TXN_COMMIT&&resolved[1]==1);
 /* Reclaimed: stop without resolving. */
 reset();forced_rc=EFS_ERR_STALE;host_fin_one(&h,&it);assert(!retired&&!resolved[1]);
 /* No leader within the finisher deadline: drop to recovery, no resolve. */
 reset();election=1000000;unsigned long long dropped=h.fin_dropped;host_fin_one(&h,&it);
 assert(h.fin_dropped==dropped+1&&!decided&&!retired);
 /* K209: a shard whose apply refused does not keep the later shards from their RESOLVE (1 and 5 share a
  * group); with no answer the rest of its group is left and the other group still gets its own. */
 it.retire_only=0;
 reset();decided=EFS_TXN_COMMIT;bad_sh=1;bad_rc=EFS_ERR_STALE;dropped=h.fin_dropped;host_fin_one(&h,&it);
 assert(resolved[2]==1&&resolved[5]==1&&!retired&&h.fin_dropped==dropped+1);
 reset();decided=EFS_TXN_COMMIT;bad_sh=1;bad_rc=EFS_ERR_IO;dropped=h.fin_dropped;host_fin_one(&h,&it);
 assert(resolved[2]==1&&!resolved[5]&&!retired&&h.fin_dropped==dropped+1);
 /* K209: BUSY from our own apply is still retried in place: the shard applies and the rest follow; one that stays
  * BUSY holds the finisher to the item's end, nothing behind it is sent and nothing is retired. */
 reset();decided=EFS_TXN_COMMIT;bad_sh=1;bad_rc=EFS_ERR_BUSY;busy_left=3;host_fin_one(&h,&it);
 assert(resolved[1]==1&&resolved[2]==1&&resolved[5]==1&&retired==1);
 reset();decided=EFS_TXN_COMMIT;bad_sh=1;bad_rc=EFS_ERR_BUSY;busy_left=1<<30;dropped=h.fin_dropped;host_fin_one(&h,&it);
 assert(!resolved[2]&&!resolved[5]&&!retired&&h.fin_dropped==dropped+1&&clock_ns>HOST_FIN_MAX_NS);
 /* Retire-only and ordinary modes unchanged. */
 /* K204: the thread takes the retire-only items at the head, in order and at most one entry's worth; another kind is
  * taken alone. One entry per coordinator group; a group's single retire goes as a plain TXN_RETIRE. */
 {struct efs_raft_host q={.fin_running=1,.fin=ring,.fin_head=HOST_FIN_MAX-2};struct host_fin_item one;
  struct host_retire r[EFS_MD_TXN_BATCH_MAX];
  push(&q,1,1,1);push(&q,1,2,2);push(&q,1,5,3);push(&q,0,1,4);push(&q,1,4,5);push(&q,HOST_FIN_ABORT,1,6);
  assert(host_fin_take(&q,&one,r)==3&&q.fin_n==3&&r[0].t.bytes[0]==1&&r[1].t.bytes[0]==2&&r[2].t.bytes[0]==3);
  assert(r[0].coord==1&&r[1].coord==2&&r[2].coord==5);
  host_txn_retire_many(&q,r,3);assert(nsend==2);
  assert(sent[0].group==efs_raft_shard_group(1)&&sent[0].n==2&&sent[0].clen==4+2*31);
  assert(sent[0].cmd[0]==EFS_MD_CMD_TXN_BATCH&&sent[0].cmd[1]==EFS_MD_CMD_TXN_RETIRE&&!sent[0].cmd[2]&&sent[0].cmd[3]==2);
  for(int i=0;i<2;i++){const uint8_t *c=sent[0].cmd+4+31*i;
   assert(!c[0]&&c[1]==29&&c[2]==EFS_MD_CMD_TXN_RETIRE&&c[3]==(i?3:1)&&c[2+20]==(i?5:1));}
  assert(sent[1].group==efs_raft_shard_group(2)&&sent[1].n==1&&sent[1].clen==29&&sent[1].cmd[0]==EFS_MD_CMD_TXN_RETIRE&&
         sent[1].cmd[1]==2&&sent[1].cmd[20]==2);
  assert(host_fin_take(&q,&one,r)==0&&one.t.bytes[0]==4&&!one.retire_only&&q.fin_n==2);
  assert(host_fin_take(&q,&one,r)==1&&r[0].t.bytes[0]==5&&q.fin_n==1);
  assert(host_fin_take(&q,&one,r)==0&&one.retire_only==HOST_FIN_ABORT&&one.t.bytes[0]==6&&!q.fin_n);
  for(int i=0;i<200;i++)push(&q,1,1+(i&1),(uint8_t)i);
  unsigned want[3]={96,96,8},seen=0;
  for(int k=0;k<3;k++){uint32_t n=host_fin_take(&q,&one,r);assert(n==want[k]&&r[0].t.bytes[0]==(uint8_t)seen);
   seen+=n;nsend=0;host_txn_retire_many(&q,r,n);
   assert(nsend==2&&sent[0].n==n/2&&sent[1].n==n/2&&sent[0].group!=sent[1].group);}
  assert(seen==200&&!q.fin_n);}
 reset();it.retire_only=0;decided=EFS_TXN_COMMIT;host_fin_one(&h,&it);assert(resolved[2]==1&&retired==1);
 /* BUSY COMMIT truncated by a leader change: no decision appears, so the
  * read-only finish decides ABORT itself after HOST_FIN_DECIDE_NS (plus a
  * ~1 s election) and resolves, well inside 5 s; never before the grace. */
 reset();it.retire_only=0;election=200;host_fin_one(&h,&it);
 assert(decided==EFS_TXN_ABORT&&resolved[1]==1&&resolved[2]==1&&resolved[5]==1&&retired==1);
 assert(clock_ns>HOST_FIN_DECIDE_NS&&clock_ns<3000000000ull);
 /* Reclaimed while waiting: stop. */
 reset();it.retire_only=0;forced_rc=EFS_ERR_STALE;host_fin_one(&h,&it);assert(!retired&&!resolved[1]);
 /* K283: 64 participants over two groups. */
 {struct efs_txn_parts wide={64,{0}};for(int i=0;i<64;i++)wide.shard[i]=(uint32_t)(i+1);
  struct host_resolve_miss miss;
#define ONCE_EACH(n) for(int i=1;i<=64;i++)assert(resolved[i]==(n))
#define RE_DRIVE() reset();decided=EFS_TXN_COMMIT;batch_on=1
  RE_DRIVE();assert(host_decision_drive(&h,&t,&wide,1,decided,1)==EFS_OK);
  assert(entries==2&&!propose_calls&&retired==1);ONCE_EACH(1);
  /* inside a forwarded SURRENDER, a group this member does not lead */
  RE_DRIVE();host_serving_forward=1;assert(host_decision_drive(&h,&t,&wide,1,decided,1)==EFS_OK);
  assert(entries==2&&!propose_calls&&retired==1&&host_serving_forward==1);host_serving_forward=0;
  /* one shard refuses: the others applied, the loop finds the refusal, nothing is retired */
  RE_DRIVE();bad_sh=3;bad_rc=EFS_ERR_STALE;
  assert(host_resolve_shards(&h,&t,wide.shard,64,decided,0,&miss)==EFS_ERR_STALE);
  assert(entries==2&&propose_calls==64&&miss.sh==3&&miss.refused==1&&!miss.unanswered&&resolved[64]==2&&!resolved[3]);
  RE_DRIVE();bad_sh=3;bad_rc=EFS_ERR_STALE;assert(host_decision_drive(&h,&t,&wide,1,decided,0)==EFS_ERR_STALE&&!retired);
  /* a forward with no answer, and a wait that fails, are never done: the loop sends every shard */
  RE_DRIVE();lost=1;assert(host_decision_drive(&h,&t,&wide,1,decided,1)==EFS_OK&&propose_calls==64&&retired==1);
  RE_DRIVE();wait_rc=EFS_ERR_BUSY;assert(host_decision_drive(&h,&t,&wide,1,decided,1)==EFS_OK&&propose_calls==64);
  /* one participant is one entry already */
  RE_DRIVE();assert(host_decision_drive(&h,&t,&(struct efs_txn_parts){1,{7}},7,decided,1)==EFS_OK&&!entries&&propose_calls==1);
  /* the finisher */
  struct host_fin_item big={.t=t,.parts=wide,.coord=1,.retire_only=0};
  RE_DRIVE();host_fin_one(&h,&big);assert(entries==2&&!propose_calls&&retired==1);ONCE_EACH(1);}
 puts("finisher ABORT handoff: coordinator leader change aborts promptly, a surviving COMMIT stays COMMIT, idempotent with recovery PASS");
}
'''
MUTANTS = {
    'no-batch': ('if (host_resolve_batch(h, t, shards, n, decision, stop) == EFS_OK)', 'if (0)'),
    'verdict-ignored': ('rc = host_wait_refs(h, refs, nrefs, &hint);', '(void)host_wait_refs(h, refs, nrefs, &hint);'),
    'forward-refused': ('host_serving_forward = 0;', ''),
    'finisher-serial': ('int batched = host_resolve_batch(h, &it->t, it->parts.shard, it->parts.n, dec, 0) == EFS_OK;', 'int batched = 0;'),
}
with tempfile.TemporaryDirectory(prefix='efs-fin-abort-') as d:
    src = Path(d) / 't.c'; exe = src.with_suffix('')
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=c99', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', str(src), '-o', str(exe)]
    src.write_text(code)
    subprocess.run(cc, check=True)
    subprocess.run([str(exe)], check=True, timeout=60)
    for name, (old, new) in MUTANTS.items():
        assert code.count(old) == 1, name
        src.write_text(code.replace(old, new))
        subprocess.run(cc, check=True)
        assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode, f'mutant {name} survived'
        print(f'K283 mutant {name} killed')
