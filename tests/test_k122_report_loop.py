#!/usr/bin/env python3
"""Execute the production REPORT send/rebuild/resolve/retire loop.

K171: the same loop in a wait scope, over the real progress.c with a stepped
clock: no 8 s, ended B after the last records of the REPORT that applied.

Only its external boundaries are adapters: transport, replay, export view,
clock and ownership stores. K122_WRITE_SOURCE selects baseline/mutant source.
No copied loop, source-text assertion, wall-clock wait or daemon is needed.
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K122_WRITE_SOURCE', root/'src/client/write.c')).read_text()
header = (root/'src/client/client_internal.h').read_text()
start = header.index('struct efs_unknown_report {')
unknown_report = header[start:header.index('\n};', start)+3]
def fn(name):
    m = re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{', src, re.M)
    assert m, name
    return src[m.start():src.index('\n}', m.end())+2]
def too_late():
    """K171: the real send floor (inode_rpc.c); absent from the mutant script's pinned baseline."""
    if 'efs_client_rpc_too_late(' not in src:
        return ''
    h = (root/'src/client/client_internal.h').read_text()
    rpc = (root/'src/client/inode_rpc.c').read_text()
    m = re.search(r'^int efs_client_rpc_too_late\(.*?^\}\n', rpc, re.M | re.S)
    assert m
    return re.search(r'^#define EFS_RPC_ANSWER_MS .*$', h, re.M).group(0) + '\n' + m.group(0)
a = src.index('struct report_streak {')
helpers = src[a:src.index('\n};', a)+3] + '\n'
helpers += '\n'.join(fn(n) for n in ('report_streak_cmp', 'report_streak_find',
    'report_streak_same', 'report_streak_note', 'report_rec_stuck',
    'report_round_sig', 'report_view_mix', 'report_no_progress'))
if 'report_rec_lost_alone(' in src:  # K514
    helpers = helpers.replace('static void report_streak_note', fn('report_rec_lost_alone') + '\nstatic void report_streak_note', 1)
# Absent from the pinned baseline of scripts/evidence/k122/report_loop_mutants.py.
helpers_k171 = '\n'.join(fn(n) for n in ('own_wait_expired', 'report_snap_live', 'report_applied', 'report_waits_on_epoch')
                         if n + '(' in src)
# K188: the production claim, over a written end that moves with each replay.
claim = ''
if 'report_claim_sizes(' in src:
    a = src.index('struct size_owed {')
    claim = src[a:src.index('static struct size_owed **report_owed_find', a)]
    if 'struct cut_carried {' in src:
        a = src.index('struct cut_carried {')
        claim += src[a:src.index('};', a) + 3]
    claim += '\n'.join(fn(n) for n in ('report_owed_find', 'report_owed_add', 'report_owed_end', 'report_owed_under',
                                      'report_owed_published', 'report_owed_claim', 'report_written_end',
                                      'cut_carried_cmp', 'report_hold_file', 'report_ino_cmp', 'report_hold_unsized',
                                      'report_cut_files', 'report_size_hash', 'report_claim_sizes')
                      if n + '(' in src)
# After the adapters: it reads pub_wanted.
yields = fn('report_yields') if 'report_yields(' in src else ''
a = src.index('    int rc = EFS_ERR_NET;', src.index('static int report_dirty_ino_run('))
b = src.index('\n}\n', a)
loop = src[a:b]
code = r'''
#include "efs/busy_pace.h"
#include "efs/protocol.h"
static __thread void (*efs_client_recall_progress)(efs_ino_t);
#include "efs/metadata.h"
#include "progress.h"
static __thread struct efs_progress *t_bg_report;
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
''' + helpers + unknown_report + r'''
static __thread __attribute__((unused)) struct efs_unknown_report efs_last_unknown_report;
static __thread __attribute__((unused)) const struct efs_unknown_report *efs_reclaimed_report;
static __attribute__((unused)) int efs_client_put_rejected(const struct efs_unknown_report *r)
{(void)r;assert(0 && "no reclaimed callback in this REPORT loop fixture");return 0;}
static __attribute__((unused)) int dcache_retire_rejected(efs_ino_t i,uint32_t c,uint64_t o,uint64_t s)
{(void)i;(void)c;(void)o;(void)s;assert(0 && "no reclaimed callback in this REPORT loop fixture");return 0;}
struct dirty_snap {uint64_t ino_count,chunk_count; efs_ino_t *chunk_inos; uint32_t *chunk_idxs;};
static __thread __attribute__((unused)) uint32_t t_run_progress;
static __thread __attribute__((unused)) int t_shape_capped;
static __attribute__((unused)) void meta_flush_enqueue_in(efs_ino_t i, unsigned d){(void)i;(void)d;}
''' + helpers_k171 + r'''
struct unit_sent {efs_ino_t ino; uint32_t lo, hi;}; struct report_held {efs_ino_t ino; uint32_t ci; int gone;};
/* K188: a second file whose records all applied earlier (two), maybe with a unit held back (holds). */
static int two,holds;
static int own_base,stuck,stuck_at,unit_rounds,own_span; /* K514: the rebuilt record is on row 7, the table shows 10 (its own loss), or 7
 * for the first unit_rounds replays: those rounds were lost with its unit */
static struct {struct efs_export export; int export_id;} g_client;
static uint64_t now, deadline;
static int mode, sends, replays, pauses, resolves, remarks, releases, drops, commits, freed;
/* K171: what a send and a replay take, which replay rounds (a bit each) find a
 * record applied, and what the resolve is answered with. */
static int scoped, send_ms, replay_ms, land, resolve_rc;
/* K171: a background pass; who waits for its file, from which send on (0: nobody). */
static int background, wanted_from;
/* The pause (counted from 1) during which a caller starts to wait; 0: none. */
static int wanted_in_pause, marked;
static uint64_t waited_ms; /* behind another REPORT before the loop */
static uint64_t caller_deadline, resolve_deadline, resolve_at, began, landed_at;
static struct efs_wait own_wait;
uint64_t efs_wait_now_ms(void){return now;}
uint64_t efs_net_deadline_ms(void){return deadline;}
int efs_wait_sleep(pthread_cond_t *c,pthread_mutex_t *m,uint64_t u){(void)c;(void)m;(void)u;assert(0);return 0;}
static int expected_cn, reply_at, transient, lock_depth, replay_result;
/* K208: the captured epoch a rebuilt record carries: 100 + replays * epoch_step, none unless epoch_on. */
static uint64_t epoch_on, epoch_step;
static const char *epoch_script; /* K208: one digit a rebuild, the epoch it carries (100 + digit); the last repeats */
static int cancel_at; /* K208: the replay (counted from 1) after which the call's record is cancelled; 0: never */
static int signal_at; /* K208: the replay after which a handled signal reaches the caller; 0: never */
/* K211, mode 8: this many sends are answered "aborted", then this many BUSY, then OK. */
static int aborts, busy_after;
static uint64_t sent_seq, pause_us[12];
static const char *script; /* K211, mode 9: one answer a send, 'A' aborted, 'S' STALE, past the end OK */
static int fake_clock_gettime(clockid_t c,struct timespec *t){(void)c;t->tv_sec=now/1000;t->tv_nsec=(now%1000)*1000000;return 0;}
#define clock_gettime fake_clock_gettime
static uint64_t report_clock_ms(void){return now;}
static uint64_t report_mono_ms(void){return now;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static void efs_client_rpc_last_answer(uint32_t *n, uint32_t *s) { *n = 0; *s = 0; } /* K237 */
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int efs_client_rpc_past_deadline(void){return deadline && now>=deadline;}
''' + too_late() + r'''
static void dcache_cycle_sent(const struct efs_chunk_rec *r,uint64_t s){(void)r;(void)s;}
static uint64_t written(uint32_t ci){return (uint64_t)ci*131072+100+(uint64_t)replays;}
static int report_send_records(struct efs_chunk_rec *r,uint32_t n,struct efs_ino_size_rec *i,uint32_t in,int sync,struct efs_report_pubid *p){
 assert(sync==!background && in==(two?2u:1u) && i[0].ino==7);
 if(mode==8){ /* the same records: a new id after each aborted answer, the same one after a BUSY */
  assert((int)n==expected_cn && r[0].ino==7 && !replays);
  if(sends)assert(p->seq==(sends<=aborts?sent_seq+1:sent_seq));
  sent_seq=p->seq;sends++;now+=send_ms;assert(sends<12);
  return sends<=aborts?EFS_ERR_REPORT_ABORTED:sends<=aborts+busy_after?EFS_ERR_BUSY:EFS_OK;}
 if(mode==9){
  char a=sends<(int)strlen(script)?script[sends]:0;sends++;now+=send_ms;assert(sends<12);
  return a=='A'?EFS_ERR_REPORT_ABORTED:a=='S'?EFS_ERR_STALE:EFS_OK;}
 if(mode==7){ /* a leader that accepts and never answers: the send ends at the thread's deadline */
  sends++;assert(sends<12);
  assert(deadline==(caller_deadline?caller_deadline:now+EFS_IO_TIMEOUT_MS+n/2));
  now=deadline;if(caller_deadline)caller_deadline=deadline+=100;return EFS_ERR_BUSY;}
 /* K188: a rebuilt round claims the end of what it carries, as of that rebuild. */
 if(HAS_CLAIM && replays && n)assert(i[0].size==written(r[n-1].chunk_index));
 if(!land)assert((int)n==((mode==5 && sends) || stuck ? 0 : expected_cn));
 if(scoped)assert(deadline==caller_deadline);             /* nothing narrower */
 if(n)assert(r[0].ino==7);sends++;now+=send_ms;
 /* A dead exit is diagnosed by a bounded number of sends, not a hang. */
 assert(sends<(epoch_on||epoch_script?200:12));
 if(mode==3 || mode==6)return EFS_ERR_NET;
 if(mode==4)return EFS_ERR_IO;
 if(mode==2 && sends==2)return transient;
 if(reply_at && sends==reply_at)return EFS_OK;
 return EFS_ERR_STALE;
}
static uint64_t efs_client_rpc_last_sent(void){return 1;}
static int report_retry_pause(unsigned us){if(pauses<12)pause_us[pauses]=us;
 assert(!background||deadline==caller_deadline); /* a send's end does not outlive it */
 pauses++;now++;if(pauses==wanted_in_pause)marked=1;return EFS_OK;}
static int report_replay_snapshot(struct dirty_snap *d,efs_ino_t ino,struct efs_chunk_rec *r,uint64_t *s,uint32_t cn,struct efs_ino_size_rec *i,uint32_t in){
 (void)ino;(void)r;(void)s;(void)cn;(void)i;(void)in;replays++;now+=replay_ms;if(replays==cancel_at)efs_wait_cancel(efs_wait_record());if(replays==signal_at)efs_wait_interrupt(efs_wait_record());
 if(replay_ms)efs_wait_event();          /* its PUTs are acknowledged */
 if(land>>(replays-1) & 1)               /* one of its records is found applied */
  for(uint64_t k=0;k<d->chunk_count;k++)if(d->chunk_inos[k]){d->chunk_inos[k]=0;landed_at=now;break;}
 return replay_result;
}
static void report_snapshot_lock(efs_ino_t i){(void)i;assert(!lock_depth++);}
static void report_snapshot_unlock(efs_ino_t i){(void)i;assert(!--lock_depth);}
int efs_export_get_chunk(struct efs_export *e,efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *ce){
 (void)e;(void)ino;(void)ci;memset(ce,0,sizeof(*ce));ce->generation=own_base && replays<=unit_rounds?7:10;
 if(mode==1)ce->delta_seq=replays;return 0;
}
/* K224: write.c's locked table read; the locking is test_report_snapshot_locks.py's. */
static __attribute__((unused)) int report_get_chunk(efs_ino_t only,efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *ce){
 (void)only;return efs_export_get_chunk(&g_client.export,ino,ci,ce);}
static void putid_drop(efs_ino_t i,uint32_t c,uint64_t s){(void)i;(void)c;(void)s;assert(0);}
static uint64_t dcache_base_gen_of(efs_ino_t i,uint32_t c,int x){(void)i;(void)c;(void)x;return EFS_CHUNK_BASE_UNCOND;}
static int report_fill_owned(efs_ino_t i,uint32_t c,struct efs_chunk_rec *r,uint64_t *s,const efs_node_id_t *n){
 (void)i;(void)c;(void)n;if(mode==5 && replays)return 0;r->chunk_generation=20;r->put_seq=30;*s=30;if(own_base)r->base_gen=7;if(own_span)r->delta_len=10;r->publish_epoch=epoch_script?100+(uint64_t)(epoch_script[replays-1<(int)strlen(epoch_script)?replays-1:(int)strlen(epoch_script)-1]-'0'):epoch_on?100+(uint64_t)replays*epoch_step:0;return 1;
}
static void cbase_apply(struct efs_chunk_rec *r){(void)r;}
static __attribute__((unused)) uint64_t dcache_written_end(efs_ino_t i,uint32_t c){assert(i==7);return written(c);}
static __attribute__((unused)) unsigned data_chunk_size(void){return 131072;}
static __attribute__((unused)) void efs_client_published_round(void){}
static __attribute__((unused)) void unit_gate_cut(uint64_t f){(void)f;}
static __attribute__((unused)) uint64_t efs_client_lost_byte(efs_ino_t i){(void)i;return UINT64_MAX;}
static __attribute__((unused)) uint64_t efs_client_published(efs_ino_t i,uint64_t *lost){(void)i;*lost=UINT64_MAX;return 0;}
struct report_held;
static __attribute__((unused)) void report_cut_units(struct efs_chunk_rec *c,uint64_t *s,uint32_t *n,const struct efs_ino_size_rec *ir,uint32_t in,struct report_held **h,uint32_t *nh)
{(void)c;(void)s;(void)n;(void)ir;(void)in;(void)h;(void)nh;} /* no publication unit here */
struct cut_carried;
static __attribute__((unused)) uint64_t dcache_unpublished_from(efs_ino_t i,uint64_t from,uint64_t upto,
 const struct cut_carried *car,uint32_t n){(void)i;(void)from;(void)upto;(void)car;(void)n;return UINT64_MAX;}
static __attribute__((unused)) void efs_client_published_raise(efs_ino_t i,uint64_t size){(void)i;(void)size;}
static __attribute__((unused)) void efs_client_append_stored(efs_ino_t i,uint64_t size){(void)i;(void)size;} /* K625 */
static uint64_t wb_error_record_add(efs_ino_t i){(void)i;assert(own_base);stuck++;stuck_at=sends;return 1;}
static int dcache_identity_abandon(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){(void)i;(void)c;(void)g;(void)s;assert(own_base);return 1;}
static void wb_error_record_discarded(efs_ino_t i,uint64_t a){(void)i;(void)a;assert(0);}
static void putid_drop_snapshot(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){(void)i;(void)c;(void)g;(void)s;drops++;}
static int report_units_shape(struct efs_chunk_rec *r,uint64_t *s,uint32_t *cn,struct unit_sent **u,uint32_t *un,struct report_held **h,uint32_t *hn){
 (void)r;(void)s;(void)cn;(void)u;(void)un;(void)h;(void)hn;return EFS_OK;
}
static void report_pubid_mint(struct efs_report_pubid *p){p->seq++;}
static int efs_client_rpc_report_resolve(int e,struct efs_chunk_rec *r,uint32_t cn,struct efs_ino_size_rec *i,uint32_t in,int sync,struct efs_report_pubid *p,uint64_t sent,int rc,efs_ino_t ino){
 (void)e;(void)r;(void)cn;(void)i;(void)in;(void)sync;(void)p;(void)ino;assert(sent==1);resolves++;
 resolve_deadline=deadline;resolve_at=now;if(resolve_rc)return resolve_rc;
 return mode==3 ? EFS_OK : mode==6 ? EFS_ERR_STALE : rc;
}
static int dcache_trace_on(void){return 0;}
static void cbase_note(struct efs_chunk_rec *r){(void)r;commits++;}
static int dcache_note_committed(efs_ino_t i,uint32_t c,uint64_t b,uint64_t g,uint64_t s){(void)i;(void)c;(void)b;(void)g;(void)s;return 0;}
static void report_units_published(struct unit_sent *u,uint32_t n){(void)u;(void)n;}
static uint32_t report_units_remark(struct report_held *h,uint32_t n){(void)h;return n;}
static __attribute__((unused)) void pub_release(int p){(void)p;releases++;}
static void report_lost_ends(efs_ino_t i,const struct dirty_snap *d){(void)i;(void)d;}
static __attribute__((unused)) void report_release(int p,efs_ino_t i,const struct dirty_snap *d){(void)p;(void)i;(void)d;releases++;}
static __attribute__((unused)) int pub_wanted(int p){(void)p;return marked || (wanted_from && sends>=wanted_from);}
static void dirty_snap_free(struct dirty_snap *d){(void)d;freed++;}
static void dirty_snap_remark_locked(struct dirty_snap *d){(void)d;assert(lock_depth);remarks++;}
/* K171: an applied publication asks for a drain at once, one that kept its
 * records after a pause. */
static unsigned asked;
static void report_drain_again(unsigned ms){assert(!asked && !lock_depth && releases);asked=ms;}
/* K171: only an applied publication asks for one that failed. */
static unsigned asked_failed;
static void report_ask_failed(void){assert(!asked_failed && !lock_depth && releases);asked_failed=1;}
''' + claim + yields + r'''
static uint32_t t_report_unsized;
static int t_report_refused;
static void report_refused_end(efs_ino_t ino, int rc, int foreground) { (void)ino; (void)rc; (void)foreground; } /* D86: the discard, not under test here */
static int run_loop(void);
static int run(void){asked=asked_failed=0;int rc=run_loop();assert(asked==(rc==EFS_OK?10u:100u));
 assert(asked_failed==(rc==EFS_OK));return rc;}
static int run_loop(void){
 efs_ino_t only_ino=7,inos[8]={7,7,7,7,7,7,7,7};uint32_t idxs[8]={0,1,2,3,4,5,6,7};
 int sync=!background,pub=0,resolved=0,*resolved_stale=&resolved;
 uint64_t completion_deadline=scoped?deadline:17000; /* as report_dirty_ino_complete passes it */
 struct efs_wait *applied=scoped?&own_wait:NULL;
 assert(expected_cn<=8);
 struct dirty_snap ds={.ino_count=two?2:1,.chunk_count=expected_cn,.chunk_inos=inos,.chunk_idxs=idxs};
 struct efs_chunk_rec *crecs=calloc(8,sizeof(*crecs));uint64_t *cseq=calloc(8,sizeof(*cseq)+sizeof(struct report_streak));
 struct report_streak *judged=(struct report_streak *)(cseq+8);uint32_t nj=0;
 struct efs_ino_size_rec *irecs=calloc(2,sizeof(*irecs));uint32_t cn=expected_cn,in=two?2:1;
 uint64_t cap[2]={UINT64_MAX,UINT64_MAX},*icap=cap;(void)icap;irecs[1].ino=9;
 for(uint32_t k=0;k<cn;k++){crecs[k].ino=7;crecs[k].chunk_index=k;crecs[k].chunk_generation=20;crecs[k].put_seq=30;
  crecs[k].base_gen=EFS_CHUNK_BASE_UNCOND;cseq[k]=30;}
 irecs[0].ino=7;
 struct unit_sent *usent=NULL;struct report_held *uheld=NULL;uint32_t nusent=0,nuheld=0;efs_ino_t gone[1]={0};uint32_t n_gone=0;(void)gone;(void)n_gone;
 if(holds){uheld=calloc(1,sizeof(*uheld));uheld->ino=9;nuheld=1;}
 struct efs_report_pubid pubid={0};uint64_t report_sent=0;int shape_rc;uint64_t slot_waited=waited_ms;(void)slot_waited;
''' + loop + r'''
}
static void reset(int m,int cn){replay_result=EFS_OK;mode=m;expected_cn=cn;now=1000;deadline=0;reply_at=0;
 sends=replays=pauses=resolves=remarks=releases=drops=commits=freed=lock_depth=0;
 aborts=busy_after=0;sent_seq=0;epoch_on=epoch_step=cancel_at=signal_at=0;epoch_script=NULL;
 own_base=stuck=unit_rounds=own_span=scoped=replay_ms=land=resolve_rc=two=holds=background=wanted_from=wanted_in_pause=marked=0;waited_ms=0;send_ms=1;caller_deadline=resolve_deadline=resolve_at=landed_at=0;
 memset(&own_wait,0,sizeof(own_wait));}
/* The same run inside a wait scope, under a caller's deadline (0 none). */
static int run_scoped(uint64_t outer){
 struct efs_wait_scope s;efs_wait_scope_enter(&s,0);scoped=1;deadline=caller_deadline=outer;began=now;
 int rc=run();assert(deadline==outer && !lock_depth);
 efs_wait_end(&own_wait,NULL);efs_wait_scope_leave(&s);return rc;}
static uint64_t stamped(int r,int cn){
 reset(r,cn);reply_at=1;
 struct efs_wait_scope s;efs_wait_scope_enter(&s,0);scoped=1;now=5000;
 assert(run()==EFS_OK);uint64_t at=efs_wait_record()->event_ms;
 efs_wait_end(&own_wait,NULL);efs_wait_scope_leave(&s);return at;}
int main(void){
 if(getenv("K208_ONLY")){
 /* K208 (B = 1 s): a captured epoch that rises from round to round renews the wait, as a record applied does: the
  * call outlasts several B and ends when a round gets through. */
 reset(1,1);replay_ms=400;epoch_on=1;epoch_step=1;reply_at=20;
 assert(run_scoped(0)==EFS_OK && sends==20 && commits==1 && now>=began+5000);
 /* The same rounds with the epoch unchanged: B after the start, as without the rule. */
 reset(1,1);replay_ms=400;epoch_on=1;epoch_step=0;reply_at=20;
 assert(run_scoped(0)==EFS_ERR_STALE && sends<=4 && !commits && now>=began+1000 && now<began+1500);
 /* No epoch on the records (no captured read view): nothing to compare. */
 reset(1,1);replay_ms=400;reply_at=20;assert(run_scoped(0)==EFS_ERR_STALE && now>=began+1000 && now<began+2000);
 /* The caller's deadline clips a moving epoch. */
 reset(1,1);replay_ms=400;epoch_on=1;epoch_step=1;reply_at=20;assert(run_scoped(2500)==EFS_ERR_STALE && now<3500);
 /* A call without a wait scope keeps its 8 s wall: no scope, no renewal. */
 reset(1,1);replay_ms=400;epoch_on=1;epoch_step=1;reply_at=100;began=now;assert(run()==EFS_ERR_STALE && now>=began+8000 && now<began+9000);
 /* Members that answer with different epochs (5, 6, 5, 6, 5): the marker only rises, so it renews once (after the second round)
  * and the call ends one budget later, not never. */
 reset(1,1);replay_ms=400;epoch_script="56565";reply_at=100;
 assert(run_scoped(0)==EFS_ERR_STALE && sends>=3 && now>=began+1800 && now<began+2600);
 /* A first round has no previous epoch: one round that moves nothing ends at B like the second case. */
 reset(1,1);replay_ms=2000;epoch_on=1;epoch_step=1;reply_at=20;assert(run_scoped(0)==EFS_ERR_STALE && sends==1);
 /* A cancelled record (an interrupt, a kill) ends it at once, the epoch still moving; the caller maps that to EINTR. */
 {reset(1,1);replay_ms=400;epoch_on=1;epoch_step=1;reply_at=100;cancel_at=3;
  began=now;assert(run_scoped(0)==EFS_ERR_STALE && sends==3 && !commits && now<began+1500);}
 /* A handled signal ends a call that waits on a rising epoch at once, as a cancel (EINTR to the caller). */
 {reset(1,1);replay_ms=400;epoch_on=1;epoch_step=1;reply_at=100;signal_at=3;
  struct efs_wait_scope s;efs_wait_scope_enter(&s,0);scoped=1;began=now;
  assert(run()==EFS_ERR_STALE && sends==3 && !commits && efs_wait_cancelled());
  efs_wait_end(&own_wait,NULL);efs_wait_scope_leave(&s);}
 /* Not while the epoch stands still: an ordinary signal does not turn a write into an error (K171). */
 {reset(1,1);replay_ms=400;epoch_on=1;epoch_step=0;reply_at=2;signal_at=1;
  struct efs_wait_scope s;efs_wait_scope_enter(&s,0);scoped=1;
  assert(run()==EFS_OK && commits==1 && !efs_wait_cancelled());
  efs_wait_end(&own_wait,NULL);efs_wait_scope_leave(&s);}
 puts("K208 REPORT loop: a rising captured epoch renews the wait and a signal ends it; an unchanged one, no scope and a cancel do not renew PASS");return 0;}
 reset(0,1);assert(run()==EFS_ERR_STALE);assert(sends==2 && replays==2 && resolves==0);
 assert(remarks==1 && releases==1 && freed==1 && !drops && !commits && !lock_depth && !deadline);
 reset(1,1);reply_at=5;assert(run()==EFS_OK);assert(sends==5 && replays==4 && commits==1 && drops==1 && !remarks);
 /* NET, NO_QUORUM and NOT_FOUND must reset comparison just as BUSY does. */
 int errors[]={EFS_ERR_BUSY,EFS_ERR_NET,EFS_ERR_NO_QUORUM,EFS_ERR_NOT_FOUND,EFS_ERR_NOT_PRIMARY};
 for(unsigned j=0;j<sizeof(errors)/sizeof(errors[0]);j++){
  reset(2,1);transient=errors[j];reply_at=4;assert(run()==EFS_OK);
  assert(sends==4 && replays==2 && !remarks && commits==1 && resolves==1);
 }
 /* An emptied rebuild still sends its inode records once before refusing. */
 reset(5,1);assert(run()==EFS_ERR_STALE);assert(sends==2 && replays==1 && remarks==1 && !resolves && !drops && !commits);
 reset(3,1);assert(run()==EFS_OK);assert(sends==8 && resolves==1 && commits==1 && !remarks);
 reset(4,1);assert(run()==EFS_ERR_IO);assert(sends==1 && resolves==1 && remarks==1 && !commits && !drops);
 reset(0,0);assert(run()==EFS_ERR_STALE);assert(sends==1 && !replays && !pauses && !resolves);
 assert(remarks==1 && releases==1 && freed==1 && !drops && !commits && !deadline);
 /* K170: a replay's budget cut (EFS_ERR_DRAIN_BUDGET) leaves the run unchanged, snapshot
  * retained: from the send loop's STALE round, and from the replay after a resolved PARTIAL. */
 reset(0,1);replay_result=-1000;assert(run()==-1000);
 assert(sends==1 && replays==1 && resolves==1 && remarks==1 && !commits && !drops && !lock_depth && !deadline);
 reset(6,1);replay_result=-1000;assert(run()==-1000);
 assert(sends==8 && replays==1 && resolves==1 && remarks==1 && !commits && !drops && !lock_depth && !deadline);
 /* K171, B = 1 s. STALE rounds whose replays are acknowledged and whose view
  * another writer moves, with nothing of this REPORT applied: B after its
  * start, under a caller's deadline far past it. */
 reset(1,1);replay_ms=400;assert(run_scoped(60000)==EFS_ERR_STALE);
 assert(sends==3 && replays==3 && !resolves && remarks==1 && !commits);
 assert(now>=began+1000 && now<began+1500);
 /* A record applied each round: five rounds, past several B, then the rest. */
 reset(1,6);replay_ms=800;land=31;reply_at=6;assert(run_scoped(0)==EFS_OK);
 assert(sends==6 && replays==5 && commits==1 && now>began+4000);
 /* B after the last record applied, not after the start. */
 reset(1,4);replay_ms=400;land=3;assert(run_scoped(0)==EFS_ERR_STALE);
 assert(landed_at && now>=landed_at+1000 && now<landed_at+1500 && sends==5 && remarks==1);
 /* The caller's deadline still clips it. */
 reset(1,6);replay_ms=800;land=31;assert(run_scoped(2500)==EFS_ERR_STALE && sends==2 && now<3500);
 /* K171 step 3: only a record of this REPORT found applied buys more time, never the length of a round.
  * A round that outlasts B and applied one: exactly one more REPORT, which here finds the rest applied ... */
 reset(1,2);replay_ms=2000;land=1;reply_at=2;assert(run_scoped(0)==EFS_OK && sends==2 && replays==1 && commits==1);
 /* ... or, STALE with its own long round applying nothing, was the last. */
 reset(1,2);replay_ms=2000;land=1;assert(run_scoped(0)==EFS_ERR_STALE && sends==2 && replays==2 && !commits);
 /* A long round that applied nothing, its PUTs acknowledged, ends the call: nothing more is sent. */
 reset(1,1);replay_ms=2000;reply_at=2;assert(run_scoped(0)==EFS_ERR_STALE && sends==1 && replays==1 && remarks==1 && !commits);
 /* A writer that wins every round buys nothing: two rounds applied a record, so three sends. */
 reset(1,4);replay_ms=2000;land=3;assert(run_scoped(0)==EFS_ERR_STALE && sends==3 && replays==3 && remarks==1 && !commits);
 /* A caller's deadline that the replay passed still ends it. */
 reset(1,2);replay_ms=2000;land=1;reply_at=2;assert(run_scoped(2500)==EFS_ERR_STALE && sends==1 && !commits);
 /* A recovery run whose wait is over sends nothing, however the run before it ended: no bound is
  * counted per run. */
 {reset(1,1);reply_at=1;
  struct efs_wait_scope s;efs_wait_scope_enter(&s,0);scoped=1;efs_wait_begin(&own_wait);now+=1000;
  assert(run()!=EFS_OK && !sends && remarks==1);
  efs_wait_end(&own_wait,NULL);efs_wait_scope_leave(&s);}
 /* The long replay of a resolved PARTIAL leaves the wait running only if it found a record applied: what
  * report_dirty_ino_complete asks before the recovery run. */
 for(int landed=0;landed<2;landed++){
  reset(6,2);send_ms=400;replay_ms=2000;land=landed;resolve_rc=EFS_ERR_STALE;
  struct efs_wait_scope s;efs_wait_scope_enter(&s,0);scoped=1;
  assert(run()==EFS_ERR_STALE && resolves==1 && replays==1 && own_wait_expired(&own_wait)==!landed);
  efs_wait_end(&own_wait,NULL);efs_wait_scope_leave(&s);}
 /* After 1 s behind another REPORT and with less than 1 s left no new
  * publication is sent, a first or a rebuilt one; the records stay marked. */
 reset(1,6);replay_ms=800;land=31;waited_ms=1000;assert(run_scoped(4500)==EFS_ERR_BUSY && sends==4 && now<4500);
 reset(1,6);replay_ms=800;land=31;waited_ms=1000;assert(run_scoped(2500)==EFS_ERR_BUSY && sends==1);
 assert(remarks==1 && releases==1 && !resolves && !commits);
 reset(1,1);reply_at=1;waited_ms=1000;assert(run_scoped(1999)==EFS_ERR_BUSY && !sends && !resolves && remarks==1 && releases==1);
 reset(1,1);reply_at=1;waited_ms=1000;assert(run_scoped(2000)==EFS_OK && sends==1 && commits==1);
 /* No deadline is not "no time left". */
 reset(1,1);reply_at=1;waited_ms=1000;assert(run_scoped(0)==EFS_OK && sends==1 && commits==1);
 /* One that did not wait that long sends: its short deadline is its own. */
 reset(1,1);reply_at=1;waited_ms=999;assert(run_scoped(1999)==EFS_OK && sends==1);
 /* A publication already sent is re-sent with less than that: its outcome is
  * learned that way. Sends at 1000, 1401, 1802 and 2203 of an end at 2500. */
 reset(3,1);send_ms=400;resolve_rc=EFS_ERR_IO;waited_ms=1000;deadline=caller_deadline=2500;
 assert(run()==EFS_ERR_IO && sends==4 && resolves==1);
 /* In a scope the lookup gets no wait of its own: it ends where the run's does, B after the start. Sends that
  * used all of B leave it nothing ... */
 reset(3,1);send_ms=400;resolve_rc=EFS_ERR_IO;assert(run_scoped(0)==EFS_ERR_IO);
 assert(resolves==1 && resolve_deadline==began+1000 && resolve_at>=resolve_deadline);
 /* ... one that failed early leaves it the rest, under a caller's deadline far past it ... */
 reset(4,1);send_ms=100;assert(run_scoped(60000)==EFS_ERR_IO);
 assert(resolves==1 && resolve_at<began+500 && resolve_deadline==began+1000);
 /* ... and a nearer deadline of the caller clips it. */
 reset(4,1);send_ms=100;assert(run_scoped(1700)==EFS_ERR_IO && resolves==1 && resolve_deadline==1700);
 /* A record found applied by the replay of a resolved PARTIAL renews the wait. */
 reset(6,2);send_ms=400;land=1;resolve_rc=EFS_ERR_STALE;assert(run_scoped(0)==EFS_ERR_STALE);
 assert(resolves==1 && replays==1 && own_wait.seen_ms==landed_at && landed_at);
 /* K171: a background pass gets no reply. With nobody waiting it goes on to its
  * attempt cap, one receive bound a send; once somebody waited it leaves after
  * the send under way. Its records stay marked, and it sets no end of its own
  * beyond the send. */
 reset(7,3);background=1;began=now;assert(run()==EFS_ERR_BUSY);
 assert(sends==8 && !resolves && !deadline && remarks==1 && releases==1 && !commits && !drops);
 assert(now-began>=8*(EFS_IO_TIMEOUT_MS+1));
 for(int from=1;from<=3;from+=2){
  reset(7,1);background=1;wanted_from=from;assert(run()==EFS_ERR_BUSY);
  assert(sends==from && pauses==from-1 && !deadline && remarks==1 && releases==1 && !commits);}
 /* A caller that starts to wait during the retry pause is not made to wait for one more send. */
 for(int at=1;at<=3;at+=2){
  reset(7,1);background=1;wanted_in_pause=at;assert(run()==EFS_ERR_BUSY);
  assert(sends==at && pauses==at && !deadline && remarks==1 && releases==1 && !commits);}
 reset(3,1);wanted_in_pause=1;assert(run()==EFS_OK && sends==8 && resolves==1);
 /* A caller's deadline is left as it is, and a sync REPORT never leaves for a waiter. */
 reset(7,1);background=1;wanted_from=1;deadline=caller_deadline=5000;assert(run()==EFS_ERR_BUSY && sends==1);
 reset(3,1);wanted_from=1;assert(run()==EFS_OK && sends==8 && resolves==1);
 /* An answered background pass is untouched by a waiter. */
 reset(1,1);background=1;wanted_from=1;reply_at=1;assert(run()==EFS_OK && sends==1 && commits==1 && !deadline);
 /* K211: an id answered aborted is not sent again and nothing is replayed: the same records go under a new id at
  * the BUSY pace, until one applies. */
 if(HAS_ABORTED){
 reset(8,3);aborts=6;assert(run()==EFS_OK && sends==7 && pauses==6 && !replays && resolves==1 && commits==3 && !remarks);
 for(int k=0;k<6;k++)assert(pause_us[k]==EFS_BUSY_PACE_MS(k)*1000u);
 /* These rounds count towards neither cut: after eight of them a BUSY is still asked again. */
 reset(8,1);aborts=8;busy_after=1;assert(run()==EFS_OK && sends==10 && commits==1);
 /* The 8 s budget ends them: BUSY, and no lookup, as no id of theirs may have applied. */
 reset(8,1);aborts=99;send_ms=2000;began=now;assert(run()==EFS_ERR_BUSY && sends==4 && !resolves && !replays);
 assert(remarks==1 && releases==1 && !commits && !drops && !deadline && now>=began+8000);
 /* A wait scope's end does too; an aborted answer is no applied record. */
 reset(8,1);aborts=99;send_ms=400;assert(run_scoped(0)==EFS_ERR_BUSY && sends==3 && !resolves);
 assert(now>=began+1000 && now<began+1500);
 /* A background pass stops at the third, and at once for a caller waiting for the file. */
 reset(8,1);background=1;aborts=99;assert(run()==EFS_ERR_BUSY && sends==3 && pauses==2 && !resolves && remarks==1);
 reset(8,1);background=1;aborts=99;wanted_from=1;assert(run()==EFS_ERR_BUSY && sends==1 && !pauses);
 reset(8,1);background=1;aborts=99;wanted_in_pause=1;assert(run()==EFS_ERR_BUSY && sends==1 && pauses==1);
 /* A caller's pace starts again after a replayed round: its records are as old as the pause before them, so at the
  * top pace every resend is STALE. A run of aborted answers still climbs. */
 reset(9,3);script="AAAASAAA";assert(run()==EFS_OK && sends==9 && replays==1 && pauses==8);
 for(int k=0;k<4;k++)assert(pause_us[k]==EFS_BUSY_PACE_MS(k)*1000u);
 for(int k=5;k<8;k++)assert(pause_us[k]==EFS_BUSY_PACE_MS(k-5)*1000u);
 /* A background pass counts every one: it stops at the third, replays between them or not. */
 reset(9,3);background=1;script="AASAAAAA";assert(run()==EFS_ERR_BUSY && sends==4 && replays==1);
 /* The lookup's own resend told "aborted": handled as STALE, the snapshot replayed. */
 reset(3,1);resolve_rc=EFS_ERR_REPORT_ABORTED;assert(run()==EFS_ERR_STALE && resolves==1 && replays==1 && !commits);
 }
 /* K500/K514 through the real loop and its real rebuild, for a record without a span (a whole write() replayed once
  * is one: it carries its upload's base) and for a span record. The view moves every round. */
 for(int span=0;span<2;span++){
  /* loses on its own every round: given up after two such rounds. The first round here carries no verdict, as one
   * built on its own base, so the give-up is at the rebuild after the third */
  reset(1,1);own_base=1;own_span=span;reply_at=8;run();assert(stuck==1 && stuck_at==3 && sends<8 && drops);
  /* two rounds lost with its unit, then the row moves: nothing was its own loss, it is sent again and applies */
  reset(1,1);own_base=1;own_span=span;unit_rounds=2;reply_at=4;assert(run()==EFS_OK && sends==4 && !stuck && commits==1);
 }
 /* An applied publication is the operation's progress; inode records alone are not. */
 assert(stamped(0,1)>=5000);
 assert(!stamped(0,0));
 puts("K171 REPORT in a wait scope: B after the last records applied, replays and other writers renew nothing PASS");
 puts("K122 production REPORT loop: constant/moving/reset/inode refusal and ownership PASS");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k122-loop-') as d:
    p = Path(d)/'test.c'
    code = code.replace('HAS_CLAIM', '1' if claim else '0')
    code = code.replace('HAS_ABORTED', '1' if 'EFS_ERR_REPORT_ABORTED' in loop else '0')
    p.write_text(code)
    if os.environ.get('K122_HARNESS_DIR'):
        saved = Path(os.environ['K122_HARNESS_DIR'])
        saved.mkdir(parents=True, exist_ok=True)
        (saved/'harness.c').write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc')) + cflags() + ['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra',
        '-Wno-misleading-indentation','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),
        '-DEFS_WAIT_B_MS=1000u','-DEFS_WAIT_HOOKS',str(root/'src/client/progress.c'),
        str(p),'-o',str(Path(d)/'test')],check=True)
    subprocess.run(wrap() + [str(Path(d)/'test')],check=True)
