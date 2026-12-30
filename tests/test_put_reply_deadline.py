#!/usr/bin/env python3
"""Actual parallel PUT reply/drain path with stalled descriptors and caller budget."""
from pathlib import Path
import os,shlex,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
s=(root/'src/client/write.c').read_text();a=s.index('static int put_fragments_parallel_once(')
f=s[a:s.index('\n}',a)+2]
a=s.index('static int put_recv_reply(');reply_fn=s[a:s.index('\n}',a)+2]
a=s.index('static void put_drain_verdict(');drain_fn=s[a:s.index('\n}',a)+2]
a=s.index('static void put_early_exit_note(');early_fn=s[a:s.index('static int put_fragments_parallel_once(')]
a=s.index('static int put_reply_pollfds(');pollfds_fn=s[a:s.index('\n}',a)+2]
code=r'''
#include "efs/protocol.h"
#include "efs/put_upload.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#undef EFS_IO_TIMEOUT_MS
static int io_timeout_ms=300; /* production: 30 s */
#define EFS_IO_TIMEOUT_MS io_timeout_ms
struct efs_conn {void *rc;int fd;int open;}; /* K594: open = the card may still read this conn's fragment */
static struct efs_conn conns[3];
static struct {uint32_t export_id;} g_client;
static uint64_t deadline;
static unsigned wcalls,w1,plain,ones,drops,releases,fails,sends,checkouts,mode;
static uint64_t report_clock_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static int efs_client_rpc_past_deadline(void){return deadline && report_clock_ms()>=deadline;}
static int efs_net_remaining_ms(int cap){if(!deadline)return cap;uint64_t now=report_clock_ms();if(now>=deadline)return 0;return deadline-now<(uint64_t)cap?(int)(deadline-now):cap;}
static _Atomic int down3;static unsigned dropped3,touched3;
static int dcalls,w21,w23,op3;static unsigned dials3;
static int efs_client_node_is_down(efs_node_id_t n){if(mode==21)return n==3&&dcalls++>=1;return n==3&&down3;}
#define efs_client_put_give_up(n,p,c,i,a,waited) ((void)(waited),0) /* K550: the connect mark has its own unit */
static int efs_client_op_silent(efs_node_id_t n){return n==3&&op3;}
static int asked_ms; /* the longest wait the code asked poll() for */
static int test_poll(struct pollfd *f,nfds_t n,int t){if(t>asked_ms)asked_ms=t;return poll(f,n,t>20?20:t);} /* a poll slice of 20 ms stands for the 2 s slice */
#define poll test_poll
static void *setter(void *a){(void)a;usleep(60000);down3=1;return NULL;}
static struct efs_conn *efs_client_conn_get(efs_node_id_t n){if(mode==15&&n!=3)return NULL;if(n==3)dials3++;checkouts++;return &conns[n-1];}
#define efs_client_node_full_unheld(n) 0
static void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;if(c==&conns[2])dropped3++;drops++;plain++;c->open=0;} /* destroyed: nothing is read any more */
static void efs_client_conn_drop_one(efs_node_id_t n,struct efs_conn *c){(void)n;c->open=0;drops++;ones++;}
static void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;assert(!c->open);releases++;} /* K594: never pooled open */
static void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
static void efs_client_node_note_fail(efs_node_id_t n){(void)n;fails++;}
int efs_put_ticket_encode(const struct efs_put_ticket *t,uint8_t out[EFS_PUT_TICKET_WIRE_LEN]){assert(t->ino==1);memset(out,7,EFS_PUT_TICKET_WIRE_LEN);return 0;}
int efs_conn_send_msg_parts(struct efs_conn *c,uint8_t t,const void *a,uint32_t an,const void *b,uint32_t bn){(void)c;(void)b;assert(t==EFS_MSG_PUT_CHUNK&&an==EFS_PUT_UPLOAD_HEADER_LEN&&bn==1&&efs_put_upload_rd32(a)==1);sends++;return 0;}
int efs_conn_send_msg_held(struct efs_conn *c,uint8_t t,const void *a,uint32_t an,const void *b,uint32_t bn){c->open=1;return efs_conn_send_msg_parts(c,t,a,an,b,bn);}
int efs_conn_reply_watch_quick(struct efs_conn *c){if(c==&conns[2]&&dropped3)touched3++;if(mode==23)return c==&conns[2]?(w23++>=1?EFS_CONN_REPLY_READY:c->fd):EFS_CONN_REPLY_READY;if(mode==24)return c==&conns[2]?c->fd:EFS_CONN_REPLY_READY;if(mode==21)return c==&conns[2]?(w21++>=2?EFS_CONN_REPLY_READY:c->fd):EFS_CONN_REPLY_READY;if(mode==20)return c==&conns[2]?(down3?EFS_CONN_REPLY_READY:c->fd):EFS_CONN_REPLY_READY;if(mode==18||mode==19)return c==&conns[2]?c->fd:EFS_CONN_REPLY_READY;if(mode==12)return c==&conns[2]?-1:EFS_CONN_REPLY_READY;if(mode==13||mode==16)return c==&conns[2]?c->fd:EFS_CONN_REPLY_READY;if(mode==15)return wcalls++>=1?EFS_CONN_REPLY_READY:c->fd;if(mode==17)return c==&conns[0]?EFS_CONN_REPLY_READY:c==&conns[1]?(w1++>=1?EFS_CONN_REPLY_READY:c->fd):c->fd;if(mode==14)return c==&conns[0]?EFS_CONN_REPLY_READY:c->fd;return ((mode==22 && c!=&conns[2]) || (mode==1 && c!=&conns[2]) || (mode==3 && c==&conns[0]) || mode==4 || mode==5 || mode==6 || mode==7 || mode==8 || mode==10 || mode==11)?EFS_CONN_REPLY_READY:c->fd;}
int efs_conn_reply_watch_us(struct efs_conn *c,int budget){(void)budget;return efs_conn_reply_watch_quick(c);}
int efs_conn_put_reply_watch(struct efs_conn *c,int budget){(void)budget;return efs_conn_reply_watch_quick(c);}
static void efs_client_node_note_ok(efs_node_id_t n){(void)n;}
static unsigned stamps;static void efs_wait_event(void){stamps++;} /* K171: the operation advanced */
struct efs_progress;static __thread struct efs_progress *t_bg_report;static void efs_progress_event(struct efs_progress *r){(void)r;}
static unsigned file_stamps;static void efs_file_stored(efs_ino_t ino){assert(ino==1);file_stamps++;} /* K347: with it, the file */
/* K176: every accept clears the member's full state, every refusal as full records it. */
static unsigned accepts,refusals;
static void put_full_accepted(efs_node_id_t n){(void)n;accepts++;}
static int put_full_refused(efs_node_id_t n,const struct efs_put_full *a){(void)n;(void)a;refusals++;return 0;}
static uint64_t noted;static uint64_t efs_client_commit_note(efs_node_id_t n){(void)n;return ++noted;}
int efs_conn_recv_put_reply(struct efs_conn *c,uint8_t *t,uint8_t *status,uint8_t *path,uint64_t *epoch,uint64_t *ack,struct efs_put_full *full){c->open=0;(void)full; /* K594: a reply is taken after the send ended */*epoch=123;*ack=0;*t=EFS_MSG_PUT_CHUNK_REPLY;*status=(mode==23||mode==24)?EFS_PUT_CHUNK_QUOTA_EXCEEDED:mode==11 && c==&conns[2]?EFS_PUT_CHUNK_QUOTA_EXCEEDED:(mode==8 && c==&conns[1]) || (mode==10 && c==&conns[2])?EFS_PUT_CHUNK_STALE:mode==6 && c==&conns[2]?EFS_PUT_CHUNK_BUSY:mode==7 && c!=&conns[0]?EFS_PUT_CHUNK_BUSY:mode==13 && c!=&conns[2]?EFS_PUT_CHUNK_BUSY:mode==14 && c==&conns[0]?EFS_PUT_CHUNK_BUSY:(mode==16||mode==18||mode==19||mode==20||mode==21) && c==&conns[1]?EFS_PUT_CHUNK_BUSY:mode==17 && c!=&conns[2]?EFS_PUT_CHUNK_BUSY:mode==4?EFS_PUT_CHUNK_QUOTA_EXCEEDED:mode==5?EFS_PUT_CHUNK_BUSY:EFS_PUT_CHUNK_OK;*path=0xff;return 0;}
'''+reply_fn+drain_fn+pollfds_fn+early_fn+f+r'''
int main(void){
 int pp[2];assert(!pipe(pp));
 /* Task DZ: an RDMA conn's wait also polls its TCP socket, mapped to the same slot. */
 {struct pollfd pf[6];int map[6];struct efs_conn r={(void *)1,7,0},t={0,8,0};
  int n=put_reply_pollfds(&r,40,2,pf,map,0);n=put_reply_pollfds(&t,8,0,pf,map,n);
  assert(n==3&&pf[0].fd==40&&pf[1].fd==7&&map[0]==2&&map[1]==2&&pf[2].fd==8&&map[2]==0);}
 for(unsigned i=0;i<3;i++){conns[i].rc=(void *)1;conns[i].fd=pp[0];}
 g_client.export_id=1;struct efs_put_ticket ticket={.ino=1,.ci=0,.nodes={1,2,3},.fragment_len=1};
 const uint8_t *fragments[3]={0};int failed[3];
 for(mode=0;mode<12;mode++){
  file_stamps=stamps=0;
  drops=releases=fails=sends=checkouts=0;
  uint64_t start=report_clock_ms();deadline=mode==2?start:start+15;
  /* mode 9: fragments 0 and 1 were acknowledged by an earlier attempt of
   * this object: only fragment 2 is sent, and the two count (K34). */
  int acked[3]={mode==9,mode==9,0},quota[3]={0,0,0};uint64_t seq[3]={0,0,0},epoch[3]={0,0,0},pos[3]={0,0,0};
  stamps=0;
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  /* K594: the caller frees the fragments now: no conn may still be reading them. */
  assert(!conns[0].open&&!conns[1].open&&!conns[2].open);
  /* K171: one stamp for each new acknowledgement; none for a carried one, a
   * BUSY, QUOTA or STALE reply, or a silent member. */
  assert(stamps==(unsigned)(acked[0]+acked[1]+acked[2])-(mode==9?2:0));
  assert(file_stamps==stamps);
  if(mode==9)assert(sends==1&&checkouts==1&&acked[0]&&acked[1]&&!acked[2]);
  /* mode 6: the third member answers BUSY after the quorum: alive, its
   * fragment not stored, so the caller may complete the stripe (K34). */
  if(mode==6)assert(failed[2]==3&&!acked[2]&&acked[0]&&acked[1]);
  /* W154: an OK names the fragments that were acknowledged (at least two). */
  if(rc==EFS_OK)assert(acked[0]+acked[1]+acked[2]>=2);
  /* K35: each acknowledgement carries its sequence and the verifier. */
  /* mode 9's slots 0 and 1 were acknowledged by an earlier attempt: their
   * sequence and verifier belong to that attempt (checked by the case below). */
  for(unsigned i=0;i<3;i++)if(!(mode==9&&i<2))assert(acked[i]?seq[i]&&seq[i]<=noted&&epoch[i]==123:!seq[i]&&!epoch[i]);
  uint64_t elapsed=report_clock_ms()-start;
  printf("mode=%u rc=%d elapsed_ms=%llu sent=%u drops=%u releases=%u peer_fail=%u\n",mode,rc,(unsigned long long)elapsed,sends,drops,releases,fails);fflush(stdout);
  /* mode 8: one member refuses the ticket; a quorum of ACKs never publishes
   * it; mode 10: nor does a refusal that arrives after the quorum (K34). */
  /* B5: every full member is named, also one refusing after the quorum
   * (mode 11: two ACKs, the third member full). */
  if(mode==4)assert(quota[0]&&quota[1]&&quota[2]);
  else if(mode==11)assert(acked[0]&&acked[1]&&!acked[2]&&!quota[0]&&!quota[1]&&quota[2]);
  else assert(!quota[0]&&!quota[1]&&!quota[2]);
  assert(elapsed<150);assert(rc==((mode==1 || mode==6 || mode==9 || mode==11)?EFS_OK:mode==4?EFS_ERR_QUOTA:(mode==8 || mode==10)?EFS_ERR_STALE:EFS_ERR_BUSY));
  assert(!fails);assert(drops+releases==checkouts);
  if(mode==2)assert(!sends && !checkouts);
 }
 /* K35: an attempt after two acknowledgements sends only the missing slot
  * and waits for its reply within the drain. */
 {
  mode=8;drops=releases=fails=sends=checkouts=0;deadline=report_clock_ms()+100;
  int acked[3]={1,1,0},quota[3]={0,0,0};uint64_t seq[3]={7,8,0},epoch[3]={123,123,0},pos[3]={0,0,0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_OK&&sends==1&&checkouts==1&&acked[2]&&seq[2]&&epoch[2]==123&&seq[0]==7&&seq[1]==8);
 }
 /* K39: one earlier acknowledgement counts once: with the other two
  * members BUSY there is no quorum (it returned OK holding one fragment). */
 {
  mode=7;drops=releases=fails=sends=checkouts=0;deadline=report_clock_ms()+50;
  int acked[3]={1,0,0},quota[3]={0,0,0};uint64_t seq[3]={7,0,0},epoch[3]={123,0,0},pos[3]={0,0,0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_ERR_BUSY&&sends==2&&acked[0]&&!acked[1]&&!acked[2]&&failed[1]==3&&failed[2]==3);
 }
 /* K39: the third member's connection fails after the quorum (it stops):
  * a hard failure of that slot, so the caller resends or places it around. */
 {
  mode=12;drops=releases=fails=sends=checkouts=0;deadline=report_clock_ms()+50;
  int acked[3]={0,0,0},quota[3]={0,0,0};uint64_t seq[3]={0,0,0},epoch[3]={0,0,0},pos[3]={0,0,0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_OK&&acked[0]&&acked[1]&&!acked[2]&&failed[2]==1&&!fails);
 }
 /* K106: two live members refuse (BUSY) and the third never answers (halted):
  * two acknowledgements are no longer possible, so the attempt ends at once
  * (the caller retries with the same ticket) and the silent member is not
  * blamed. With only one refusal, two replies are still owed: wait for them. */
 {
  mode=13;drops=plain=ones=releases=fails=sends=checkouts=0;uint64_t t0=report_clock_ms();deadline=t0+2000;
  int acked[3]={0,0,0},quota[3]={0,0,0};uint64_t seq[3]={0,0,0},epoch[3]={0,0,0},pos[3]={0,0,0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_ERR_BUSY&&report_clock_ms()-t0<500&&!fails&&sends==3&&drops+releases==checkouts);
  /* K106 round 3: the early end drops its own conn only (the idle pool stays) and marks the slot abandoned (2), not failed (1) */
  assert(ones==1&&plain==0&&failed[2]==2);
  mode=14;drops=releases=fails=sends=checkouts=0;t0=report_clock_ms();deadline=t0+120;
  rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_ERR_BUSY&&report_clock_ms()-t0>=100&&drops+releases==checkouts);
 }
 /* K106 (round 2): a slot never sent in this attempt is not a refusal: two members give no conn and the
  * third acknowledges on its second watch; its acknowledgement is kept and the conn is released, not dropped. */
 {
  mode=15;wcalls=0;drops=releases=fails=sends=checkouts=0;deadline=report_clock_ms()+2000;
  int acked[3]={0,0,0},quota[3]={0,0,0};uint64_t seq[3]={0,0,0},epoch[3]={0,0,0},pos[3]={0,0,0};
  put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(acked[2]&&!acked[0]&&!acked[1]&&releases==1&&!drops&&failed[2]==0&&!fails);
  /* one acknowledgement, one refusal, one silent member: one refusal does not end the attempt (it waits to the deadline) */
  mode=16;wcalls=0;drops=releases=fails=sends=checkouts=0;uint64_t t0=report_clock_ms();deadline=t0+120;
  int a2[3]={0,0,0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,a2,quota,seq,epoch,pos);
  assert(rc==EFS_ERR_BUSY&&a2[0]&&!a2[1]&&report_clock_ms()-t0>=100&&drops+releases==checkouts);
 }
 /* K106 round 8: one acknowledgement, one BUSY, one member that never answers (the shape of the 30 s PUT): once the client
  * marks the silent member down the attempt ends at the next poll slice instead of at its whole budget. */
 {
  int acked[3]={0,0,0},quota[3]={0,0,0};uint64_t seq[3]={0,0,0},epoch[3]={0,0,0},pos[3]={0,0,0};
  /* mode 18: the mark is set while the poll waits (a helper thread, 60 ms in); the attempt has 5 s */
  mode=18;down3=0;dropped3=touched3=0;wcalls=0;drops=plain=ones=releases=fails=sends=checkouts=0;
  pthread_t th;uint64_t t0=report_clock_ms();deadline=t0+5000;
  assert(!pthread_create(&th,NULL,setter,NULL));
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  pthread_join(th,NULL);
  assert(rc==EFS_ERR_BUSY&&report_clock_ms()-t0>=55&&report_clock_ms()-t0<200);
  assert(acked[0]&&!acked[1]&&!acked[2]&&failed[1]==3&&failed[2]==1&&dropped3==1&&touched3==0&&!fails&&drops+releases==checkouts);
  /* mode 19: the mark is set before the attempt: the member is skipped at once (existing check), nothing waits */
  mode=19;down3=1;dropped3=touched3=0;drops=plain=ones=releases=fails=sends=checkouts=0;
  int a2[3]={0,0,0};t0=report_clock_ms();deadline=t0+5000;
  rc=put_fragments_parallel_once(&ticket,fragments,failed,a2,quota,seq,epoch,pos);
  assert(rc==EFS_ERR_BUSY&&report_clock_ms()-t0<100&&a2[0]&&failed[2]==1&&sends==2&&!touched3);
  /* mode 20: the member answers after the mark is set but before the check reads it: that reply is read (one
   * acknowledgement, counted once), not lost, and the attempt completes with two */
  mode=20;down3=0;dropped3=touched3=0;drops=plain=ones=releases=fails=sends=checkouts=0;
  int a3[3]={0,0,0};t0=report_clock_ms();deadline=t0+5000;
  assert(!pthread_create(&th,NULL,setter,NULL));
  rc=put_fragments_parallel_once(&ticket,fragments,failed,a3,quota,seq,epoch,pos);
  pthread_join(th,NULL);
  assert(rc==EFS_OK&&a3[0]&&!a3[1]&&a3[2]&&!dropped3&&failed[2]==0&&report_clock_ms()-t0<500);
  /* mode 21: the member is marked down after its fragment was sent and its reply is ready at the pre-poll watch of the same
   * pass: the reply is read and counted, the member is not dropped (a check placed before the watch loses it) */
  mode=21;down3=0;dcalls=w21=0;dropped3=touched3=0;drops=plain=ones=releases=fails=sends=checkouts=0;
  int a4[3]={0,0,0};t0=report_clock_ms();deadline=t0+5000;
  rc=put_fragments_parallel_once(&ticket,fragments,failed,a4,quota,seq,epoch,pos);
  assert(rc==EFS_OK&&a4[0]&&!a4[1]&&a4[2]&&!dropped3&&failed[2]==0);
  /* mode 22: a member whose declaration was silent for a whole bound earlier in this PUT (the per-PUT mark) is not dialled
   * by a later attempt: the slot counts missing at once (a second silent dial would cost the put window 5 s more) */
  mode=22;down3=0;op3=1;dials3=0;drops=plain=ones=releases=fails=sends=checkouts=0;
  int a5[3]={0,0,0};t0=report_clock_ms();deadline=t0+5000;
  rc=put_fragments_parallel_once(&ticket,fragments,failed,a5,quota,seq,epoch,pos);
  assert(dials3==0&&failed[2]==1&&a5[0]&&a5[1]&&!a5[2]&&report_clock_ms()-t0<200);
  op3=0;mode=0;dials3=0;
  mode=22;op3=0;
  int a6[3]={0,0,0};
  rc=put_fragments_parallel_once(&ticket,fragments,failed,a6,quota,seq,epoch,pos);
  assert(dials3==1);
  down3=0;mode=0;
 }
 /* K176: two members refuse as full and the third's reply is not in yet: it is read too and its connection kept
  * (dropping it reconnected on every resend); one that never answers is still dropped, and not blamed. */
 {
  mode=23;w23=0;drops=plain=ones=releases=fails=sends=checkouts=0;accepts=refusals=stamps=0;deadline=report_clock_ms()+2000;
  int acked[3]={0,0,0},quota[3]={0,0,0};uint64_t seq[3]={0,0,0},epoch[3]={0,0,0},pos[3]={0,0,0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_ERR_QUOTA&&releases==3&&!drops&&quota[0]&&quota[1]&&quota[2]&&refusals==3&&!accepts&&!stamps&&!fails);
  mode=24;drops=plain=ones=releases=fails=sends=checkouts=0;uint64_t t0=report_clock_ms();deadline=t0+2000;
  int a2[3]={0,0,0},q2[3]={0,0,0};
  rc=put_fragments_parallel_once(&ticket,fragments,failed,a2,q2,seq,epoch,pos);
  assert(rc==EFS_ERR_QUOTA&&releases==2&&ones==1&&!plain&&failed[2]==2&&!fails&&report_clock_ms()-t0<500);
  mode=1;accepts=refusals=0;deadline=report_clock_ms()+100;int a3[3]={0,0,0},q3[3]={0,0,0};
  put_fragments_parallel_once(&ticket,fragments,failed,a3,q3,seq,epoch,pos);
  assert(accepts==(unsigned)(a3[0]+a3[1]+a3[2])&&accepts>=2&&!refusals);
  mode=0;
 }
 /* K176: two fragments are held from an earlier attempt, the third was refused as full then and gets no answer to
  * this resend, and the call has time: after one wait of at most 2 s the attempt is OK with the slot failed hard (1),
  * which the retry loop treats as an outage (tests/test_put_retry_budget.py). */
 {
  mode=1;drops=plain=ones=releases=fails=sends=checkouts=0;asked_ms=0;io_timeout_ms=30000;deadline=report_clock_ms()+30000;
  int acked[3]={1,1,0},quota[3]={0,0,0};uint64_t seq[3]={7,8,0},epoch[3]={123,123,0},pos[3]={0,0,0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_OK&&sends==1&&acked[0]&&acked[1]&&!acked[2]&&!quota[2]&&failed[2]==1&&plain==1&&!fails);
  assert(asked_ms==2000&&!efs_client_rpc_past_deadline());
  mode=0;io_timeout_ms=300;
 }
 /* K106 round 3: the second refusal is read by the spin harvest (conn 1 answers on its second watch), the third
  * member is silent: the attempt ends there, it does not enter the poll on the silent member alone. */
 {
  mode=17;wcalls=w1=0;drops=plain=ones=releases=fails=sends=checkouts=0;uint64_t t0=report_clock_ms();deadline=t0+2000;
  int acked[3]={0,0,0},quota[3]={0,0,0};uint64_t seq[3]={0,0,0},epoch[3]={0,0,0},pos[3]={0,0,0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_ERR_BUSY&&report_clock_ms()-t0<500&&!fails&&ones==1&&plain==0&&failed[2]==2);
 }
 close(pp[0]);close(pp[1]);return 0;
}
'''
# The baseline does not use these budget functions; allow only that diagnostic
# so the red run reaches the stalled real poll rather than failing compilation.
with tempfile.TemporaryDirectory(prefix='efs-put-reply-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('parallel ticketed PUT: caller-bound quorum/drain, expired admission, one-ACK refusal, negative replies, terminal ticket refusal (also after the quorum), earlier acknowledgements not resent, a BUSY third member reported, full members named (also after the quorum), acknowledgement sequence and verifier per fragment, resend of the missing slot only (K35), an earlier acknowledgement counted once and a drain-time loss reported (K39), no false peer failures, and two refusals with a silent third member end the attempt at once while one refusal keeps waiting, and a slot never sent is not a refusal (K106), and an RDMA conn wait that also polls its TCP socket (DZ) PASS')
