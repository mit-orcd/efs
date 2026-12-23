#!/usr/bin/env python3
"""The actual reservation loop keeps one sent identity, takes it just before the send and bounds sleep/relock."""
from pathlib import Path
import os,re,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('efs_fuse')
def fn(name):
 m=re.search(r'^(?:static )?(?:int |void |uint64_t |struct efs_open_ref \*)'+name+r'\([^;]+?\)\n\{',s,re.M)
 return s[m.start():s.index('\n}',m.end())+2]
BEGIN='    efs_open_append_burst_begin(ino, stats_now_ms());\n'
def sent_decls():
    # K171: what the publication wait needs to free a sent identity
    return ''.join(m+'\n' for m in re.findall(r'^(?:struct append_sent \{.*|static void append_release_sent\([^{]*;)$',s,re.M))
def too_late():
    # K191: the real send gate and its floor, on this harness's clock
    h=(root/'src/client/client_internal.h').read_text();r=(root/'src/client/inode_rpc.c').read_text()
    m=re.search(r'^int efs_client_rpc_too_late\([^;]+?\)\n\{',r,re.M)
    return '\n'+re.search(r'^#define EFS_RPC_ANSWER_MS .*$',h,re.M)[0]+'\n#define efs_wait_now_ms() stats_now_ms()\n'+r[m.start():r.index('\n}',m.end())+2]+'\n'
def reserve():
    # EFS_K143_MUTANT: A deletes the call, B moves it above the retry loop (the K143 bug itself)
    b=fn('append_reserve_offset');m=os.environ.get('EFS_K143_MUTANT')
    assert BEGIN in b
    if m=='A': b=b.replace(BEGIN,'')
    if m=='B':
        b=b.replace(BEGIN,'');k='    /* Foreign uuid is BUSY'
        assert k in b;b=b.replace(k,BEGIN+k,1)
    return b
code=r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <pthread.h>
#include <sys/types.h>
#define EFS_OK 0
#define EFS_ERR_BUSY -1
#define EFS_ERR_IO -2
#define EFS_ERR_FENCED -27
#define EFS_ERR_QUOTA -31
#define EFS_ERR_FOREIGN_OPEN -30
#define EFS_CHUNK_SIZE 131072
typedef uint64_t efs_ino_t;
#include <string.h>
#define EFS_OPID_UUID_LEN 16
struct efs_opid_req {struct {uint64_t seq;uint8_t client_uuid[EFS_OPID_UUID_LEN];} id;};
struct efs_inode {uint64_t size;};
struct test_export {uint32_t chunk_size;};
static struct {struct test_export export;uint32_t export_id;pthread_mutex_t idx_mu;} g_client={.idx_mu=PTHREAD_MUTEX_INITIALIZER};
/* The append lock as a mutex: this harness checks who holds it, not its queue
 * (test_k171_progress.py). Unscoped, it is waited for to the thread deadline.
 * As the real one, only its holder lets go and takes it once. */
struct efs_qlock {pthread_mutex_t m;};
static struct efs_qlock stripe;
__attribute__((constructor)) static void stripe_init(void){
 pthread_mutexattr_t a;pthread_mutexattr_init(&a);pthread_mutexattr_settype(&a,PTHREAD_MUTEX_ERRORCHECK);pthread_mutex_init(&stripe.m,&a);
}
static pthread_mutex_t g_open_mu=PTHREAD_MUTEX_INITIALIZER;
/* The publication's wait record and watch, which progress.c owns (open.c's wait:
 * test_k171_append_handoff.py). */
struct efs_progress {int unused;};
struct efs_watch {struct efs_progress *rec;};
struct efs_cv {int unused;};
static struct efs_cv g_append_pub_cv;
static struct efs_progress *efs_wait_record(void){return NULL;}
static void efs_watch_set(struct efs_watch *w,struct efs_progress *r,struct efs_cv *c){(void)c;w->rec=r;}
static void efs_watch_drop(struct efs_watch *w){w->rec=NULL;}
static void efs_cv_broadcast(struct efs_cv *c){(void)c;}
static __attribute__((unused)) struct efs_watch other_pub; /* some other thread's publication */
struct efs_open_ref {efs_ino_t ino;uint32_t append_burst;uint64_t append_burst_ms,append_handoff_ms,append_last_ms;struct efs_watch *append_pub;int alisted;struct efs_open_ref *next;};
static void append_list_push(struct efs_open_ref *r){r->alisted=1;}
static struct efs_open_ref open_ref={.ino=1},*g_open_refs=&open_ref;
static struct efs_open_ref *open_ref_find(efs_ino_t ino){for(struct efs_open_ref *r=g_open_refs;r;r=r->next)if(r->ino==ino)return r;return NULL;}
/* K171: an identity is held through a wait only from its reservation's send on. */
static int inflight,wired;static unsigned id_waits,last_wait,full_from,full_to;
#define NO_UNSENT_IDENTITY assert(!inflight||wired)
struct efs_append_stage {int unused;};
static int wb_queued; /* K272: write-back jobs of the file still queued, one gone per look */
static __attribute__((unused)) int efs_wb_pending(efs_ino_t ino){(void)ino;return wb_queued&&wb_queued--;}
static int stage_again; /* the file's publication units are taken: every admission is refused */
static int efs_client_append_stage_enter(struct efs_append_stage *p){(void)p;return stage_again?-99:EFS_OK;}
static void efs_client_append_stage_leave(struct efs_append_stage *p){(void)p;}
#define EFS_ERR_AGAIN -99
static uint64_t cached_size;
static int flush_calls,flush_rc,clear_publish_on_wait,unit_rc;static unsigned pub_waits,unit_waits;
static uint64_t now,deadline;static unsigned calls,begins,ends,sleeps,last_sleep;
static unsigned rpc_takes; /* how long a reservation's answer takes */
static unsigned probe_takes; /* and a probe's */
/* K171: the reservation loop's wait on this clock (in a scope B after its latest move, clipped by the thread deadline;
 * the expiry rules are test_k171_progress.py's), and what it hands to the reservation's RPC and to the last abandon. */
static uint64_t rsv_deadline,cut_end;
#undef efs_wait_begin
#undef efs_wait_moved
#undef efs_wait_until
#undef efs_wait_scope_enter
#define efs_wait_begin(w) ((w)->unused=(int)now)
#define efs_wait_moved(w,at) ((void)fake_moves++,(w)->unused=(int)(at)>(w)->unused?(int)(at):(w)->unused)
/* ev_at: the operation's last event (a record of its flush applied); flushes make one until adv_until. */
static uint64_t ev_at,adv_until;static unsigned flush_takes;
static uint64_t fake_until(const struct efs_wait *w){uint64_t from=(uint64_t)w->unused>ev_at?(uint64_t)w->unused:ev_at,u=fake_scope?from+EFS_WAIT_B_MS:0;return deadline&&(!u||deadline<u)?deadline:u;}
#define efs_wait_until(w,source) ((void)(source),fake_until(w))
#define efs_wait_scope_enter(s,end) ((void)(s),cut_end=(end))
static unsigned owed_now,pub_after,owed_waits,owes,owed_kept,owe_held,holds;static int owed_wait_rc,file_held,settling;
static int accept_after,rpc_expires,contend,begin_failure,begin_release_after,extent_failure,other_held;
/* other_held: the writer this harness plays holds it, so the code under test does not. */
static void efs_buf_pressure_unlock(struct efs_qlock *l){int rc=other_held?EPERM:pthread_mutex_unlock(&l->m);assert(!rc);}
static int rpc_fail,fenced,foreign_calls,abandon_ok=1,probe_foreign,probe_rc;static unsigned abandons,bounded_abandons,probes;static int last_foreign;
static int efs_client_session_fenced(void) {return fenced;}
/* K15/W64: abandon runs after a sent attempt failed, before the identity is
 * released, never while this thread owns the append stripe. */
static int append_abandon_identity(efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,int bounded) {
 (void)ino;assert(len==8 && q->id.seq==42 && begins==ends+1 && file_held);
 if(!other_held){assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);}
 abandons++;if(bounded)bounded_abandons++;else assert(owes);
 return abandon_ok;
}
static struct efs_qlock *append_mu(efs_ino_t ino) {(void)ino;return &stripe;}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ((void)(w),efs_qlock_trylock(append_mu(i),i,op))
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
/* K191: the file table (test_k191_owed_abandon.py), scripted. owed_now: waits left
 * while another write holds the file or an abandon of it is owed; owed_wait_rc ends
 * the wait. file_held: this writer's hold, or what it left owed. */
struct append_owed {int slot;};
static __thread int t_shared_keep;static __thread struct append_owed *t_shared_kept;static __thread uint64_t t_shared_off;
static struct append_owed owe_rec;
static int append_abandon_owed_wait(efs_ino_t ino) {
 assert(ino==1 && owed_now && !file_held && !inflight);
 assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);
 owed_waits++;
 if(owed_wait_rc)return owed_wait_rc;
 owed_now--;return EFS_OK;
}
static int append_file_taken(efs_ino_t ino) {assert(ino==1);return owed_now>0;}
static struct append_owed *append_hold(efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,int slot);
static void append_owe(struct append_owed *o);
static void append_owed_settle(struct append_owed *o,int answered);
static uint64_t stats_now_ms(void) {return now;}
static uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
static int efs_client_rpc_past_deadline(void) {return deadline && now>=deadline;}
static int cancelled,cancel_in_rpc;
#undef efs_wait_cancelled /* k171_wait_stubs.h has a no-kill macro; this harness has its own */
static __attribute__((unused)) int efs_wait_cancelled(void) {return cancelled;}
static void usleep(unsigned micros) {
 NO_UNSENT_IDENTITY;
 if(other_held)assert(pthread_mutex_trylock(&stripe.m)==EBUSY);
 else {assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);}
 if(last_foreign&&abandon_ok==1)assert(!inflight);
 sleeps++;last_sleep=micros;now+=(micros+999)/1000;
 if(contend) {assert(!pthread_mutex_lock(&stripe.m));contend=0;other_held=1;}
}
static int efs_qlock_lock(struct efs_qlock *l,uint64_t ino,const char *op) {
 assert(ino==1 && !strcmp(op,"append"));
 NO_UNSENT_IDENTITY;
 for(;;){
  if(!pthread_mutex_trylock(&l->m))return EFS_OK;
  assert(other_held); /* else this thread takes it twice */
  if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;
  usleep(1000);
 }
}
/* The non-waiting take: begin_failure 1 = the window is full (-1), 2 = the
 * sequence space is used up (-2). */
static int efs_client_append_try_begin(struct efs_opid_req *q) {
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY); /* under the stripe */
 q->id.seq=0;
 if(deadline && now>=deadline)return -1;
 begins++;
 if(begins>=full_from && begins<=full_to)return -1;
 if(begin_failure){
  if(begin_release_after && begins>=(unsigned)begin_release_after)begin_failure=0;
  else return begin_failure==2?-2:-1;
 }
 q->id.seq=42;memset(q->id.client_uuid,0,16);q->id.client_uuid[0]=7;
 inflight++;assert(inflight<=1);return 7;
}
/* A held file's identity ends only with its hold. */
static void efs_client_append_end(int slot) {assert(slot==7 && (!file_held||settling));ends++;inflight--;wired=0;}
/* The hold: taken under the stripe before a send, kept over re-sends, ended by a
 * settle that ends the identity or turned into the owed abandon. */
static struct append_owed *append_hold(efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,int slot) {
 assert(ino==1 && len==8 && q->id.seq==42 && slot==7 && inflight==1);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY && !owed_now && !file_held);
 file_held=1;holds++;owe_rec.slot=slot;return &owe_rec;
}
static void append_owe(struct append_owed *o) {
 assert(o==&owe_rec && inflight==1 && file_held);
 owes++;owe_held=pthread_mutex_trylock(&stripe.m)==EBUSY;if(!owe_held)pthread_mutex_unlock(&stripe.m);
}
static void append_owed_settle(struct append_owed *o,int answered) {
 assert(o==&owe_rec && file_held);
 if(answered){settling=1;efs_client_append_end(o->slot);settling=file_held=0;}else owed_kept++;
}
/* The sleep for an identity: nothing held. It ends at the next change (600 ms
 * on, while one is scripted) or with its time. */
struct efs_append_turn {struct efs_append_turn *next;uint64_t order;};
static unsigned passes; /* the next sleeper told to look */
static void efs_client_opid_notify(void) {passes++;}
static int efs_client_append_turn_wait(struct efs_append_turn *turn,unsigned max_ms) {
 assert(!inflight);turn->order=1;
 assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);
 id_waits++;last_wait=max_ms;now+=begin_release_after?600:max_ms;
 return begin_release_after!=0; /* left because an identity ended */
}
static unsigned granted; /* K188: a grant, and only a grant, is handed to the REPORT side, with its content epoch (K194) */
static void efs_client_append_reserved(efs_ino_t ino,uint64_t epoch) {(void)ino;assert(accept_after&&calls==(unsigned)accept_after&&epoch==9);granted++;}

static int efs_client_rpc_append_reserve(uint32_t export,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,uint64_t *end,uint64_t *start,uint64_t *epoch) {
 (void)export;(void)ino;assert(q->id.seq==42 && inflight==1 && !owed_now && file_held);calls++;wired=1;
 if(cancel_in_rpc)cancelled=1;
 if(calls==pub_after){open_ref.append_pub=&other_pub;clear_publish_on_wait=1;}
 if(rpc_expires)now=deadline;
 rsv_deadline=deadline;now+=rpc_takes;last_foreign=0;
 if(foreign_calls&&calls<=(unsigned)foreign_calls){last_foreign=1;return EFS_ERR_FOREIGN_OPEN;}
 if(rpc_fail)return rpc_fail;
 if(accept_after && calls==(unsigned)accept_after){*start=100;*end=100+len;*epoch=9;return EFS_OK;}
 return EFS_ERR_BUSY;
}
/* K137: a probe runs under a slot held for that one request, never writes
 * (no abandon is counted for it) and answers FOREIGN_OPEN probe_foreign times. */
static int efs_client_rpc_append_probe(uint32_t export,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q) {
 (void)export;(void)ino;(void)len;assert(q->id.seq==42 && inflight==1 && !wired && !file_held);
 if(rpc_expires)now=deadline;
 probes++;now+=probe_takes;last_foreign=0;
 if(probes<=(unsigned)probe_foreign){last_foreign=1;return EFS_ERR_FOREIGN_OPEN;}
 return probe_rc;
}
/* K155: the holder query is asked only when the cause line is printed (the last refusal was
 * FOREIGN_OPEN). It is scripted here (hold_*); append_holder_query itself is the real one, so
 * the deadline save/restore and the unlock before the query are observed (stripe_free_at_query,
 * deadline_at_query). The caller's own uuid is byte 0 = 7 (efs_client_append_try_begin). */
static unsigned holder_asks,hold_n,hold_epoch[4],stripe_free_at_query,cause_lines,identity_lines;
static int hold_rc;static uint8_t hold_more,hold_uuid[4][16];static uint64_t deadline_at_query;
static char cause_line[600];
struct efs_append_holder {uint8_t uuid[16];uint32_t epoch;};
struct efs_msg_append_holders_reply {uint32_t n,shard;uint8_t more;struct efs_append_holder h[4];};
static int efs_client_rpc_append_holders(uint32_t export,efs_ino_t ino,struct efs_msg_append_holders_reply *out) {
 (void)export;(void)ino;holder_asks++;
 stripe_free_at_query=!pthread_mutex_trylock(&stripe.m);if(stripe_free_at_query)pthread_mutex_unlock(&stripe.m);
 deadline_at_query=deadline;
 if(hold_rc)return hold_rc;
 out->n=hold_n;out->shard=9;out->more=hold_more;
 for(unsigned i=0;i<hold_n;i++){memcpy(out->h[i].uuid,hold_uuid[i],16);out->h[i].epoch=hold_epoch[i];}
 return EFS_OK;
}
static void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
#define EFS_APPEND_HOLDER_MS 1000u
#include <stdarg.h>
static int cause_fprintf(FILE *f,const char *fmt,...) {
 (void)f;char b[sizeof(cause_line)];va_list ap;va_start(ap,fmt);int n=vsnprintf(b,sizeof(b),fmt,ap);va_end(ap);
 if(!strncmp(b,"append-no-identity",18))identity_lines++;
 if(!strncmp(b,"append-foreign-open",19)){memcpy(cause_line,b,sizeof(b));cause_lines++;}
 return n;
}
#define fprintf cause_fprintf
static int efs_dcache_trace_on(void) {return 0;}
static int efs_write_extent_valid(uint64_t off,uint64_t len,uint32_t cs) {(void)off;(void)len;(void)cs;return extent_failure;}
static void efs_client_stage_pin(efs_ino_t ino) {(void)ino;}
static void efs_rdcache_invalidate(efs_ino_t ino,uint32_t ci) {(void)ino;(void)ci;}
static void efs_client_lock_dir(efs_ino_t ino) {(void)ino;}
static void efs_client_unlock_dir(efs_ino_t ino) {(void)ino;}
static int efs_export_get_inode(struct test_export *e,efs_ino_t ino,struct efs_inode *row) {(void)e;(void)ino;row->size=cached_size;return 0;}
static void efs_export_set_size(struct test_export *e,efs_ino_t ino,uint64_t size) {(void)e;(void)ino;cached_size=size;}
static int efs_append_flush_report(const char *c,efs_ino_t ino) {NO_UNSENT_IDENTITY;(void)ino;flush_calls++;assert(stage_again?!strcmp(c,"reserve"):!!open_ref.append_pub);now+=flush_takes;if(now<=adv_until)ev_at=now;assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);return flush_rc;}
static __attribute__((unused)) int efs_open_append_published_wait(efs_ino_t ino, struct efs_wait *w) {
 (void)w;
 NO_UNSENT_IDENTITY;
 (void)ino;assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);pub_waits++;
 if(clear_publish_on_wait){open_ref.append_pub=NULL;clear_publish_on_wait=0;return EFS_OK;}
 now=deadline;return EFS_ERR_BUSY; /* it ran to the thread deadline */
}
static __attribute__((unused)) int efs_client_unit_wait_writers(efs_ino_t ino) {
 NO_UNSENT_IDENTITY;
 (void)ino;assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);unit_waits++;return unit_rc;
}
'''+fn('append_pub_start')+fn('append_pub_end')+fn('efs_open_append_handoff')+fn('efs_open_append_burst_note')+fn('efs_open_append_burst_begin')+fn('efs_open_append_burst_published')+fn('append_lock')+fn('append_retry_wait')+fn('append_holder_query')+sent_decls()+fn('append_publication_wait')+fn('append_identity_take')+too_late()+fn('append_release_sent')+reserve()+fn('append_publish_burst')+r'''
static void reset(void) {
 now=1000;deadline=2100;calls=begins=ends=sleeps=last_sleep=rpc_takes=probe_takes=0;
 cancelled=cancel_in_rpc=0;stage_again=0;ev_at=adv_until=flush_takes=0;
 accept_after=rpc_expires=contend=begin_failure=begin_release_after=extent_failure=other_held=0;
 fake_scope=fake_stall=0;rpc_fail=fenced=foreign_calls=inflight=probe_foreign=probe_rc=last_foreign=wired=0;id_waits=last_wait=full_from=full_to=0;abandon_ok=1;abandons=bounded_abandons=probes=holder_asks=passes=0;
 assert(!file_held||owed_kept); /* the case before left no hold behind */
 owed_now=pub_after=owed_waits=owes=owed_kept=owe_held=holds=owed_wait_rc=file_held=0;
 identity_lines=0;hold_rc=EFS_ERR_IO;hold_n=hold_more=cause_lines=stripe_free_at_query=0;cause_line[0]=0;memset(hold_uuid,0,sizeof(hold_uuid));memset(hold_epoch,0,sizeof(hold_epoch));
 cached_size=flush_calls=flush_rc=clear_publish_on_wait=unit_rc=0;pub_waits=unit_waits=0;open_ref=(struct efs_open_ref){.ino=1};
 assert(!pthread_mutex_lock(&stripe.m));
}
static void free_stripe(void) {assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);}
int main(void) {
 off_t off=0;
 /* Past the deadline even a free stripe is refused. */
 reset();pthread_mutex_unlock(&stripe.m);deadline=now;assert(append_lock(1,"append")==EFS_ERR_BUSY);free_stripe();
 reset();deadline=1000;
 assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && !calls && !begins && !ends && !abandons);free_stripe();
 reset();rpc_expires=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && !sleeps && ends==1 && abandons==1);free_stripe();
 /* Unknown outcome (transport loss after a granted reserve): abandon once. */
 reset();rpc_fail=EFS_ERR_IO;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && ends==1 && abandons==1);free_stripe();
 /* A fenced owner is cleaned by session cleanup, not by abandon. */
 reset();rpc_fail=EFS_ERR_FENCED;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && ends==1 && !abandons);free_stripe();
 reset();rpc_fail=EFS_ERR_IO;fenced=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && ends==1 && !abandons);free_stripe();
 /* The retry sleep and the relock stop where the deadline does. */
 reset();deadline=2001;rpc_takes=1000;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && sleeps==1 && last_sleep==1000 && now==2001);free_stripe();
 reset();deadline=2005;rpc_takes=1000;contend=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && now==2005 && ends==1);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 /* K191: with less than one answer time left no reservation is sent: no identity taken, nothing to abandon, EAGAIN. */
 reset();deadline=now+EFS_RPC_ANSWER_MS-1;accept_after=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && !calls && !begins && !ends && !abandons);free_stripe();
 reset();deadline=now+EFS_RPC_ANSWER_MS;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && calls==1);pthread_mutex_unlock(&stripe.m);
 /* A re-send too: the first got BUSY with time left, the second would go out short; it is abandoned instead. */
 reset();deadline=now+EFS_RPC_ANSWER_MS+1;accept_after=2;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && sleeps==1 && ends==1 && abandons==1);free_stripe();
 /* The time left is judged after the sleep for an identity, and the next sleeper is told to look. */
 reset();deadline=now+1500;begin_failure=1;begin_release_after=2;accept_after=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && id_waits==1 && begins==1 && !calls && !ends && !abandons && passes==1);free_stripe();
 reset();accept_after=3;
 assert(!append_reserve_offset(1,8,&off,NULL) && off==100 && calls==3 && begins==1 && ends==1 && !abandons);
 /* K143: the burst age clock starts at the successful reserve, after the wait (call 3 at now), not before the loop. */
 assert(open_ref.append_burst_ms==now && now>1000 && sleeps==2);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 /* A full window: one try, one sleep to the deadline with nothing held. */
 reset();begin_failure=1;assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && !calls && !ends && now==deadline && begins==1 && id_waits==1 && last_wait==1100 && passes==1);free_stripe();
 reset();begin_failure=1;begin_release_after=2;deadline=3000;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && begins==2 && calls==1 && ends==1 && now==1600 && off==100 && id_waits==1 && passes==1);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 /* Without a deadline: one second over all rounds. */
 reset();begin_failure=1;deadline=0;assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && begins==2 && id_waits==1 && last_wait==1000 && !calls && !ends);free_stripe();
 /* K171: in a wait scope without a deadline the sleep has B, not one second,
  * and each turn (an identity ended) starts it again: 59 turns outlast B. */
 reset();fake_scope=1;begin_failure=1;deadline=0;
 assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && begins==2 && id_waits==1 && last_wait==EFS_WAIT_B_MS && !calls);free_stripe();
 reset();fake_scope=1;begin_failure=1;deadline=0;begin_release_after=60;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && begins==60 && id_waits==59 && calls==1 && now>EFS_WAIT_B_MS+1000);pthread_mutex_unlock(&stripe.m);
 reset();begin_failure=2;assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && begins==1 && !id_waits && !calls && !ends && identity_lines==1);free_stripe();
 /* K171 step 3: no caller deadline. A reservation answered BUSY only after B is waited for once: what ends the
  * write() is the lack of progress, not the count of 400 rounds; the sent reservation is abandoned. */
 reset();fake_scope=1;deadline=0;rpc_takes=EFS_WAIT_B_MS;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && abandons==1 && !inflight);free_stripe();
 /* The reservation and the abandon after it both end where the loop does, and the thread deadline is restored. */
 assert(rsv_deadline==1000+EFS_WAIT_B_MS && cut_end==1000+EFS_WAIT_B_MS && !deadline);
 /* No reservation goes out with less than one answer time left before that end. */
 reset();fake_scope=1;deadline=0;rpc_takes=EFS_WAIT_B_MS-EFS_RPC_ANSWER_MS+1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && abandons==1 && !inflight);free_stripe();
 reset();accept_after=1;extent_failure=1;
 granted=0;assert(append_reserve_offset(1,8,&off,NULL)==-EFBIG && calls==1 && ends==1);assert(open_ref.append_burst_ms==1000);free_stripe();
 /* K191: nobody will write that range: it is abandoned, owed from under the stripe. */
 assert(abandons==1 && owes==1 && owe_held && !bounded_abandons);
 assert(!granted); /* K188: a refused extent is written by nobody, so nothing is owed for it */
 reset();accept_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && open_ref.append_burst_ms==1000);pthread_mutex_unlock(&stripe.m);
 /* a reserve that fails never starts the clock */
 reset();rpc_fail=EFS_ERR_IO;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && !open_ref.append_burst_ms);free_stripe();
 reset();accept_after=1;cached_size=1000;
 assert(!append_reserve_offset(1,8,&off,NULL) && cached_size==108);pthread_mutex_unlock(&stripe.m);
 reset();open_ref.append_handoff_ms=1003;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && calls==1 && now==1003);pthread_mutex_unlock(&stripe.m);
 /* A running publication is waited for, once, without the stripe; no poll. */
 reset();open_ref.append_pub=&other_pub;deadline=1005;
 assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && !calls && !begins && !ends && now==1005 && pub_waits==1 && !sleeps && open_ref.append_pub && !abandons);free_stripe();
 reset();open_ref.append_pub=&other_pub;clear_publish_on_wait=1;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && calls==1 && pub_waits==1 && !sleeps && !open_ref.append_pub);pthread_mutex_unlock(&stripe.m);
 reset();pthread_mutex_unlock(&stripe.m);open_ref.append_burst=32;
 assert(append_publish_burst(1)==EFS_OK && flush_calls==1 && !open_ref.append_pub && open_ref.append_handoff_ms==1100);free_stripe();
 reset();pthread_mutex_unlock(&stripe.m);open_ref.append_burst=32;flush_rc=EFS_ERR_IO;
 assert(append_publish_burst(1)==EFS_ERR_IO && flush_calls==1 && !open_ref.append_pub && !open_ref.append_handoff_ms);free_stripe();
 /* K137: the distinct foreign-OPEN status fences the identity once, frees the
  * slot for the wait and probes under a fresh one; each refusal of a real
  * reserve (the other mount reopened) is fenced again. */
 reset();deadline=100000;foreign_calls=3;accept_after=4;
 assert(!append_reserve_offset(1,8,&off,NULL) && off==100 && calls==4 && begins==7 && ends==7 && abandons==3 && bounded_abandons==3 && probes==3 && !inflight);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 /* A waiter under a foreign hold: one reserve, one abandon, then probes only
  * (each takes and returns its own slot); the clear probe leads to the reserve. */
 reset();deadline=100000;foreign_calls=1;probe_foreign=7;accept_after=2;
 assert(!append_reserve_offset(1,8,&off,NULL) && off==100 && calls==2 && abandons==1 && probes==8 && begins==10 && ends==10 && !inflight);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 /* The hold never ends: still one abandon, every poll a probe, no slot left. */
 /* K155: the attempt cap ends the wait while the caller owns the stripe (held at the print): the query runs with it released. */
 reset();deadline=0;foreign_calls=1;probe_foreign=100000;hold_rc=0;hold_n=1;hold_uuid[0][0]=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && cause_lines==1 && holder_asks==1);
 assert(stripe_free_at_query && deadline_at_query==now+1000 && deadline==0);free_stripe();
 reset();deadline=0;foreign_calls=1;probe_foreign=100000;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && abandons==1 && probes>=300 && probes<=400 && begins==ends && !inflight);free_stripe();
 /* K171: in a scope a refusal renews nothing. Probes that never reach a send still end B after the write() last
  * moved: here after one B of them, not after 400. */
 reset();fake_scope=1;deadline=0;foreign_calls=1;probe_foreign=100000;probe_takes=1000;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && probes>=20 && probes<=31 && begins==ends && !inflight);free_stripe();
 /* Quick probes: past 400 rounds, and B after it last moved. */
 reset();fake_scope=1;deadline=0;foreign_calls=1;probe_foreign=100000;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && probes>400 && probes<=700 && now>=1000+EFS_WAIT_B_MS-EFS_RPC_ANSWER_MS && begins==ends && !inflight);free_stripe();
 /* K171: other descriptors keep taking the file's units. No count of rounds: while the flushes advance the
  * write() goes on, and it ends B after the last advance. Nothing was sent. */
 {struct efs_append_stage st;
 reset();fake_scope=1;deadline=0;stage_again=1;flush_takes=100;adv_until=1000+3*EFS_WAIT_B_MS;
 assert(append_reserve_offset(1,8,&off,&st)==-EAGAIN && !calls && !begins && flush_calls>400 && now>=adv_until+EFS_WAIT_B_MS-flush_takes && now<=adv_until+EFS_WAIT_B_MS+flush_takes);free_stripe();
 /* Nothing advances: B from the start. */
 reset();fake_scope=1;deadline=0;stage_again=1;flush_takes=100;
 assert(append_reserve_offset(1,8,&off,&st)==-EAGAIN && !calls && now>=1000+EFS_WAIT_B_MS && now<=1000+EFS_WAIT_B_MS+flush_takes);free_stripe();}
 /* The budget ends while probing: no final abandon, nothing left to end. */
 reset();deadline=2050;foreign_calls=1;probe_foreign=100000;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && abandons==1 && begins==ends && !inflight && holder_asks==1);free_stripe();
 /* Only FOREIGN_OPEN is waited out: any other probe answer (BUSY because
  * cleanup is due, an error) goes to the real reserve, which alone can finish
  * the cleanup or report the error. */
/* K155: the owner published: the one FOREIGN_OPEN is followed by ordinary BUSY until the deadline; the write fails
  * but no cause line (no holder query) blames a session that holds nothing now. */
 reset();deadline=2050;foreign_calls=1;probe_foreign=0;probe_rc=EFS_ERR_BUSY;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls>=2 && holder_asks==0);free_stripe();
/* K155: the cause line. The budget ends while probing (last refusal FOREIGN_OPEN): the query runs once, with the stripe
  * released, inside its own bound (deadline restored afterwards); the caller's own uuid is skipped. */
 reset();deadline=2050;foreign_calls=1;probe_foreign=100000;hold_rc=0;hold_n=1;hold_uuid[0][0]=7;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && holder_asks==1 && cause_lines==1);
 assert(stripe_free_at_query && deadline_at_query==now+1000 && deadline==2050);
 assert(strstr(cause_line,"holder=none ") && strstr(cause_line,"holders=0 more=0") && strstr(cause_line,"may be retried"));free_stripe();
 reset();deadline=2050;foreign_calls=1;probe_foreign=100000;hold_rc=0;hold_n=2;hold_uuid[0][0]=7;hold_uuid[1][0]=1;hold_epoch[1]=5;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && cause_lines==1);
 assert(strstr(cause_line,"holder=01000000000000000000000000000000 epoch=5 shard=9 holders=1 more=0") && strstr(cause_line,"fence it if it is dead"));free_stripe();
 reset();deadline=2050;foreign_calls=1;probe_foreign=100000;hold_rc=0;hold_n=3;hold_more=1;hold_uuid[0][0]=1;hold_epoch[0]=2;hold_uuid[1][0]=7;hold_uuid[2][0]=2;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && cause_lines==1);
 assert(strstr(cause_line,"holder=01000000000000000000000000000000 epoch=2 shard=9 holders=2 more=1"));free_stripe();
 reset();deadline=2050;foreign_calls=1;probe_foreign=100000;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && cause_lines==1);
 assert(strstr(cause_line,"holder=unknown ") && strstr(cause_line,"holders=0 more=0") && strstr(cause_line,"query failed") && deadline==2050);free_stripe();
 reset();deadline=100000;foreign_calls=1;probe_foreign=0;probe_rc=EFS_ERR_BUSY;accept_after=2;
 assert(!append_reserve_offset(1,8,&off,NULL) && off==100 && calls==2 && abandons==1 && probes==1 && begins==3 && ends==3 && !inflight);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 reset();deadline=100000;foreign_calls=1;probe_foreign=0;probe_rc=EFS_ERR_IO;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls>=2 && abandons>=2 && probes==1);free_stripe();
 /* The fence is not delivered: keep the identity (no new begin, no probe). */
 reset();deadline=100000;foreign_calls=2;abandon_ok=0;accept_after=3;
 assert(!append_reserve_offset(1,8,&off,NULL) && calls==3 && begins==1 && ends==1 && abandons==2 && !probes);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 /* N2: the fence found a copy already applied and kept it (answer 2): the
  * identity is kept and replayed (no new begin, no probe, no second abandon),
  * and the write lands at that copy's offset, as on devel. */
 reset();deadline=100000;foreign_calls=1;abandon_ok=2;accept_after=2;
 assert(!append_reserve_offset(1,8,&off,NULL) && off==100 && calls==2 && begins==1 && ends==1 && abandons==1 && !probes);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 /* A full window at the probe (the takes after the first reserve are refused): sleep, then probe. */
 /* 500 sleeps, more than the 400 attempts. */
 reset();deadline=1000000;foreign_calls=1;accept_after=2;full_from=2;full_to=501;begin_release_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && calls==2 && probes==1 && id_waits==500 && begins==503 && ends==3 && !inflight);
 assert(pthread_mutex_trylock(&stripe.m)==EBUSY);pthread_mutex_unlock(&stripe.m);
 /* K171: a foreign refusal, its fence not delivered, then ordinary BUSY until
  * no time is left: only the last answer counts, so no holder is asked. */
 reset();deadline=2050;foreign_calls=1;abandon_ok=0;accept_after=100000;
 /* K191: its final abandon is not delivered either: the identity stays owed. */
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls>=2 && begins==ends+1 && inflight==1 && owed_kept==1 && holder_asks==0);free_stripe();
 /* K191: an abandon is owed from under the stripe; answered, its identity ends;
  * unanswered, the identity stays with the table. A fenced mount owes nothing. */
 reset();rpc_fail=EFS_ERR_IO;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && owes==1 && owe_held && !owed_kept && ends==1 && !inflight);free_stripe();
 reset();rpc_fail=EFS_ERR_IO;abandon_ok=0;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && abandons==1 && owes==1 && owe_held && owed_kept==1 && !ends && inflight==1);free_stripe();
 reset();rpc_fail=EFS_ERR_FENCED;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && !owes && ends==1);free_stripe();
 /* K191: a file another write holds, or one with an owed abandon: no identity is
  * taken for it, the stripe is free through the wait, then the write goes. */
 reset();deadline=100000;owed_now=1;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && owed_waits==1 && calls==1 && holds==1 && begins==1 && ends==1 && !abandons && !owes && !file_held);pthread_mutex_unlock(&stripe.m);
 /* Still taken when the wait ends: nothing sent, no identity taken, EAGAIN. */
 reset();owed_now=1;owed_wait_rc=EFS_ERR_BUSY;accept_after=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && owed_waits==1 && !calls && !holds && !begins && !ends && !abandons && !owes && !inflight);free_stripe();
 /* Such a wait is no attempt of the 400. */
 reset();deadline=1000000;owed_now=500;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,NULL) && owed_waits==500 && calls==1 && begins==1 && ends==1);pthread_mutex_unlock(&stripe.m);
 /* One hold from the first send over every re-send, released with the grant
  * (each send and each fence above asserts that it is held). */
 reset();deadline=100000;accept_after=3;
 assert(!append_reserve_offset(1,8,&off,NULL) && calls==3 && holds==1 && begins==1 && ends==1 && !file_held && !owes);pthread_mutex_unlock(&stripe.m);
 /* A delivered fence releases it (the probe runs without one, the reserve after
  * it takes it again); an undelivered fence keeps it for the replay. */
 reset();deadline=100000;foreign_calls=1;accept_after=2;
 assert(!append_reserve_offset(1,8,&off,NULL) && calls==2 && probes==1 && holds==2 && abandons==1 && !file_held && !owes);pthread_mutex_unlock(&stripe.m);
 reset();deadline=100000;foreign_calls=1;abandon_ok=0;accept_after=2;
 assert(!append_reserve_offset(1,8,&off,NULL) && calls==2 && !probes && holds==1 && abandons==1 && !file_held && !owes);pthread_mutex_unlock(&stripe.m);
 /* The same before a wait for the file's publication, after a BUSY. */
 reset();deadline=100000;pub_after=1;accept_after=2;
 assert(!append_reserve_offset(1,8,&off,NULL) && pub_waits==1 && calls==2 && bounded_abandons==1 && holds==2 && begins==2 && ends==2 && !file_held && !owes);pthread_mutex_unlock(&stripe.m);
 reset();deadline=100000;pub_after=1;accept_after=2;abandon_ok=0;
 assert(!append_reserve_offset(1,8,&off,NULL) && pub_waits==1 && calls==2 && bounded_abandons==1 && holds==1 && begins==1 && ends==1 && !file_held && !owes);pthread_mutex_unlock(&stripe.m);
 /* Budget expiry while refused over and over: nothing leaks. */
 reset();deadline=2003;foreign_calls=1000;
 /* K191: the last probe found the file free and the reserve after it was not sent: nothing exists, EAGAIN. */
 assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && begins==ends && !inflight && calls==abandons);
 assert(granted);
 /* K171: a cancelled writer (its process is being killed) sends nothing more. Before the first round: no identity,
  * nothing to abandon. While a reservation is out: no further round, and the identity is abandoned. */
 reset();deadline=100000;cancelled=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EAGAIN && !calls && !begins && !ends && !abandons);free_stripe();
 reset();deadline=100000;cancel_in_rpc=1;
 assert(append_reserve_offset(1,8,&off,NULL)==-EIO && calls==1 && ends==1 && abandons==1);free_stripe();
 return 0;
}
'''
code2=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef uint64_t efs_ino_t;
#define EFS_OK 0
#define EFS_ERR_BUSY -1
#define EFS_ERR_FENCED -27
#define EFS_ERR_INVAL -3
#define EFS_ERR_PROTO -4
#define EFS_ERR_NOT_FOUND -5
#define EFS_ERR_UNREGISTERED -6
#define EFS_ERR_NOT_PRIMARY -7
#define EFS_ERR_NET -8
struct efs_opid_req {struct {uint64_t seq;} id;};
static struct {uint32_t export_id;} g_client;
static uint64_t now,deadline,seen_deadline;static int rpc_rc,rpc_calls,retired_out,fenced;
static uint64_t stats_now_ms(void){return now;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static __attribute__((unused)) int efs_client_rpc_past_deadline(void){return deadline && now>=deadline;}
static int efs_client_session_fenced(void){return fenced;}
static void usleep(unsigned us){now+=(us+999)/1000;}
static int fence_calls;
static int efs_client_rpc_append_abandon(uint32_t e,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,int *retired){
 (void)e;(void)ino;(void)len;(void)q;rpc_calls++;seen_deadline=deadline;*retired=retired_out;return rpc_rc;}
static int efs_client_rpc_append_fence(uint32_t e,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,int *retired){
 fence_calls++;return efs_client_rpc_append_abandon(e,ino,len,q,retired);}
#define EFS_APPEND_ABANDON_MS 10000u
'''+fn('append_abandon_answered')+fn('append_abandon_identity')+r'''
static void r2(void){now=1000;deadline=0;rpc_rc=EFS_OK;rpc_calls=0;retired_out=0;fenced=0;seen_deadline=0;fake_scope=fake_stall=0;}
int main(void){
 struct efs_opid_req q={.id={42}};
 /* K191: the final abandon answers 1 when a verdict ended it, 0 when it is
  * still owed: OK and the verdicts below end it, anything else is sent again to
  * the end of the bound. */
 static const int ends_it[]={EFS_OK,EFS_ERR_FENCED,EFS_ERR_INVAL,EFS_ERR_PROTO,EFS_ERR_NOT_FOUND};
 static const int sent_again[]={EFS_ERR_BUSY,EFS_ERR_NOT_PRIMARY,EFS_ERR_UNREGISTERED,EFS_ERR_NET};
 for(unsigned i=0;i<5;i++){r2();rpc_rc=ends_it[i];assert(append_abandon_identity(1,8,&q,0)==1 && rpc_calls==1);}
 for(unsigned i=0;i<4;i++){r2();rpc_rc=sent_again[i];assert(append_abandon_identity(1,8,&q,0)==0 && rpc_calls>1 && now>=11000);}
 /* The fence answers 1 only when it was applied. */
 r2();rpc_rc=EFS_ERR_NOT_FOUND;assert(append_abandon_identity(1,8,&q,1)==0 && rpc_calls==1);
 r2();assert(append_abandon_identity(1,8,&q,0)==1 && rpc_calls==1);
 r2();rpc_rc=EFS_ERR_BUSY;fenced=1;assert(append_abandon_identity(1,8,&q,0)==1 && rpc_calls==1);
 /* The fence stays inside the caller's deadline; the final abandon does not,
  * and the caller's deadline is restored either way. */
 r2();deadline=1500;assert(append_abandon_identity(1,8,&q,1)==1 && seen_deadline==1500 && deadline==1500);
 r2();deadline=1500;rpc_rc=EFS_ERR_BUSY;assert(append_abandon_identity(1,8,&q,1)==0 && now>=1500 && now<1600 && deadline==1500);
 r2();deadline=1500;assert(append_abandon_identity(1,8,&q,0)==1 && seen_deadline==11000 && deadline==1500);
 r2();deadline=0;assert(append_abandon_identity(1,8,&q,1)==1 && seen_deadline==11000 && deadline==0);
 /* The bounded call is the K137 fence (keeps an applied copy: answer 2); the
  * final abandon is not (it retires, answer 1 whatever the copy was). */
 r2();fence_calls=0;retired_out=2;assert(append_abandon_identity(1,8,&q,1)==2 && fence_calls==1);
 r2();fence_calls=0;retired_out=2;assert(append_abandon_identity(1,8,&q,0)==1 && !fence_calls);
 /* Past the end of the call's wait scope an RPC sends nothing: the abandon is
  * owed at once, with no send, no sleep and the deadline restored. */
 r2();deadline=900;fake_scope=fake_stall=1;
 assert(append_abandon_identity(1,8,&q,0)==0 && !rpc_calls && now==1000 && deadline==900);
 /* A scope that ends after a send ends the loop there. */
 r2();rpc_rc=EFS_ERR_BUSY;fake_scope=1;fake_stall=2;
 assert(append_abandon_identity(1,8,&q,0)==0 && rpc_calls==1 && now<1100);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-budget-') as d:
 p2=Path(d)/'t2.c';p2.write_text(code2)
 subprocess.run(['cc','-std=gnu11', '-include', str(root/'tests/k171_wait_stubs.h'),'-Wall','-Wextra','-Werror',str(p2),'-o',str(p2.with_suffix(''))],check=True)
 subprocess.run([str(p2.with_suffix(''))],check=True,timeout=5)
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11', '-include', str(root/'tests/k171_wait_stubs.h'),'-pthread','-Wall','-Wextra','-Werror',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('append reservation: identity/deadline/stripe ownership, lower authoritative EOF, publication failure, bounded all-writer handoff and unknown-outcome abandon PASS')
