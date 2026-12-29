#!/usr/bin/env python3
"""K531: a writer that never pauses fills its PUT ticket stream with uploads that stored and were dropped.

A chunk is rewritten without pause, so a newer snapshot has been taken before each upload of it ends. The
upload is then released as failed ("newer retained owner carries these bytes") and nothing notes it, so the
last noted image L stays the entry's object, the settle pass stops at L, and the stream fills behind it. A full
stream admits nothing: no later upload of the chunk can replace L, also after the writer has stopped.

Real: put_ticket_owner.c, put_ticket.c over the memory KV, efs_client_put_referenced()/put_held(), and, as
text of write.c, the snapshot counter, the condition that drops a stored upload and the one that notes it.
Modelled: the cache is one entry, the fragment store always succeeds, the RPCs call the server functions.
The release site is by construction; this does not show which site a mount took.

Then the writer stops and the chunk is flushed, as fsync() and close() do it: the current bytes are uploaded. The flush
must get a ticket, its image must be the recorded one, the client must then hold fewer than half a stream of tickets,
and a new admission must succeed. On a tree where the flush is refused the unit first checks that it is refused for
this reason (exit 2 is a harness fault). This is the check for either repair: a bound on the stream, or places kept back
for a flush. A repair that tells admission about a flush changes the flush call below.

With the bound in the tree the stream must also stay under three quarters of its size.
K531_PAUSE=1 is the control: one upload, half way, ends with no newer snapshot taken, and the stream drains.
K531_SENT=1: L's record was sent and has had no answer, so on K527's tree L is held and stays; only the flush is asserted.
Without K527's hold (this tree) nothing holds L, so no make row runs K531_SENT here.
K531_POOL=1: as many uploads under way at the mark as the PUT pool has threads, all ending late, and a flush beside them
(K531_TWO=1: two flushes of the chunk from two threads; K531_SENT=1: the head held, so only the kept places can give
the flush a ticket). Red without the kept places and without the mark.
K531_SPANS=1: every upload is a span, unless the tree sends a full image at a crowded stream (the flag only is
modelled; the ticket is the same).
K531_TAKEN=1: an overtaken image at a crowded stream whose chunk K236 marked taken back is not recorded.
K531_HELD=1: chunk 5's image stays recorded (a unit W77 holds) and another file's chunk, on the same lane
shard, is rewritten; its tickets pile up behind that image. Not closed by the K531 repair, red with and without it
(K531's row): one flush gets a kept place, the stream does not drain. Not listed in the Makefile.
EFS_K531_ROOT: the tree under test.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap

root = Path(os.environ.get('EFS_K531_ROOT', Path(__file__).resolve().parents[1])).resolve()
write = (root / 'src/client/write.c').read_text()


def func(sig):
    a = write.index('\n' + sig) + 1
    return write[a:write.index('\n}\n', a) + 3]


# the condition under which a stored upload is dropped, and the one under which it is noted
drop = re.findall(r'\n        if \(([^\n]*)\) \{\n            pthread_mutex_unlock\(&g_client\.idx_mu\);\n'
                  r'            efs_client_unlock_dir\(ino\);\n            efs_client_put_release\(ticket\.id\.seq, 0\);\n'
                  r'            return EFS_OK; /\* newer retained owner', write)
note = re.findall(r'if \((de && \(!snap_seq \|\| snap_seq >= de->object_seq\))\)', write)
assert len(drop) == 1 and len(note) == 1, (drop, note)
owned = re.findall(r'int owned = (put_win_is_owned\(ino, ci, snap_seq\)[^;]*);', write)
assert len(owned) == 1
span_bound = 'return; /* K531:' in func('static void span_of(')
kept = 'efs_put_background' in (root / 'src/client/put_ticket_owner.c').read_text()

code = r'''
#include "client_internal.h"
#include "progress.h"
#include "efs/session.h"
#include "efs/kv.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "efs/common.h"
#include OWNER
#define MARK (EFS_PUT_TICKET_MAX - EFS_WRITE_PIPELINE)
struct efs_client g_client;
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_net_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){return deadline && efs_wait_now_ms()>=deadline;}
static const uint8_t uuid[16]={9};
static uint64_t next_seq=1;
int efs_client_put_id(struct efs_opid *out){memset(out,0,sizeof(*out));memcpy(out->client_uuid,uuid,16);out->session_epoch=1;out->seq=next_seq++;return EFS_OK;}
int efs_client_rpc_getchunks_fileid(efs_export_id_t e,efs_ino_t ino,uint64_t g,uint32_t start,struct efs_chunk_rec *r,uint32_t *n,uint64_t *resolved)
{(void)e;(void)ino;(void)g;(void)start;(void)r;(void)n;*resolved=7;return EFS_OK;}
void efs_client_stripe_closed(const struct efs_put_ticket *t){(void)t;}
int efs_client_session_admit(uint32_t shard,const struct efs_opid *id){(void)shard;(void)id;return EFS_OK;}

/* The server. */
static struct efs_kv *kv;
static pthread_mutex_t srv=PTHREAD_MUTEX_INITIALIZER;
static unsigned retired;
int efs_client_rpc_put_ticket(const struct efs_put_ticket *t,int probe,uint32_t *state){
 int rc;*state=0;pthread_mutex_lock(&srv);
 if(probe)rc=efs_put_ticket_state(kv,t,state);
 else if((rc=efs_put_ticket_admit(kv,t))==EFS_OK)*state=EFS_PUT_TICKET_ADMITTED;
 pthread_mutex_unlock(&srv);return rc;
}
static uint32_t settle(const struct efs_put_ticket *t,uint32_t n){
 uint32_t i=0;pthread_mutex_lock(&srv);
 for(;i<n;i++)if(efs_put_ticket_settle(kv,&t[i])!=EFS_OK)break;
 retired+=i;pthread_mutex_unlock(&srv);return i;
}
int efs_client_rpc_put_ticket_settle(const struct efs_put_ticket *t,uint32_t n,uint32_t *done){*done=settle(t,n);return EFS_OK;}
int efs_client_rpc_put_ticket_batch(const struct efs_put_ticket *t,uint32_t n,int s,uint32_t *mask){
 assert(s);uint32_t done=settle(t,n);*mask=(uint32_t)((1ull<<done)-1);return EFS_OK; /* one stream */
}
int efs_client_rpc_put_ticket_reject(const struct efs_put_ticket *t){(void)t;return EFS_OK;}
/* K527's asks: no record here is due, and a sent record's verdict never comes. */
int efs_dcache_sent_due(efs_ino_t ino,uint32_t ci,uint64_t object){(void)ino;(void)ci;(void)object;return 0;}
int efs_dcache_sent_ask(efs_ino_t ino,uint32_t ci,uint64_t object){(void)ino;(void)ci;(void)object;return 0;}

/* The client cache: one entry. */
struct dcache_ent { uint64_t snap_seq,table_seq,object_seq,object_gen,unheard,sent_object; };
static struct dcache_ent ent,held;
static pthread_mutex_t ent_mu=PTHREAD_MUTEX_INITIALIZER,g_putid_mu=PTHREAD_MUTEX_INITIALIZER;
struct put_id { uint64_t gen; };
static struct put_id *putid_find(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;return NULL;} /* nothing reported */
static void dcache_ensure(void){}
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;return 0;}
static pthread_mutex_t *dcache_mu(uint32_t s){(void)s;return &ent_mu;}
static struct dcache_ent *dcache_find_meta(uint32_t s,efs_ino_t ino,uint32_t ci){(void)s;(void)ino;return ci==5?&held:&ent;}
static uint64_t g_dcache_seq;
uint64_t efs_client_seq_next(void); /* K485: the one sequence, here the model's own */
uint64_t efs_client_seq_next(void) { return __atomic_add_fetch(&g_dcache_seq, 1, __ATOMIC_RELAXED); }
'''

tail = r'''
/* The end of dcache_put_now_budgeted() for an upload whose fragments are stored; no close()'s own copy. */
#define never(i,c) 0
static int put_win_is_owned(efs_ino_t ino,uint32_t ci,uint64_t seq){(void)ino;(void)ci;(void)seq;return 0;}
#if KEPT
#define BACKGROUND(v) (efs_put_background=(v))
#else
#define BACKGROUND(v) ((void)(v))
#endif
static efs_ino_t C_INO=12289; static uint32_t C_CI=2; /* the rewritten chunk */
static int g_taken; /* K236's mark: a failed shared-mode write() discarded the chunk under an upload */
int efs_dcache_taken_back_pending(efs_ino_t ino,uint32_t first,uint32_t end){(void)ino;(void)first;(void)end;return g_taken;}
static void put_end(const struct efs_put_ticket *tk,uint64_t snap_seq,int span){
 struct efs_put_ticket ticket=*tk;const efs_ino_t ino=ticket.ino;const uint32_t ci=ticket.ci;
 const int owned=OWNED;(void)owned;(void)span;
 if (DROP) { efs_client_put_release(ticket.id.seq,0); return; }
 struct dcache_ent *de=dcache_find_meta(0,ino,ci);
 pthread_mutex_lock(&ent_mu);
 if (NOTE) { de->object_gen=ticket.object; de->object_seq=snap_seq; }
 pthread_mutex_unlock(&ent_mu);
 efs_client_put_release(ticket.id.seq,1);
}
static const efs_node_id_t nodes[3]={1,2,3};
static uint8_t cks[3][EFS_SUM_SIZE];
static uint32_t peak;
static __thread uint32_t delta; /* a span's bytes, 0 for a full image */
static int admit(struct efs_put_ticket *t,uint64_t ms){ /* one thread at a time but for peak */
 deadline=efs_wait_now_ms()+ms; /* the operation's own bound */
 int rc=efs_client_put_admit(C_INO,C_CI,nodes,(const uint8_t (*)[EFS_SUM_SIZE])cks,32,0,delta,t);
 if(efs_client_put_outstanding()>peak)peak=efs_client_put_outstanding();
 deadline=0;return rc;
}
/* K531_POOL: as many uploads under way as the PUT pool has threads when the stream reaches the mark, all ending late,
 * beside flushes of the same chunk. */
struct flush_arg { uint64_t seq; int rc; struct efs_put_ticket t; };
static void *flush_one(void *p){struct flush_arg *f=p; /* a new thread: not a background upload */
 f->rc=admit(&f->t,1000);return NULL;}
static void *back_one(void *p){struct flush_arg *f=p;BACKGROUND(1);f->rc=admit(&f->t,100);return NULL;}
static int race_arm(void){
 struct efs_put_ticket t;BACKGROUND(1);
 while(efs_client_put_outstanding()<MARK-1){uint64_t s=dcache_seq_next(&ent);assert(!admit(&t,500));(void)dcache_seq_next(&ent);put_end(&t,s,0);}
 struct flush_arg f[2]={{0}};pthread_t th[2];
 for(int k=0;k<2;k++)assert(!pthread_create(&th[k],NULL,back_one,&f[k]));
 for(int k=0;k<2;k++)pthread_join(th[k],NULL);
 printf("race: two background writers at the mark: rc %d and %d, peak %u\n",f[0].rc,f[1].rc,peak);
 if((!f[0].rc)+(!f[1].rc)!=1){fprintf(stderr,"K531: not exactly one passes the mark\n");return 1;}
 puts("K531: one of two passes the mark PASS");return 0;
}
/* K531_TAKEN=1: at a crowded stream an image a newer take has passed ends after the write() of its chunk failed. */
static int taken_arm(void){
 struct efs_put_ticket t;BACKGROUND(1);
 while(efs_client_put_outstanding()<MARK-1){uint64_t s=dcache_seq_next(&ent);assert(!admit(&t,500));(void)dcache_seq_next(&ent);put_end(&t,s,0);}
 const uint64_t s=dcache_seq_next(&ent);assert(!admit(&t,500));(void)dcache_seq_next(&ent);
 g_taken=1;const uint64_t before=ent.object_gen;
 put_end(&t,s,0);
 if(ent.object_gen!=before){fprintf(stderr,"K531: an overtaken image of a failed write() is recorded\n");return 1;}
 puts("K531: an overtaken image of a failed write() is dropped PASS");return 0;
}
static int other_arm(void){
 struct efs_put_ticket t,o,o2;BACKGROUND(1);
 while(efs_client_put_outstanding()<MARK-2){uint64_t s=dcache_seq_next(&ent);assert(!admit(&t,500));(void)dcache_seq_next(&ent);put_end(&t,s,0);}
 const efs_ino_t own=C_INO;const uint32_t sh=efs_kv_lane_shard(own,C_CI),own_ci=C_CI;
 C_INO=(1u<<20)|sh;C_CI=0;assert(efs_kv_lane_shard(C_INO,0)==sh);
 const int same=getenv("K531_SAMEFILE")!=NULL,span=getenv("K531_SPANPASS")!=NULL;
 if(same){C_INO=own;C_CI=own_ci+EFS_META_LANES;assert(efs_kv_lane_shard(own,C_CI%EFS_META_LANES)==sh);}
 const int orc=admit(&o,100); /* left under way; it takes the last ordinary slot */
 if(span){C_INO=own;C_CI=own_ci;} /* the second asks for the pass: the writer's chunk as a span, or again not the head's chunk */
 delta=span?16:0;
 const uint64_t ss=span?dcache_seq_next(&ent):0;
 const int orc2=admit(&o2,100);
 delta=0;
 if(span && !orc2){(void)dcache_seq_next(&ent);put_end(&o2,ss,1);}
 C_INO=own;C_CI=own_ci;
 unsigned in=0;
 for(int k=0;k<400;k++){uint64_t s=dcache_seq_next(&ent);if(!admit(&t,100)){in++;(void)dcache_seq_next(&ent);put_end(&t,s,0);}
  efs_client_put_settle_kick();usleep(2000);}
 for(int w=0;w<20;w++){efs_client_put_settle_kick();usleep(250000);}
 printf("other: the two at the slot rc=%d and %d, the writer admitted %u of 400, holds %u, peak %u\n",orc,orc2,in,efs_client_put_outstanding(),peak);
 if(efs_client_put_outstanding()>=MARK/2){fprintf(stderr,"K531: an upload that frees nothing took the pass and the writer stays at the mark\n");return 1;}
 puts("K531: the pass goes to the head's chunk PASS");return 0;
}
static int pool_arm(void){
 struct efs_put_ticket t,late[EFS_WRITE_PIPELINE];uint64_t seqs[EFS_WRITE_PIPELINE];
 BACKGROUND(1);
 while(efs_client_put_outstanding()<MARK-EFS_WRITE_PIPELINE){ /* uploads a newer take has passed */
  uint64_t s=dcache_seq_next(&ent);assert(!admit(&t,500));(void)dcache_seq_next(&ent);put_end(&t,s,0);
 }
 for(int k=0;k<EFS_WRITE_PIPELINE;k++){seqs[k]=dcache_seq_next(&ent);assert(!admit(&late[k],500));}
 unsigned over=0;
 for(int k=0;k<4*EFS_WRITE_PIPELINE;k++){uint64_t s=dcache_seq_next(&ent); /* the writer goes on */
  if(!admit(&t,100)){over++;(void)dcache_seq_next(&ent);put_end(&t,s,0);}}
 struct flush_arg f[EFS_WRITE_PIPELINE]={{0}};pthread_t th[EFS_WRITE_PIPELINE];
 const int two=getenv("K531_TWO")!=NULL;
 const int nf=getenv("K531_MANY")?EFS_WRITE_PIPELINE:1+two;
 for(int k=0;k<nf;k++){f[k].seq=dcache_seq_next(&ent);assert(!pthread_create(&th[k],NULL,flush_one,&f[k]));}
 for(int k=0;k<nf;k++)pthread_join(th[k],NULL);
 (void)dcache_seq_next(&ent); /* the writer took again before the flush's upload ended */
 int noted=0;
 int refused_f=0;for(int k=0;k<nf;k++)refused_f+=f[k].rc!=0;
 for(int k=0;k<nf;k++)if(!f[k].rc){put_end(&f[k].t,f[k].seq,0);noted+=ent.object_gen==f[k].t.object;}
 printf("pool: %d under way at the mark, %u more admitted past it, flush rc=%d%s%d, image recorded %d, peak %u\n",
        EFS_WRITE_PIPELINE,over,f[0].rc,two?" and ":" /",two?f[1].rc:0,noted,peak);
 printf("pool: %d flushes, %d refused\n",nf,refused_f);
 if(refused_f){fprintf(stderr,"K531: a flush beside the pool's uploads gets no place\n");return 1;}
 if(!noted){fprintf(stderr,"K531: the flush's image is not recorded\n");return 1;}
 if(getenv("K531_SENT")){ /* the head is held: the stream cannot empty, the flush's place is all there is */
  puts("K531: the flush beside the pool's uploads, behind a held head, PASS");return 0;}
 for(int k=0;k<EFS_WRITE_PIPELINE;k++)put_end(&late[k],seqs[k],0); /* all late: newer takes have passed them */
 /* What this waits for is the settle thread retiring tickets through this unit's in-memory member; no REPORT interval
  * is in it. One run retires at most 2,048 of a stream (64 rounds of EFS_PUT_TICKET_SETTLE_MAX) and the next starts on
  * a kick or 250 ms later; a run took about 0.85 s on fcstor005, so a single kick and 1 s read 2,049. 1.0.1 retires
  * none of them (the stream stays wedged). The time is printed; 10 s only bounds a drain that never comes. */
 const uint32_t full=efs_client_put_outstanding();
 const uint64_t t0=efs_wait_now_ms();
 efs_client_put_settle_kick();
 while(efs_client_put_outstanding()>=MARK/2 && efs_wait_now_ms()-t0<10000){usleep(10000);efs_client_put_settle_kick();}
 printf("pool: drain of %u to %u took %llu ms\n",full,efs_client_put_outstanding(),(unsigned long long)(efs_wait_now_ms()-t0));
 int after=admit(&t,1000);
 printf("pool: holds %u once they ended, a new upload rc=%d\n",efs_client_put_outstanding(),after);
 if(after || efs_client_put_outstanding()>=MARK/2){fprintf(stderr,"K531: the stream did not empty\n");return 1;}
 puts("K531: the flush beside the pool's uploads PASS");return 0;
}
int main(void){
 g_client.node_count=4;
 const uint32_t sh=efs_kv_lane_shard(12289,2);
 assert((kv=efs_kv_mem_create()));
 assert(efs_session_create(kv,uuid,1)==EFS_OK && efs_session_register(kv,uuid,1,sh)==EFS_OK &&
        efs_session_establish(kv,sh,uuid,1)==EFS_OK);
 struct efs_put_ticket t,prev;
 efs_client_put_settle_kick(); /* starts the 250 ms settle pass, which a mount runs from the start */
 /* L: stored while nothing newer was taken, so it is the entry's object. */
 if(getenv("K531_HELD")){
  const uint32_t s5=efs_kv_lane_shard(12289,5); /* one stream for both chunks */
  assert(efs_session_register(kv,uuid,1,s5)==EFS_OK && efs_session_establish(kv,s5,uuid,1)==EFS_OK);
  C_CI=5;assert(!admit(&t,3000));put_end(&t,dcache_seq_next(&held),0);assert(held.object_gen==t.object);
  C_CI=0;C_INO=(1u<<20)|s5;assert(efs_kv_lane_shard(C_INO,0)==s5);
 }
 assert(!admit(&t,3000));put_end(&t,dcache_seq_next(&ent),0);
 assert(ent.object_gen==t.object);
 const uint64_t L=getenv("K531_HELD")?held.object_gen:t.object;
 if(getenv("K531_SENT")) ent.sent_object=L;
 if(getenv("K531_OTHER")){int bad=other_arm();efs_client_put_settle_stop();return bad;}
 if(getenv("K531_TAKEN")){int bad=taken_arm();efs_client_put_settle_stop();return bad;}
 if(getenv("K531_RACE")){int bad=race_arm();efs_client_put_settle_stop();return bad;}
 if(getenv("K531_POOL")){int bad=pool_arm();efs_client_put_settle_stop();return bad;}
 BACKGROUND(1);
 assert(!admit(&prev,3000));uint64_t prev_seq=dcache_seq_next(&ent);
 uint64_t below=0;unsigned below_n=0;int below_open=1; /* the admissions while under half a stream */
 unsigned i,dropped=0,refused=0;int rc=EFS_OK,have=1;
 int prev_span=0;unsigned spans=0;
 for(i=0;i<3*EFS_PUT_TICKET_MAX;i++){
  /* a flush takes its snapshot, then asks for a ticket: the older upload ends with a newer one taken, except
   * once in the control, where it ends first */
  const int pause=getenv("K531_PAUSE") && i==EFS_PUT_TICKET_MAX/2;
  if(pause && have){put_end(&prev,prev_seq,prev_span);assert(ent.object_gen==prev.object);}
  const uint64_t seq=dcache_seq_next(&ent);
  const int span=getenv("K531_SPANS")!=NULL && !(SPAN_BOUND && CROWDED(C_INO,C_CI));
  spans+=span;
  delta=span?16:0;
  usleep(1000); /* about 1,000 uploads a second; the mount that stuck made about 800 */
  rc=admit(&t,500);
  if(rc==EFS_ERR_BUSY && KEPT){ /* refused at the mark: the bytes stay dirty; the older upload still ends */
   if(have && !pause){put_end(&prev,prev_seq,prev_span);if(ent.object_gen!=prev.object)dropped++;have=0;}
   refused++;rc=EFS_OK;continue;
  }
  if(rc!=EFS_OK)break;
  if(below_open && efs_client_put_outstanding()<MARK){below=below*1000003+t.object*31+t.id.seq*7+(ent.object_gen==L);below_n++;}
  else below_open=0;
  if(have && !pause){put_end(&prev,prev_seq,prev_span);if(ent.object_gen!=prev.object)dropped++;}
  prev=t;prev_seq=seq;prev_span=span;have=1;
 }
 /* The writer stops. The refused upload's snapshot stays the newest taken and was never stored. */
 if(have)put_end(&prev,prev_seq,prev_span);
 efs_client_put_settle_kick();usleep(500000);
 const uint32_t writer_peak=peak;
 delta=0;
 /* no flush from outside yet: a writer that only rewrote must not be left at the mark */
 for(int w=0;w<20;w++){efs_client_put_settle_kick();usleep(250000);if(efs_client_put_outstanding()<MARK/2)break;}
 const uint32_t unflushed=efs_client_put_outstanding();
 printf("before any flush: client holds %u\n",unflushed);
 /* The flush: fsync()/close() upload the chunk's current bytes. */
 const uint64_t fseq=dcache_seq_next(&ent);
 BACKGROUND(0);
 const int flush=admit(&t,getenv("K531_SENT")?17000:1000); /* past K527's 15 s: a file's own waiter still asks nothing of its own */
 if(!flush)put_end(&t,fseq,0);
 const int noted=!flush && ent.object_gen==t.object;
 /* a settle pass retires a batch from the head; give it the passes a stream at the mark needs */
 for(int w=0;w<20;w++){efs_client_put_settle_kick();usleep(250000);if(efs_client_put_outstanding()<EFS_PUT_TICKET_MAX/8)break;}
 const uint32_t holds=efs_client_put_outstanding();
 /* The refused flush must be the mount's case: a full stream behind an image that is stored, referenced, not held
  * and not done. Anything else is a fault of this harness, not K531. */
 if(!noted && !getenv("K531_HELD") && !getenv("K531_PAUSE") && !getenv("K531_SENT")){
  int head_done=-1,head_putting=-1;
  pthread_mutex_lock(&g_ledger.mu);
  for(uint32_t j=g_ledger.head;j<g_ledger.end;j++)
   if(!g_ledger.e[j].gone && g_ledger.e[j].ticket.object==ent.object_gen){head_done=g_ledger.e[j].done;head_putting=g_ledger.e[j].putting;}
  pthread_mutex_unlock(&g_ledger.mu);
  if(flush!=EFS_ERR_BUSY || head_done || head_putting || peak<EFS_PUT_TICKET_MAX ||
     !efs_client_put_referenced(C_INO,C_CI,ent.object_gen) || efs_client_put_held(C_INO,C_CI,ent.object_gen)){
   fprintf(stderr,"harness: not K531's state (flush rc=%d head done=%d putting=%d peak %u)\n",flush,head_done,head_putting,peak);
   return 2;
  }
 }
 printf("flush: admission rc=%d, its image recorded %d, client holds %u\n",flush,noted,holds);
 if(getenv("K531_SENT")){ /* the head stays held: a flush's ticket is all a repair can give */
  if(!noted){fprintf(stderr,"K531: a flush behind a head held by a sent record gets no ticket (rc %d)\n",flush);return 1;}
  puts("K531: the flush behind a sent record's head gets its ticket PASS");efs_client_put_settle_stop();return 0;
 }
 BACKGROUND(1);
 int after=admit(&t,1000);
 printf("under the mark: %u admissions, digest %llu\n",below_n,(unsigned long long)below);
  if(getenv("K531_SPANS") && !getenv("K531_SENT") && !getenv("K531_HELD") && unflushed>=MARK/2){fprintf(stderr,"K531: with no flush the stream stays at the mark (%u)\n",unflushed);return 1;}
 printf("refused at the mark %u\n",refused);
 /* A rewrite stands for 1 MiB written and is uploaded once while the stream admits it; the writer goes on for
  * 3 streams' worth whether or not it does. */
 printf("cost: %u uploads for %u MiB written, %.2f a MiB (modelled pace; not a mount's)\n",i+2-refused,3*EFS_PUT_TICKET_MAX,
        (i+2-refused)/(3.0*EFS_PUT_TICKET_MAX));
 printf("later uploads %u, of them dropped after storing %u, L still the entry's object %d, admission rc=%d; "
        "writer stopped and flushed: retired %u, client holds %u, a new admission rc=%d; peak %u, spans %u\n",
        i,dropped,(getenv("K531_HELD")?held.object_gen:ent.object_gen)==L,rc,retired,efs_client_put_outstanding(),after,peak,spans);
 if(KEPT && !getenv("K531_HELD") && writer_peak>MARK){fprintf(stderr,"K531: the writer alone passed the mark (%u)\n",writer_peak);return 1;}
 if(!getenv("K531_HELD") && !noted){fprintf(stderr,"K531: a flush of the chunk gets no ticket\n");return 1;}
 if(!getenv("K531_HELD") && holds>=EFS_PUT_TICKET_MAX/2){fprintf(stderr,"K531: the stream did not empty after the flush\n");return 1;}
 if(after!=EFS_OK){fprintf(stderr,"K531: stored uploads of a rewritten chunk are dropped until its stream is full for good\n");return 1;}
 efs_client_put_settle_stop();
 if(efs_put_stream_count_diff()){fprintf(stderr,"K531: the streams' counts are not the ledger's\n");return 1;}
 puts("K531: the stream drains PASS");return 0;
}
'''
# K501's reset of the written-since map: this model keeps no written ranges.
body = ('static void dcache_since_reset(struct dcache_ent *e) { (void)e; }\n' if 'dcache_since_reset(' in write else '') + ''.join(func(s) for s in ('static uint64_t dcache_seq_next(', 'static int dcache_snapshot_superseded(', 'static uint64_t dcache_newest_stored(',
                                 'int efs_client_put_referenced(', 'int efs_client_put_held('))
code += body + tail.replace('DROP', drop[0]).replace('NOTE', note[0]).replace('OWNED', owned[0]) \
    .replace('SPAN_BOUND', str(int(span_bound))).replace('CROWDED', 'efs_client_put_stream_crowded' if span_bound else 'never')
sources = [str(p) for d in ('src/meta', 'src/meta/meta_apply', 'src/kv') for p in sorted((root / d).glob('*.c'))]
sources += [str(root / f) for f in ('src/client/progress.c', 'src/common/publication.c', 'src/common/checksum.c',
    'src/sim/opid.c', 'src/client/stop_phase.c',
    'deps/blake3/blake3.c', 'deps/blake3/blake3_dispatch.c', 'deps/blake3/blake3_portable.c')]
flags = ['-std=gnu11', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), '-I' + str(root / 'src/meta'),
         '-I' + str(root / 'src/kv'), '-I' + str(root / 'deps/blake3'), '-DBLAKE3_NO_SSE2', '-DBLAKE3_NO_SSE41',
         '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512', '-DBLAKE3_USE_NEON=0',
         '-DOWNER="%s"' % (root / 'src/client/put_ticket_owner.c'), '-DEFS_PUT_STREAM_CHECK', '-DKEPT=%d' % kept, '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
with tempfile.TemporaryDirectory(prefix='efs-k531-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(Path(d) / 'k531')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags + [str(p)] + sources +
                   [gc, '-pthread', '-lm', '-o', exe], check=True)
    sys.exit(subprocess.run(wrap() + [exe], timeout=300).returncode != 0)
