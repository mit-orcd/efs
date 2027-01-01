#!/usr/bin/env python3
"""Actual outer PUT retry loop: no sleeps, reprobes or retries past ownership budget.
K171: in a wait scope a BUSY member does not use up the 128 attempts; the PUT ends
EFS_WAIT_B_MS after its own last acknowledgement (stepped clock, real progress.c).
T1: resume an already admitted PUT with its original placement, ticket and wait.
K387, scenarios red until write.c waits for a member that is only halted or full (argument: two_stopped,
two_stopped_flapping, flapping_forever, one_killed, writer_killed). The wait is a STUB of efs_client_nodes_wait_answer's contract
(1: a member answered; 0: none left to wait for, or the budget ran out; EFS_ERR_BUSY: the writer was killed), so
these prove what write.c does with it, not the helper (tests/test_node_probe_exchange.py wait_answer)."""
from pathlib import Path
import os,subprocess,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import sanitize_env
root=Path(__file__).resolve().parents[1];current=(root/'src/client/write.c').read_text()
s=Path(os.environ.get('PUT_RETRY_SOURCE',root/'src/client/write.c')).read_text()
def fn(name):
 text=current if name=='put_quota_has_spares' else s
 a=text.index(name+'(');a=text.rfind('\n',0,a)+1;return text[a:text.index('\n}',a)+2]
code=r'''
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "put_phase.h"
#include "progress.h"
#include "put_full.h" /* K176: PUT_FULL_ASK_MS */
#include "degraded_reason.h"
void efs_degraded_count(int failed){(void)failed;} /* unmount totals: not modeled */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
static struct {uint32_t node_count;struct {efs_node_id_t id;} nodes[EFS_MAX_NODES];} g_client;
static uint64_t blocked_down,blocked_full,blocked_away;
static int node_is_full(efs_node_id_t n){return !!(blocked_full&(1ull<<n));}
static int node_is_away(efs_node_id_t n){return !!(blocked_away&(1ull<<n));}
__thread uint64_t efs_put_snap_order; /* K122: the snapshot order the caller sets */
static uint64_t deadline;static unsigned calls,admits,releases,invalidations,reprobes;static efs_node_id_t admitted_on[8];static unsigned fulls,spare_left;static int full_slot=-1;static int terminal=EFS_ERR_NET;static int recover_busy,hard_fail,admit_rc;
/* stepped != 0: the clock of the scoped cases, which only sleeps advance. */
static uint64_t stepped;
uint64_t efs_wait_now_ms(void){struct timespec t;if(stepped)return stepped;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
int efs_wait_sleep(pthread_cond_t *cv,pthread_mutex_t *mu,uint64_t until){(void)cv;(void)mu;(void)until;abort();}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
static int test_usleep(unsigned us){if(stepped){stepped+=us/1000;return 0;}return usleep(us);}
#define usleep test_usleep
static uint64_t report_clock_ms(void){return efs_wait_now_ms();}
static unsigned ack_at,sibling,attempt_ms;static uint64_t acked_ms,seen_deadline;
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int efs_client_rpc_past_deadline(void){return deadline&&report_clock_ms()>=deadline;}
static int efs_client_put_admit(efs_ino_t ino,uint32_t ci,const efs_node_id_t nodes[3],const uint8_t checksums[3][EFS_SUM_SIZE],uint32_t len,uint32_t off,uint32_t dlen,struct efs_put_ticket *t)
{(void)checksums;assert(ino==1&&!ci&&len==1&&!off&&!dlen&&(nodes[2]==3||nodes[2]==4)&&(deadline||efs_wait_current()));admitted_on[admits%8]=nodes[2];admits++;if(admit_rc)return admit_rc;memset(t,0,sizeof(*t));t->ino=ino;t->order=321;t->object=77;t->id.seq=admits;memcpy(t->nodes,nodes,12);return EFS_OK;}
static void efs_client_put_release(uint64_t seq,int landed){assert(seq==admits&&!landed);releases++;}
/* K34: down_third marks member 3 down in this client; reprobe_ok says
 * whether it answers a probe. */
static int down_third,reprobe_ok;static unsigned probes;
/* K387: members 2 and 3 as bits. stopped: halted, marked silent, may answer; gone: refused. */
static uint64_t heldcap;static int soft_once;static uint64_t atcap,stopped,gone,cont_at,kill_at,kill_bits,cancel_at;static int flaps;static unsigned waits;
static struct efs_wait_scope *writer;
#define NO_TWO_ACKS (((stopped|gone)&12)==12)
__attribute__((unused)) int efs_client_nodes_wait_answer(const efs_node_id_t *nodes,int n,struct efs_wait *w)
{(void)nodes;(void)n;waits++;
 for(;;){
  if(cancel_at&&stepped>=cancel_at){cancel_at=0;efs_wait_cancel(&writer->own);}
  if(efs_wait_cancelled())return EFS_ERR_BUSY;
  if(kill_at&&stepped>=kill_at){kill_at=0;stopped&=~kill_bits;gone|=kill_bits;}
  if(!stopped&&!atcap)return 0;
  if(cont_at&&stepped>=cont_at){stopped=0;atcap=0;cont_at=0;return 1;}
  if((deadline&&efs_wait_now_ms()>=deadline)||(efs_wait_current()&&efs_wait_now_ms()>=efs_wait_until(w,NULL)))return 0;
  stepped+=50;
 }
}
/* K106: the per-operation silent-declaration mark (the real one is node_cache.c's, tested in test_node_waiter_cut.py). */
static __thread int op_mark3;
static void efs_client_op_silent_mark(efs_node_id_t n){if(n==3)op_mark3=1;}
static int efs_client_op_silent(efs_node_id_t n){return n==3&&op_mark3;}
static void efs_client_op_silent_clear(void){op_mark3=0;}
static int silent_dial,mark_once;static unsigned dials3;
static int efs_client_node_is_down(efs_node_id_t n){return (down_third && n==3)||((stopped|gone)&(1ull<<n))||!!(blocked_down&(1ull<<n));}
/* K387: atcap members (bits) are not down and give no connection */
__attribute__((unused)) static int efs_client_node_full_unheld(efs_node_id_t n){return !!((atcap&~heldcap)&(1ull<<n));}
static int efs_client_node_reprobe(efs_node_id_t n){assert(n==3);probes++;if(reprobe_ok)down_third=0;return reprobe_ok;}
static int two_full;
static void node_note_full(efs_node_id_t n){assert(n==3||(two_full&&n==2));fulls++;}
static int says_full; /* K176: member 3's latest answer to this client says full */
static __attribute__((unused)) int put_full_member(efs_node_id_t n){return says_full&&n==3;}
/* K176: the members' full verdict (put_full.h, tests/test_k176_full_verdict.c): final from attempt final_at on. */
static unsigned final_at;
static __thread uint64_t g_put_refusals; /* the refusals this thread's PUTs read */
static int cluster_full,final_full; /* no stripe by the latest answers / by final verdicts */
static int put_full_cluster(int refused){return final_full||(refused&&cluster_full);}
static unsigned kept;static void put_full_stored(void){kept++;} /* a chunk was stored */
static unsigned quota_notices, quota_waiting;
static int put_win_quota(efs_ino_t ino, uint32_t ci, uint64_t seq, int final)
{
    assert(ino == 1 && ci == 0 && seq == 321 && two_full);
    quota_notices += final;
    return quota_waiting;
}
static int put_full_slots_final(const efs_node_id_t *n,uint32_t mask){(void)n;assert(mask);return final_at&&calls>=final_at;}
static unsigned backs;static void node_note_back(efs_node_id_t n){(void)n;backs++;}
/* B5: a full member's slot moves to the spare (node 4) while one is left. */
static unsigned aways,stripes,drops;static int stripe_rc=EFS_OK,degrade_hard;
static void node_note_away(efs_node_id_t n){assert(n>=1&&n<=3);aways++;} /* K585: also the failed ones of a PUT under two acks */
static void reroute_untried_fragments(efs_ino_t i,uint32_t c,efs_node_id_t *n,uint32_t avoid){(void)i;(void)c;(void)avoid;if((fulls||aways)&&spare_left&&n[2]==3){n[2]=4;spare_left--;}}
/* K35: every acknowledged object is recorded with its acknowledgements. */
static unsigned held; /* fragments the last recorded stripe has an acknowledgement for */
static int efs_client_stripe_note(const struct efs_put_ticket *t,const uint64_t *seq,const uint64_t *epoch,const uint64_t *ack)
{(void)ack;assert(t->object==77);held=0;for(unsigned i=0;i<3;i++){assert(seq[i]?epoch[i]==9:!epoch[i]);held+=!!seq[i];}stripes++;return stripe_rc;}
static void efs_client_degraded_drop(efs_ino_t ino,uint32_t ci,uint64_t gen){assert(ino==1&&!ci&&gen==77);drops++;}
static void efs_client_conn_invalidate_node(efs_node_id_t n){(void)n;invalidations++;}
static void efs_client_nodes_force_reprobe(void){reprobes++;}
const char *efs_strerror(int rc){(void)rc;return "injected";}
/* W154: degrade=1 leaves fragment 2 unacknowledged on the OK attempt. */
static int degrade,note_rc=EFS_OK;static unsigned notes,logs;static uint32_t noted_mask;
/* K34: busy_third>0 makes member 3 answer BUSY on that many OK attempts. */
static int busy_third,quota_recover_after;
/* K385: attempt 1 fails hard on member 3 and marks it down (the reprobe path, not the K35 resend);
 * with flap==2 the retry after the reprobe fails hard too. */
static int flap;
static int dgobj_note(efs_ino_t ino,uint32_t ci,uint64_t gen,uint32_t mask)
{(void)ino;(void)ci;assert(gen==77);notes++;noted_mask=mask;return note_rc;}
static void degraded_ack_log(efs_ino_t ino,uint32_t ci,uint64_t gen,const efs_node_id_t *nodes,int fi,const char *why)
{(void)ino;(void)ci;(void)gen;(void)nodes;assert(fi==2&&why&&!strncmp(why,"why=",4));logs++;}
static void degraded_why(int failed,char *buf,size_t cap){snprintf(buf,cap,"why=%d",failed);}
static int put_fragments_parallel_once(const struct efs_put_ticket *t,const uint8_t **fragments,int *failed,int *acked,int *quota,uint64_t *seq,uint64_t *epoch,uint64_t *pos)
{(void)pos;(void)fragments;assert(t->object==77&&t->id.seq==admits);assert((deadline||efs_wait_current())&&acked&&quota&&seq&&epoch);calls++;seen_deadline=deadline;
 if(sibling)efs_wait_event(); /* another PUT of the same operation advances */
 if(flap){unsigned bad=t->nodes[2]==3&&(calls==1||flap==2);if(calls==1)down_third=1;
  for(unsigned i=0;i<3;i++){failed[i]=bad&&i==2;if(!failed[i]){acked[i]=1;seq[i]=calls*3+i+1;epoch[i]=9;}}return EFS_OK;}
 if(stepped)stepped+=attempt_ms;
 if(flaps&&!(stopped|gone)){flaps--;stopped=12;cont_at=stepped+1000;}
 if(soft_once){soft_once=0;acked[0]=1;seq[0]=calls*3+1;epoch[0]=9;failed[1]=failed[2]=1;return EFS_ERR_NO_QUORUM;}
 if(NO_TWO_ACKS||(((atcap&~heldcap)|stopped|gone)&12)==12){usleep(5000);if(!acked[0]){acked[0]=1;seq[0]=calls*3+1;epoch[0]=9;}failed[1]=failed[2]=1;return EFS_ERR_NO_QUORUM;}
 if((degrade_hard||busy_third||mark_once)&&t->nodes[2]==3){dials3++;if(silent_dial)efs_client_op_silent_mark(3);}for(unsigned i=0;i<3;i++)failed[i]=hard_fail||(degrade_hard&&i==2&&t->nodes[2]==3)?1:2;usleep(5000);
 int rc=recover_busy && calls>2 ? EFS_OK : terminal;
 if(ack_at && calls==ack_at){acked[0]=1;seq[0]=calls*3+1;epoch[0]=9;acked_ms=report_clock_ms();}
 /* two_full: slots 1 and 2 refuse as full, the attempt's own QUOTA. */
 if(two_full && (!quota_recover_after || calls<=(unsigned)quota_recover_after)){quota[1]=quota[2]=1;g_put_refusals++;return EFS_ERR_QUOTA;}
 /* full_slot: that member refuses as full after the other two ACK. */
 if(full_slot>=0 && t->nodes[full_slot]==3 && (!quota_recover_after || calls<=(unsigned)quota_recover_after)){for(unsigned i=0;i<3;i++){if((int)i==full_slot){quota[i]=1;failed[i]=0;g_put_refusals++;}else if(!acked[i]){acked[i]=1;seq[i]=calls*3+i+1;epoch[i]=9;}}return EFS_OK;}
 /* Acks from an earlier attempt of the same object still count. */
 if(rc==EFS_OK)for(unsigned i=0;i<3;i++)if(!degrade||i!=2||t->nodes[2]!=3){acked[i]=1;seq[i]=calls*3+i+1;epoch[i]=9;}
 if(rc==EFS_OK && busy_third){busy_third--;failed[2]=3;if(!busy_third){acked[2]=1;seq[2]=calls*3+3;epoch[2]=9;}}
 return rc;}
'''+fn('report_retry_pause')+fn('static int degraded_record')+fn('put_quota_has_spares')+(fn('own_wait_expired') if 'own_wait_expired(' in s else '')+fn('put_fragments_parallel_run')+fn('put_fragments_parallel_body')+fn('efs_client_put_fragments_parallel')+r'''
#define PUT(t) efs_client_put_fragments_parallel(1,0,nodes,fragments,1,checksums,0,0,t)
/* K387: one PUT from a fresh stepped clock inside a wait scope (or, scoped==0, under a 30 s deadline). */
static int k387(int scoped,uint64_t st,uint64_t go,unsigned cont_ms,unsigned kill_ms,uint64_t kill,unsigned cancel_ms,uint64_t *took)
{
 efs_node_id_t nodes[3]={1,2,3};const uint8_t *fragments[3]={0};const uint8_t checksums[3][EFS_SUM_SIZE]={{0}};struct efs_put_ticket t;
 struct efs_wait_scope scope;stepped+=1000000;uint64_t from=stepped;
 stopped=st;gone=go;cont_at=cont_ms?from+cont_ms:0;kill_at=kill_ms?from+kill_ms:0;kill_bits=kill;cancel_at=cancel_ms?from+cancel_ms:0;
 terminal=EFS_OK;calls=0;waits=0;deadline=scoped?0:from+EFS_WAIT_B_MS;
 if(scoped){efs_wait_scope_enter(&scope,0);writer=&scope;}
 int rc=PUT(&t);
 if(scoped)efs_wait_scope_leave(&scope);
 *took=stepped-from;stopped=gone=0;deadline=0;
 printf("K387 unit: rc=%d after %llu ms, attempts=%u, waits=%u\n",rc,(unsigned long long)*took,calls,waits);fflush(stdout);
 return rc;
}
int main(int argc,char **argv){
 efs_node_id_t nodes[3]={1,2,3};const uint8_t *fragments[3]={0};const uint8_t checksums[3][EFS_SUM_SIZE]={{0}};struct efs_put_ticket t;
 for(unsigned i=0;i<5;i++)g_client.nodes[i].id=i+1;
 if(argc>1){uint64_t took;g_client.node_count=3;
  if(!strcmp(argv[1],"two_stopped")){
   for(int scoped=1;scoped>=0;scoped--){int rc=k387(scoped,12,0,20000,0,0,0,&took);
    assert(rc==EFS_OK&&took>=20000&&took<21000&&"two members halted, continued at 20 s: the put waits and succeeds");}
  }else if(!strcmp(argv[1],"two_full")){
   atcap=12;int rc=k387(1,0,0,20000,0,0,0,&took);
   assert(rc==EFS_OK&&took>=20000&&took<21000&&calls==2&&"two members at their cap, one answers at 20 s: the put waits and succeeds");
  }else if(!strcmp(argv[1],"two_full_held")){
   /* at their cap but both held: one reply lost is retried at once, not waited out */
   atcap=heldcap=12;soft_once=1;int rc=k387(1,0,0,0,0,0,0,&took);
   assert(rc==EFS_OK&&calls==2&&waits==0&&took<1000&&"two members at their cap with held connections: no wait");
  }else if(!strcmp(argv[1],"one_down_one_full")){
   /* one marked down, one at its cap with nothing held, one fine: one usable, wait for the full one and store */
   atcap=8;int rc=k387(1,0,4,20000,0,0,0,&took);atcap=0;
   assert(rc==EFS_OK&&took>=20000&&took<21000&&calls==2&&waits==1&&"one down, one full: the put waits for the full one");
  }else if(!strcmp(argv[1],"two_stopped_flapping")){
   flaps=6;int rc=k387(1,12,0,1000,0,0,0,&took);
   assert(rc==EFS_OK&&calls>=8&&"answers that do not yet complete the stripe are not counted attempts");
  }else if(!strcmp(argv[1],"flapping_forever")){
   /* it answers every probe and acknowledges no fragment: one budget, not one per answer */
   flaps=1000000;int rc=k387(1,12,0,1000,0,0,0,&took);flaps=0;
   assert(rc==EFS_ERR_NO_QUORUM&&took>=EFS_WAIT_B_MS&&took<EFS_WAIT_B_MS+1100&&"a flapping member ends after one budget");
  }else if(!strcmp(argv[1],"one_killed")){
   int rc=k387(1,4,8,0,5000,4,0,&took);
   assert(rc==EFS_ERR_NO_QUORUM&&took>=5000&&took<6100&&"the last member waited for is killed: EIO soon after");
   degrade=1;rc=k387(1,12,0,20000,5000,8,0,&took);degrade=0;
   assert(rc==EFS_OK&&took>=20000&&took<21000&&"one of two halted members killed: the put still waits for the other");
  }else if(!strcmp(argv[1],"writer_killed")){
   unsigned r0=reprobes;int rc=k387(1,12,0,0,0,0,5000,&took);
   assert(rc==EFS_ERR_BUSY&&took>=5000&&took<5100&&calls==1&&reprobes==r0&&"a killed writer leaves at once, with no further attempt");
  }else return 2;
  return 0;
 }
 g_client.node_count=3;assert(!put_quota_has_spares(nodes,4));
 g_client.node_count=4;assert(put_quota_has_spares(nodes,4)&&!put_quota_has_spares(nodes,3));
 g_client.node_count=5;assert(put_quota_has_spares(nodes,3));
 blocked_down=1ull<<4;assert(!put_quota_has_spares(nodes,3));blocked_down=0;
 blocked_full=1ull<<5;assert(!put_quota_has_spares(nodes,3));blocked_full=0;
 blocked_away=1ull<<4;assert(!put_quota_has_spares(nodes,3));blocked_away=0;
 g_client.node_count=3;
 uint64_t start=report_clock_ms();deadline=start;
 /* An expired budget admits nothing and sends nothing. */
 assert(PUT(&t)==EFS_ERR_BUSY);
 assert(!calls&&!admits&&!releases&&!t.object);
 start=report_clock_ms();deadline=start+15;
 assert(PUT(&t)==EFS_ERR_BUSY);
 assert(calls==1&&admits==1&&releases==1&&t.object==77&&!invalidations&&!reprobes&&report_clock_ms()-start<100);
 calls=0;terminal=EFS_ERR_QUOTA;deadline=report_clock_ms()+100;
 assert(PUT(&t)==EFS_ERR_QUOTA && calls==1 && releases==2);
 /* A refused ticket is terminal: never resent under the same ticket. */
 calls=0;terminal=EFS_ERR_STALE;deadline=report_clock_ms()+100;
 assert(PUT(&t)==EFS_ERR_STALE && calls==1 && releases==3);
 /* Success leaves the ticket to the caller's table update. */
 calls=0;terminal=EFS_OK;deadline=report_clock_ms()+100;
 assert(PUT(&t)==EFS_OK && calls==1 && releases==3);
 calls=0;terminal=EFS_ERR_BUSY;recover_busy=1;deadline=report_clock_ms()+500;unsigned before=admits;
 assert(PUT(&t)==EFS_OK);
 assert(calls==3&&admits==before+1&&!invalidations&&!reprobes);
 calls=0;recover_busy=0;deadline=report_clock_ms()+80;
 start=report_clock_ms();
 assert(PUT(&t)==EFS_ERR_BUSY);
 assert(calls<=2&&!invalidations&&!reprobes&&report_clock_ms()-start<150);
 calls=0;terminal=EFS_ERR_NET;hard_fail=1;deadline=report_clock_ms()+2000;before=admits;
 assert(PUT(&t)==EFS_ERR_NET);
 assert(calls==4&&admits==before+1&&invalidations==12&&!reprobes);
 hard_fail=0;invalidations=0;
 /* W154: a two-fragment success is recorded and logged; an unrecordable
  * one fails the write and gives its ticket up. */
 calls=0;terminal=EFS_OK;degrade=1;deadline=report_clock_ms()+100;
 assert(PUT(&t)==EFS_OK);
 assert(calls==1&&notes==1&&noted_mask==4&&logs==1);
 calls=0;note_rc=EFS_ERR_NOMEM;deadline=report_clock_ms()+100;before=releases;
 assert(PUT(&t)==EFS_ERR_NOMEM);
 assert(notes==2&&logs==1&&releases==before+1);
 degrade=0;note_rc=EFS_OK;
 calls=0;terminal=EFS_OK;deadline=report_clock_ms()+100;
 assert(PUT(&t)==EFS_OK&&notes==2);
 /* K34: two acks and a BUSY third member is not a degraded stripe: the
  * missing fragment is resent until stored, and a budget that runs out
  * fails the write rather than acknowledging two fragments. */
 calls=0;degrade=1;busy_third=3;deadline=report_clock_ms()+1000;
 assert(PUT(&t)==EFS_OK&&calls==3&&notes==2&&logs==1);
 calls=0;busy_third=1000;deadline=report_clock_ms()+120;before=releases;
 assert(PUT(&t)==EFS_ERR_BUSY&&notes==2&&logs==1&&releases==before+1&&calls<=4);
 busy_third=0;
 /* K34: a third member skipped only by a stale down-mark is probed once
  * before the stripe is acknowledged degraded naming it. */
 calls=0;down_third=1;reprobe_ok=1;deadline=report_clock_ms()+1000;unsigned n0=notes;
 assert(PUT(&t)==EFS_OK&&probes==1&&calls==2&&notes==n0+1);
 calls=0;down_third=1;reprobe_ok=0;probes=0;deadline=report_clock_ms()+1000;
 assert(PUT(&t)==EFS_OK&&probes==1&&calls==1&&notes==n0+2);
 down_third=0;degrade=0;
 /* An admission failure sends nothing. */
 calls=0;admit_rc=EFS_ERR_FENCED;deadline=report_clock_ms()+100;
 assert(PUT(&t)==EFS_ERR_FENCED && !calls);admit_rc=0;
 calls=0;terminal=EFS_ERR_QUOTA;deadline=0;
 assert(PUT(&t)==EFS_ERR_QUOTA && calls==1 && !deadline);
 /* K176: only a stored chunk is told to the verdict */
 calls=0;terminal=EFS_OK;deadline=report_clock_ms()+100;{unsigned k=kept;assert(PUT(&t)==EFS_OK&&kept==k+1);
 calls=0;terminal=EFS_ERR_QUOTA;assert(PUT(&t)==EFS_ERR_QUOTA&&kept==k+1);}
 /* B5: one full member is never a degraded acknowledgement. With a spare
  * the object is placed again (new ticket, the refused one released) and
  * stored on three members; without one the write is QUOTA (ENOSPC). */
 g_client.node_count=4;calls=0;terminal=EFS_OK;full_slot=2;spare_left=1;fulls=0;aways=0;before=admits;unsigned rel=releases,nb=notes;
 deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK);
 assert(admits==before+2&&admitted_on[before%8]==3&&admitted_on[(before+1)%8]==4);
 assert(releases==rel+1&&fulls==1&&notes==nb&&nodes[2]==4&&t.nodes[2]==4);
 g_client.node_count=3;nodes[2]=3;calls=0;fulls=0;spare_left=0;before=admits;rel=releases;
 deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_ERR_QUOTA);
 /* not final: one paced resend after another (5 ms attempt, 50 ms pause) until the deadline */
 assert(admits==before+1&&releases==rel+1&&!fulls&&notes==nb&&nodes[2]==3&&calls>1&&calls<=10);
 /* a final verdict ends it: no resend */
 calls=0;final_at=1;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_ERR_QUOTA&&calls==1);
 final_at=0;
 /* Reclaim returns space: retain the same ticket and prior ACKs, with
  * no new object, no degraded acknowledgement and no deadline renewal. */
 calls=0;quota_recover_after=2;before=admits;rel=releases;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK&&calls==3&&admits==before+1&&releases==rel&&notes==nb);
 quota_recover_after=0;
 /* K176: it said "full", then gives no answer to a resend before the call ends (failed 2, the local budget): still a
  * full member, never a degraded acknowledgement. */
 degrade=1;nodes[2]=3;calls=0;quota_recover_after=1;rel=releases;nb=notes;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_ERR_QUOTA&&notes==nb&&releases==rel+1&&calls>1);
 /* with no deadline the unanswered resends are bounded by the 128 attempts */
 {struct efs_wait_scope scope;uint64_t was=stepped;stepped=500000;efs_wait_scope_enter(&scope,0);
 calls=0;deadline=0;nb=notes;assert(PUT(&t)==EFS_ERR_QUOTA&&notes==nb&&calls>1&&calls<=129);
 efs_wait_scope_leave(&scope);stepped=was;deadline=0;}
 quota_recover_after=0;full_slot=-1;
 /* the same when the "full" answer went to another PUT of this client */
 says_full=1;calls=0;nb=notes;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_ERR_QUOTA&&notes==nb);
 /* a member marked down is an outage even if its last answer was "full" */
 down_third=1;reprobe_ok=0;calls=0;nb=notes;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK&&notes==nb+1);down_third=0;
 /* it said "full" and then failed hard: an outage, the degraded acknowledgement stands (D40) */
 full_slot=2;quota_recover_after=1;degrade_hard=1;calls=0;nb=notes;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK&&notes==nb+1);
 /* K176, as it behaves today: a live full member that gives no answer within one attempt's 2 s wait while the call has
  * time looks the same (failed 1, tests/test_put_reply_deadline.py). Three attempts: its "full", the resend of the
  * quota wait, the one resend on a fresh connection. Then the PUT succeeds with two of the three fragments. */
 nodes[2]=3;calls=0;nb=notes;{unsigned inv0=invalidations,lg0=logs,st0=stripes;deadline=report_clock_ms()+30000;
 assert(PUT(&t)==EFS_OK&&calls==3&&invalidations==inv0+1&&!efs_client_rpc_past_deadline());
 assert(stripes==st0+1&&held==2&&notes==nb+1&&noted_mask==4&&logs==lg0+1);}
 says_full=0;quota_recover_after=0;full_slot=-1;degrade=0;degrade_hard=0;aways=0;
 /* K35: a member that failed hard on a two-fragment acknowledgement: with
  * a spare the object is placed again there (new ticket, the degraded one
  * released, never recorded degraded) and stored on three; without one
  * the degraded acknowledgement stands. Either way the stored object is
  * recorded for fsync, and an unrecordable one fails the write. */
 calls=0;terminal=EFS_OK;degrade=1;degrade_hard=1;spare_left=1;aways=0;fulls=0;before=admits;rel=releases;
 unsigned st=stripes,dr=drops,inv=invalidations,lg=logs;nb=notes;deadline=report_clock_ms()+500;
 /* Only node 3 is dead: the object placed again on node 4 is a full stripe. */
 assert(PUT(&t)==EFS_OK);
 assert(aways==1&&admits==before+2&&releases==rel+1&&drops==dr&&nodes[2]==4&&t.nodes[2]==4);
 /* Placed again: never recorded or announced as degraded. */
 assert(stripes==st+1&&notes==nb&&logs==lg);
 /* The missing fragment was sent once more on a fresh connection first. */
 assert(calls==3&&invalidations==inv+1);
 nodes[2]=3;calls=0;spare_left=0;aways=0;before=admits;rel=releases;st=stripes;dr=drops;inv=invalidations;
 deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK);
 assert(aways==1&&admits==before+1&&releases==rel&&drops==dr&&nodes[2]==3&&stripes==st+1&&notes==nb+1&&logs==lg+1);
 assert(calls==2&&invalidations==inv+1);

 /* K385: the mask describes the final attempt only. (a) the retry after the reprobe is acknowledged by all
  * three: a whole stripe, not recorded degraded, no rebuild queued, member 3 not marked away, not placed again
  * even with a spare. (b) the retry fails too: degraded as before, placed again where a spare exists. */
 for(int spare=0;spare<2;spare++){
  g_client.node_count=spare?4:3;
  nodes[2]=3;calls=0;probes=0;reprobe_ok=1;aways=0;spare_left=spare;flap=1;before=admits;rel=releases;nb=notes;lg=logs;
  deadline=report_clock_ms()+500;
  assert(PUT(&t)==EFS_OK&&calls==2&&probes==1);
  assert(held==3&&notes==nb&&logs==lg&&!aways&&admits==before+1&&releases==rel&&nodes[2]==3);
  nodes[2]=3;calls=0;probes=0;aways=0;spare_left=spare;flap=2;before=admits;nb=notes;lg=logs;
  deadline=report_clock_ms()+500;
  assert(PUT(&t)==EFS_OK&&probes==1&&aways==1);
  if(spare)assert(admits==before+2&&nodes[2]==4&&held==3&&notes==nb&&logs==lg);
  else assert(admits==before+1&&nodes[2]==3&&held==2&&notes==nb+1&&noted_mask==4&&logs==lg+1&&calls==3); /* the K35 resend still runs */
 }
 flap=0;down_third=0;g_client.node_count=3;nodes[2]=3;spare_left=0;aways=0;

 /* K106 round 7: a member whose declaration stayed silent for the whole bound marks THIS operation: the K35 resend
  * (a second whole bound inside the same put window) is skipped and the stripe takes the degraded path at once. */
 degrade=1;degrade_hard=1;spare_left=0;aways=0;fulls=0;nodes[2]=3;
 calls=0;dials3=0;silent_dial=1;before=admits;inv=invalidations;n0=notes;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK&&calls==1&&dials3==1&&invalidations==inv&&notes==n0+1&&admits==before+1);
 assert(!efs_client_op_silent(3)); /* cleared at the return */
 /* the next operation on this thread dials and resends as before (the mark did not survive) */
 silent_dial=0;calls=0;dials3=0;n0=notes;inv=invalidations;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK&&calls==2&&dials3==2&&invalidations==inv+1&&notes==n0+1);
 /* a mark left on this thread by a dial outside any PUT does not reach the next PUT either */
 efs_client_op_silent_mark(3);calls=0;dials3=0;inv=invalidations;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK&&calls==2&&dials3==2&&invalidations==inv+1);
 /* with a spare: placed again on node 4 in the same call, node 3 not dialled again */
 silent_dial=1;spare_left=1;g_client.node_count=4;nodes[2]=3;calls=0;dials3=0;aways=0;st=stripes;nb=notes;deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_OK&&dials3==1&&aways==1&&nodes[2]==4&&stripes==st+1&&notes==nb);
 g_client.node_count=3;nodes[2]=3;spare_left=0;aways=0;
 /* the later consultations read the mark too: a stale-marked-down member is not reprobed (a dial), a BUSY resend is not looped */
 down_third=1;reprobe_ok=1;probes=0;calls=0;dials3=0;silent_dial=1;mark_once=1;n0=notes;deadline=report_clock_ms()+500;
 degrade_hard=0;degrade=1;
 assert(PUT(&t)==EFS_OK&&probes==0&&calls==1&&notes==n0+1);
 mark_once=0;down_third=0;
 /* a BUSY reply comes on a working connection: the mark saves no dial there, so the K34 resend still runs with the
  * mark set (three attempts, the third answers), nothing is acknowledged degraded; and a budget that runs out fails */
 degrade_hard=0;degrade=1;busy_third=3;silent_dial=1;calls=0;dials3=0;n0=notes;deadline=report_clock_ms()+1000;
 assert(PUT(&t)==EFS_OK&&calls==3&&notes==n0);
 busy_third=1000;calls=0;n0=notes;deadline=report_clock_ms()+120;
 assert(PUT(&t)==EFS_ERR_BUSY&&notes==n0&&calls>=2);
 busy_third=0;silent_dial=0;degrade=0;degrade_hard=0;
 degrade=0;degrade_hard=0;stripe_rc=EFS_ERR_BUSY;calls=0;rel=releases;dr=drops;
 deadline=report_clock_ms()+500;
 assert(PUT(&t)==EFS_ERR_BUSY&&releases==rel+1&&drops==dr+1);
 stripe_rc=EFS_OK;
 /* K171. One pass: a 5 ms attempt and a 50 ms pause, so B is about 545 of them. */
#define ENDS_B_AFTER(from) (stepped-(from)>=EFS_WAIT_B_MS && stepped-(from)<EFS_WAIT_B_MS+100)
 stepped=1000000;full_slot=-1;
 /* K176: another PUT's recent refusal says nothing about this one: BUSY and NET keep their name. */
 cluster_full=1;terminal=EFS_ERR_BUSY;calls=0;deadline=stepped+100;
 assert(PUT(&t)==EFS_ERR_BUSY&&calls);
 calls=0;deadline=stepped;
 assert(PUT(&t)==EFS_ERR_BUSY&&!calls);
 terminal=EFS_ERR_NET;hard_fail=1;calls=0;deadline=stepped+10000;
 assert(PUT(&t)==EFS_ERR_NET&&calls==4);
 hard_fail=0;
 /* its own refusal, then BUSY until the deadline: ENOSPC while no stripe can be placed, else BUSY */
 terminal=EFS_ERR_BUSY;full_slot=2;quota_recover_after=1;spare_left=0;nodes[2]=3;calls=0;deadline=stepped+500;
 assert(PUT(&t)==EFS_ERR_QUOTA&&calls>1);
 cluster_full=0;calls=0;deadline=stepped+500;
 assert(PUT(&t)==EFS_ERR_BUSY&&calls>1);
 full_slot=-1;quota_recover_after=0;
 /* its resend cut by the deadline can look like a hard failure: a member that said full is still full */
 terminal=EFS_OK;degrade=1;degrade_hard=1;says_full=1;spare_left=0;nodes[2]=3;calls=0;n0=notes;deadline=stepped+3;
 assert(PUT(&t)==EFS_ERR_QUOTA&&calls==1&&notes==n0);
 degrade=0;degrade_hard=0;says_full=0;terminal=EFS_ERR_BUSY;
 /* a final verdict: ENOSPC without a refusal of its own, also for a PUT never sent; STALE stays */
 final_full=1;calls=0;deadline=stepped+100;
 assert(PUT(&t)==EFS_ERR_QUOTA&&calls);
 calls=0;deadline=stepped;
 assert(PUT(&t)==EFS_ERR_QUOTA&&!calls);
 terminal=EFS_ERR_STALE;deadline=stepped+100;
 assert(PUT(&t)==EFS_ERR_STALE);
 final_full=0;
 /* Without a scope the 128 attempts stand, whatever the deadline. */
 terminal=EFS_ERR_BUSY;calls=0;deadline=stepped+10*EFS_WAIT_B_MS;
 assert(PUT(&t)==EFS_ERR_BUSY&&calls==128);
 /* and a PUT with no deadline still gets one */
 terminal=EFS_OK;calls=0;deadline=0;
 assert(PUT(&t)==EFS_OK&&seen_deadline==stepped-5+EFS_IO_TIMEOUT_MS&&!deadline);
 {
  struct efs_wait_scope scope;efs_wait_scope_enter(&scope,0);
  /* all BUSY: past 128, ends B after the start; no deadline is put on it */
  terminal=EFS_ERR_BUSY;calls=0;deadline=0;uint64_t from=stepped;rel=releases;
  assert(PUT(&t)==EFS_ERR_BUSY&&calls>128&&ENDS_B_AFTER(from)&&!seen_deadline&&releases==rel+1);
  /* an acknowledgement of its own renews it */
  calls=0;ack_at=300;from=stepped;
  assert(PUT(&t)==EFS_ERR_BUSY&&acked_ms>from&&ENDS_B_AFTER(acked_ms));
  ack_at=0;
  /* another PUT of the operation advancing does not */
  calls=0;sibling=1;from=stepped;
  assert(PUT(&t)==EFS_ERR_BUSY&&ENDS_B_AFTER(from));
  sibling=0;
  /* two acknowledgements and a BUSY third: past 128, B after the two, and
   * nothing is acknowledged degraded */
  terminal=EFS_OK;degrade=1;busy_third=100000;calls=0;from=stepped;n0=notes;
  assert(PUT(&t)==EFS_ERR_BUSY&&calls>128&&ENDS_B_AFTER(from+5)&&notes==n0);
  /* the third arrives late but inside B: stored */
  busy_third=300;calls=0;
  assert(PUT(&t)==EFS_OK&&calls==300&&notes==n0);
  busy_third=0;degrade=0;
  /* K176: refusals as full do not use up the 128 attempts: past them, until the call's end */
  full_slot=2;spare_left=0;nodes[2]=3;calls=0;from=stepped;deadline=stepped+EFS_WAIT_B_MS;
  assert(PUT(&t)==EFS_ERR_QUOTA&&calls>128&&ENDS_B_AFTER(from));
  /* or until the verdict is final */
  calls=0;final_at=300;deadline=0;
  assert(PUT(&t)==EFS_ERR_QUOTA&&calls==300);
  final_at=0;
  /* K171: and with neither, B after the PUT's own last acknowledgement, also while members report reclaimed room
   * (an event of the operation: sibling). final_at only stops a loop that has no such end. */
  calls=0;sibling=1;final_at=2000;from=stepped;n0=notes;
  assert(PUT(&t)==EFS_ERR_QUOTA&&calls>128&&calls<2000&&ENDS_B_AFTER(from)&&notes==n0);
  /* the same for a QUOTA attempt (two full members), renewed by a fragment of its own */
  assert(!quota_notices);
  full_slot=-1;two_full=1;ack_at=300;calls=0;from=stepped;
  assert(PUT(&t)==EFS_ERR_QUOTA&&calls<2000&&acked_ms>from&&ENDS_B_AFTER(acked_ms));
  assert(!quota_notices); /* the outer owner alone publishes terminal QUOTA */
  /* so a PUT past B from its start but not from its last acknowledgement still succeeds */
  quota_recover_after=800;calls=0;from=stepped;
  assert(PUT(&t)==EFS_OK&&calls==801&&stepped-from>EFS_WAIT_B_MS);
  assert(!quota_notices); /* 800 refusals and recovery must not wake a waiter as full */
  quota_waiting=1;quota_recover_after=1;calls=0;
  assert(PUT(&t)==EFS_OK&&calls==2&&!quota_notices); /* first refusal is recoverable even with a waiter */
  quota_recover_after=0;calls=0;
  assert(PUT(&t)==EFS_ERR_QUOTA&&calls==2&&!quota_notices); /* owner ends before notifying */
  quota_waiting=0;two_full=0;ack_at=0;sibling=0;
  /* a PUT that succeeds under a call's 30 s still does: room returns late, with that deadline and with none */
  full_slot=2;quota_recover_after=500;
  for(int d=0;d<2;d++){calls=0;deadline=d?0:stepped+EFS_WAIT_B_MS;assert(PUT(&t)==EFS_OK&&calls==501&&notes==n0);}
  /* passes that hear nothing from the full member end there too, before the 128 attempts */
  quota_recover_after=1;degrade=1;attempt_ms=1000;calls=0;deadline=0;from=stepped;
  assert(PUT(&t)==EFS_ERR_QUOTA&&calls<=31&&stepped-from>=EFS_WAIT_B_MS&&stepped-from<EFS_WAIT_B_MS+2200&&notes==n0);
  quota_recover_after=0;degrade=0;attempt_ms=0;final_at=0;full_slot=-1;
  /* hard failures stay at four */
  terminal=EFS_ERR_NET;hard_fail=1;calls=0;
  assert(PUT(&t)==EFS_ERR_NET&&calls==4);
  /* K171: slow ones get none after the PUT's own wait, B after its start or last acknowledgement */
  calls=0;attempt_ms=EFS_WAIT_B_MS;
  assert(PUT(&t)==EFS_ERR_NET&&calls==1);
  calls=0;attempt_ms=EFS_WAIT_B_MS/2+1;
  assert(PUT(&t)==EFS_ERR_NET&&calls==2);
  attempt_ms=0;
  hard_fail=0;
  efs_wait_scope_leave(&scope);
  /* the scope's end clips B */
  efs_wait_scope_enter(&scope,stepped+1000);
  terminal=EFS_ERR_BUSY;calls=0;from=stepped;
  assert(PUT(&t)==EFS_ERR_BUSY&&stepped-from>=1000&&stepped-from<1100);
  efs_wait_scope_leave(&scope);
 }
 /* K387, green today and must stay: two members refused: NO_QUORUM after one forced reprobe, no wait. */
 {uint64_t took;unsigned r0=reprobes;int rc=k387(1,0,12,0,0,0,0,&took);
  assert(rc==EFS_ERR_NO_QUORUM&&calls==2&&reprobes==r0+1&&took==10);}

 /* T1: the dispatcher already admitted the first placement before the
  * worker resumes. Start the wait before that admission, as park_admit does. */
 enum { READY, REPLACE, EXPIRED, AGED };
 for(int mode=READY;mode<=AGED;mode++){
  struct efs_wait_scope scope;
  struct efs_wait wait;
  uint64_t from=stepped;
  g_client.node_count=4;nodes[2]=3;spare_left=1;fulls=aways=calls=0;
  terminal=EFS_OK;full_slot=-1;
  deadline=mode==AGED?0:from+500;
  efs_wait_scope_enter(&scope,0);
  efs_wait_begin(&wait);
  assert(efs_client_put_admit(1,0,nodes,checksums,1,0,0,&t)==EFS_OK);
  unsigned admitted=admits,released=releases,recorded=stripes;
  if(mode==READY)fulls=1; /* a new mark must not silently change this ticket's nodes */
  if(mode==REPLACE)full_slot=2; /* only an actual refusal may replace the object */
  if(mode==EXPIRED)stepped=deadline;
  if(mode==AGED){stepped+=EFS_WAIT_B_MS-100;terminal=EFS_ERR_BUSY;}
  int rc=put_fragments_parallel_body(1,0,nodes,fragments,1,checksums,0,0,&t,&wait);
  if(mode==READY){
   assert(rc==EFS_OK&&calls==1&&admits==admitted&&releases==released);
   assert(t.id.seq==admitted&&t.nodes[2]==3&&nodes[2]==3&&spare_left==1&&stripes==recorded+1);
  }else if(mode==REPLACE){
   assert(rc==EFS_OK&&calls==2&&admits==admitted+1&&releases==released+1);
   assert(t.id.seq==admitted+1&&t.nodes[2]==4&&nodes[2]==4&&!spare_left&&stripes==recorded+1);
  }else{
   assert(rc==EFS_ERR_BUSY&&admits==admitted&&releases==released+1&&stripes==recorded);
   if(mode==EXPIRED)assert(!calls&&deadline==stepped);
   else assert(calls&&ENDS_B_AFTER(from)&&!deadline); /* no new B on resume */
  }
  efs_wait_scope_leave(&scope);
 }
 return 0;
}
'''
# Moved from the retired tests/test_put_hint.py (W154): every outer attempt
# resends the same object (the admitted ticket) and unions its acknowledgements.
assert 'rc = put_fragments_parallel_once(ticket, fragments, failed, acked, quota, seq, epoch, pos);' in s
with tempfile.TemporaryDirectory(prefix='efs-put-retry-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc',*sanitize_env.cflags(),'-std=gnu11','-D_GNU_SOURCE','-pthread','-Wall','-Wextra','-Werror','-DEFS_WAIT_HOOKS','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),str(root/'src/client/progress.c'),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run(sanitize_env.wrap()+[str(p.with_suffix(''))]+sys.argv[1:],check=True,timeout=sanitize_env.timeout(5))
if sys.argv[1:]:print('K387 put scenario',sys.argv[1],'PASS');sys.exit(0)
print('PUT retry: admission inside the budget, one ticket per object across retries, inherited backoff, no expired sends/reprobes, terminal STALE/QUOTA/NET release the ticket, a full member is placed around or ENOSPC, full resends paced until the verdict or the deadline, a BUSY PUT on a full cluster ENOSPC (K176), a BUSY third member completed or the write failed, never degraded, a down-marked third member probed once (K34) and its whole stripe not recorded degraded (K385), an unreachable one resent once, then placed around where a spare exists (K35) PASS')
