#!/usr/bin/env python3
"""K226: close() removes the process's fcntl() record locks on the file (POSIX, fcntl(2) "Advisory record locking").

The product text of src/client/efs_fuse/plock_init.c (the lock table, F_SETLK/F_SETLKW and the release at FLUSH) and
of ll_flush_run (ll_run.c) is compiled against a model of the server's records: a grant replaces the owner's
overlapping records and stores the number of the request, a release removes the owner's records over its range that
its number covers (struct efs_lock_order: its own number and the F_SETLKW still waiting when it was made are not
covered; src/meta/lock.c), and a release is answered BUSY while a blocking request of the same owner and an overlapping range
is in flight (open.c, open_wait_barrier). The kernel sends FLUSH with the closing process's lock owner for every
close(), exit and kill; the harness calls ll_flush_run as it does.

  test_k226_record_lock_release.py            the cases
  test_k226_record_lock_release.py --mutants  each mutant of the product text must fail them
EFS_FUSE_SOURCE-style overrides: EFS_K226_PLOCK and EFS_K226_LL_RUN name replacement source files."""
import os, shlex, subprocess, sys, tempfile
from pathlib import Path
from sanitize_env import cflags, wrap, timeout

root = Path(__file__).resolve().parents[1]


def sources():
    p = Path(os.environ.get('EFS_K226_PLOCK', root / 'src/client/efs_fuse/plock_init.c')).read_text()
    r = Path(os.environ.get('EFS_K226_LL_RUN', root / 'src/client/efs_fuse/ll_run.c')).read_text()
    a = p.index('struct efs_plock {')
    plock = p[a:p.index('int efs_fuse_flock_ino(')]
    a = r.index('void ll_flush_run(')
    return plock, r[a:r.index('\n}\n', a) + 3]


HEAD = r'''
#include "efs/protocol.h"
#include "efs/lock.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>
#ifndef OFF_MAX
#define OFF_MAX ((off_t)(((unsigned long long)1 << (sizeof(off_t) * 8 - 1)) - 1))
#endif
typedef uint64_t fuse_ino_t;
typedef void *fuse_req_t;
struct fuse_file_info {uint64_t fh,lock_owner;};
/* K228: no kernel request here (t_req stays NULL: nothing arms an interrupt); the interrupt itself is the mounted test's. */
static __thread fuse_req_t t_req;static __thread uint64_t ll_t0;
struct efs_open_intr {pthread_mutex_t mu;};
static void efs_open_intr_init(struct efs_open_intr*in){pthread_mutex_init(&in->mu,NULL);}
static void efs_open_intr_set(struct efs_open_intr*in){(void)in;}
static void efs_open_intr_fire(struct efs_open_intr*in){(void)in;}
static int efs_open_intr_fired(struct efs_open_intr*in){(void)in;return 0;}
static void fuse_req_interrupt_func(fuse_req_t r,void(*f)(fuse_req_t,void*),void*d){(void)r;(void)f;(void)d;}
static struct {unsigned export_id;uint64_t flock_token;} g_client={1,1234};
static efs_ino_t efs_file_ino(const struct fuse_file_info*f,efs_ino_t fallback){return f?(f->fh&0xffffffffu):fallback;} /* fh: the open file description in the high half */
static uint64_t append_end_offset(efs_ino_t i){(void)i;return 0;}
static int efs_rc_to_errno(int rc){return rc==EFS_OK?0:rc==EFS_ERR_AGAIN?-EAGAIN:rc==EFS_ERR_NOLCK?-ENOLCK:-EIO;}

/* The model of the server and of open.c's barrier. */
#define NREC 512
struct rec_s {efs_ino_t ino;uint64_t owner,start,end,seq;int ex,used;};
static struct rec_s rec[NREC];
static struct {efs_ino_t ino;uint64_t owner,start,end;int used;} flight[NREC];
static pthread_mutex_t srv=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t srv_cv=PTHREAD_COND_INITIALIZER;
static unsigned releases,whole_releases,grants;
static int fail_rc,fail_count;           /* the next releases answer this, and remove nothing */
#define SETFC(v) do{pthread_mutex_lock(&srv);fail_count=(v);pthread_mutex_unlock(&srv);}while(0) /* the stubs run on waiter threads */
static uint64_t last_owner,last_start,last_end;
static efs_ino_t sent[4096];static unsigned nsent;    /* the file of every release sent, in order */
static int calloc_fail;                  /* the next calloc fails */
static void *harness_calloc(size_t n,size_t m){if(__atomic_exchange_n(&calloc_fail,0,__ATOMIC_ACQ_REL))return NULL;return calloc(n,m);}
#define calloc harness_calloc
static int gate_on,gate_entered;         /* a grant waits inside the member until the gate is opened */
static void (*after_release)(void);      /* runs once, after the next release of any range was applied */
static void (*after_part)(void);         /* runs once, after the next release of one range was applied */
static __thread uint64_t deadline;
static uint64_t clock_ms=1000,deadline_seen;
static int overlap(uint64_t a,uint64_t b,uint64_t c,uint64_t d){return a<d && c<b;}
static unsigned held(efs_ino_t ino,uint64_t owner){unsigned n=0;pthread_mutex_lock(&srv);
 for(int i=0;i<NREC;i++)n+=rec[i].used && rec[i].ino==ino && rec[i].owner==(g_client.flock_token^owner);
 pthread_mutex_unlock(&srv);return n;}
/* K227: the member cuts the range out of each record of the owner it overlaps; the parts outside stay. srv held. */
static int covers(const struct efs_lock_order *o,uint64_t seq){
 if(!o || !o->seq)return 1;
 if(seq>o->seq)return 0;
 for(uint32_t i=0;i<o->nexc;i++){if(o->exc[i]==seq)return 0;}
 return 1;}
static void cut(efs_ino_t ino,uint64_t owner,uint64_t start,uint64_t end,const struct efs_lock_order *o,int release){
 for(int i=0;i<NREC;i++)if(rec[i].used && rec[i].ino==ino && rec[i].owner==owner && overlap(start,end,rec[i].start,rec[i].end) &&
    (!release || covers(o,rec[i].seq))){
  uint64_t rs=rec[i].start,re=rec[i].end,rq=rec[i].seq;int ex=rec[i].ex;rec[i].used=0;
  for(int part=0;part<2;part++){
   uint64_t ps=part?end:rs,pe=part?re:start;if(part?end>=re:rs>=start)continue;
   for(int j=0;j<NREC;j++)if(!rec[j].used){rec[j]=(struct rec_s){.used=1,.ino=ino,.owner=owner,.start=ps,.end=pe,.ex=ex,.seq=rq};break;}}}}
/* The bytes [s,e) are all covered by the owner's records. */
static int covered(efs_ino_t ino,uint64_t owner,uint64_t s,uint64_t e){
 pthread_mutex_lock(&srv);int ok=1;
 for(uint64_t b=s;b<e && ok;b++){int in=0;
  for(int i=0;i<NREC;i++)in|=rec[i].used && rec[i].ino==ino && rec[i].owner==(g_client.flock_token^owner) && rec[i].start<=b && b<rec[i].end;
  ok=in;}
 pthread_mutex_unlock(&srv);return ok;}
static void (*before_grant)(void);       /* runs once, before the next grant is applied (outside the lock) */
static int srv_call(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner,uint64_t start,uint64_t end,
                    const struct efs_lock_order *ord,struct efs_msg_inode_reply *out)
{
 (void)out;assert(ord && ord->nexc<=EFS_LOCK_EXC_MAX && !ord->pad);assert(ex==1 && (op&EFS_FLOCK_FCNTL)); /* K226 sends nothing in the flock() domain */
 if(!start && !end)end=UINT64_MAX;
 pthread_mutex_lock(&srv);
 if(op&EFS_FLOCK_UN) {
  releases++;if(nsent<4096)sent[nsent++]=ino;whole_releases+=!start && end==UINT64_MAX;last_owner=owner;last_start=start;last_end=end;deadline_seen=deadline;
  for(int i=0;i<NREC;i++)if(flight[i].used && flight[i].ino==ino && flight[i].owner==owner &&
     overlap(start,end,flight[i].start,flight[i].end)){pthread_mutex_unlock(&srv);return EFS_ERR_BUSY;}
  if(fail_count){fail_count--;int rc=fail_rc;pthread_mutex_unlock(&srv);return rc;}
  cut(ino,owner,start,end,ord,1);
  pthread_cond_broadcast(&srv_cv);pthread_mutex_unlock(&srv);
  if(after_release){void (*h)(void)=after_release;after_release=NULL;h();}
  if(after_part && (start || end!=UINT64_MAX)){void (*h)(void)=after_part;after_part=NULL;h();}
  return EFS_OK;
 }
 if(before_grant){void (*h)(void)=before_grant;before_grant=NULL;pthread_mutex_unlock(&srv);h();pthread_mutex_lock(&srv);}
 if(gate_on){__atomic_store_n(&gate_entered,1,__ATOMIC_RELEASE);pthread_cond_broadcast(&srv_cv);while(gate_on)pthread_cond_wait(&srv_cv,&srv);}
 int ex_lock=!!(op&EFS_FLOCK_EX),slot=-1;
 if(op&EFS_FLOCK_WAIT)for(int i=0;i<NREC;i++)if(!flight[i].used){slot=i;flight[i].used=1;flight[i].ino=ino;
   flight[i].owner=owner;flight[i].start=start;flight[i].end=end;break;}
 for(;;) {
  int blocked=0;
  for(int i=0;i<NREC;i++)blocked|=rec[i].used && rec[i].ino==ino && rec[i].owner!=owner && (ex_lock||rec[i].ex) &&
    overlap(start,end,rec[i].start,rec[i].end);
  if(!blocked)break;
  if(slot<0){pthread_mutex_unlock(&srv);return EFS_ERR_AGAIN;}
  pthread_cond_wait(&srv_cv,&srv);
 }
 cut(ino,owner,start,end,ord,0);
 for(int i=0;;i++){assert(i<NREC);if(!rec[i].used){rec[i].used=1;rec[i].ino=ino;rec[i].owner=owner;rec[i].start=start;
   rec[i].end=end;rec[i].ex=ex_lock;rec[i].seq=ord->seq;break;}}
 if(slot>=0)flight[slot].used=0;
 grants++;pthread_mutex_unlock(&srv);return EFS_OK;
}
static int ref_gone;                    /* the mount no longer holds the file open: efs_open_lock_call refuses (STALE) */
static int efs_client_rpc_flock_range(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner,uint64_t s,uint64_t e,
                                      struct efs_msg_inode_reply *out){(void)ex;(void)ino;(void)op;(void)owner;(void)s;(void)e;(void)out;return EFS_ERR_INVAL;}
static int efs_client_rpc_flock_ordered(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner,uint64_t s,uint64_t e,
                                        const struct efs_lock_order *ord,struct efs_msg_inode_reply *out)
{return srv_call(ex,ino,op,owner,s,e,ord,out);}
static int efs_open_lock_call(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner,uint64_t start,uint64_t end,
                              const struct efs_lock_order *ord,struct efs_msg_inode_reply *out)
{
 if(ref_gone)return EFS_ERR_STALE;
 return srv_call(ex,ino,op,owner,start,end,ord,out);
}
static uint64_t stats_now_ms(void){return __atomic_load_n(&clock_ms,__ATOMIC_RELAXED);}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int efs_client_rpc_past_deadline(void){return deadline && stats_now_ms()>=deadline;}
static uint64_t efs_client_opid_sig(void){return 0;}
static unsigned waits;
static void efs_client_opid_wait_changed(uint64_t s,unsigned ms){(void)s;assert(ms);waits++;
 __atomic_add_fetch(&clock_ms,ms>1000?1000:ms,__ATOMIC_RELAXED);}

/* ll_flush_run's surroundings. */
static __thread fuse_req_t t_req;static __thread uint64_t ll_t0;
static int data_rc,flushed,replied,reply_rc;
static unsigned releases_at_flush,releases_at_reply;
static void lookup_memo_mutation_begin(void){}
static void lookup_memo_mutation_end(void){}
static int efs_fuse_flush_ino(fuse_ino_t i,struct fuse_file_info*f){(void)i;(void)f;flushed++;releases_at_flush=releases;return data_rc;}
static void fuse_reply_err(fuse_req_t r,int e){(void)r;__atomic_add_fetch(&replied,1,__ATOMIC_RELAXED);reply_rc=e;releases_at_reply=releases;}
int efs_fuse_plock_flush(fuse_ino_t ino,struct fuse_file_info*fi); /* absent in the unfixed tree: never called there */
'''

CASES = r'''
#define A 7001u
#define B 7002u
#define C 7003u
static int setlk(efs_ino_t ino,uint64_t owner,int type,off_t start,off_t len,int sleep){
 struct fuse_file_info f={.fh=ino,.lock_owner=owner};
 struct flock l={.l_type=type,.l_whence=SEEK_SET,.l_start=start,.l_len=len};
 return efs_fuse_setlk_ino(ino,&f,&l,sleep);}
static int setlk_d(efs_ino_t ino,uint64_t owner,uint64_t desc,int type,off_t start,off_t len,int sleep){
 struct fuse_file_info f={.fh=ino|(desc<<32),.lock_owner=owner};
 struct flock l={.l_type=type,.l_whence=SEEK_SET,.l_start=start,.l_len=len};
 return efs_fuse_setlk_ino(ino,&f,&l,sleep);}
static void release_of(efs_ino_t ino,uint64_t desc){struct fuse_file_info f={.fh=ino|(desc<<32),.lock_owner=0};
 efs_fuse_plock_release_desc(ino,&f);}
static void flush_of(efs_ino_t ino,uint64_t owner){struct fuse_file_info f={.fh=ino,.lock_owner=owner};
 ll_flush_run(NULL,ino,&f);}
static void foreign(efs_ino_t ino,uint64_t s,uint64_t e){pthread_mutex_lock(&srv);assert(!rec[NREC-1].used);
 rec[NREC-1].used=1;rec[NREC-1].ino=ino;rec[NREC-1].owner=999999;rec[NREC-1].start=s;rec[NREC-1].end=e;rec[NREC-1].ex=1;
 pthread_mutex_unlock(&srv);}
static void foreign_end(void){pthread_mutex_lock(&srv);rec[NREC-1].used=0;pthread_cond_broadcast(&srv_cv);pthread_mutex_unlock(&srv);}
static int in_flight(void){int n=0;pthread_mutex_lock(&srv);for(int i=0;i<NREC;i++)n+=flight[i].used;pthread_mutex_unlock(&srv);return n;}
static void reset(void){memset(rec,0,sizeof(rec));releases=whole_releases=waits=0;SETFC(0);data_rc=0;ref_gone=0;}
struct waiter {efs_ino_t ino;uint64_t owner;off_t start,len;int rc,done;};
static void *wait_run(void *p){struct waiter *w=p;w->rc=setlk(w->ino,w->owner,F_WRLCK,w->start,w->len,1);
 __atomic_store_n(&w->done,1,__ATOMIC_RELEASE);return NULL;}
static struct efs_plock *stale;
static void stale_row(void){struct efs_plock *n=calloc(1,sizeof(*n));pthread_mutex_lock(&g_plock_mu);
 n->ino=4097;n->owner=B;n->start=10;n->end=20;n->type=F_WRLCK;n->next=g_plocks;g_plocks=n;stale=n;pthread_mutex_unlock(&g_plock_mu);}
static void remove_stale_row(void){pthread_mutex_lock(&g_plock_mu);
 for(struct efs_plock **pp=&g_plocks;*pp;pp=&(*pp)->next)if(*pp==stale){*pp=stale->next;free(stale);break;}
 stale=NULL;pthread_mutex_unlock(&g_plock_mu);}
static void settle(void){struct timespec t={0,20000000};nanosleep(&t,NULL);}
static struct waiter *parked;
static struct waiter *late;static pthread_t late_t;
static void open_gate_and_join(void){pthread_mutex_lock(&srv);gate_on=0;pthread_cond_broadcast(&srv_cv);pthread_mutex_unlock(&srv);
 pthread_join(late_t,NULL);}
static void *late_run(void *p){struct waiter *w=p;w->rc=setlk(w->ino,w->owner,F_WRLCK,w->start,w->len,0);
 __atomic_store_n(&w->done,1,__ATOMIC_RELEASE);return NULL;}
static void settle(void);
static void grant_now(void){foreign_end();for(int i=0;i<500 && !__atomic_load_n(&parked->done,__ATOMIC_ACQUIRE);i++){settle();}
 assert(__atomic_load_n(&parked->done,__ATOMIC_ACQUIRE));}
static void finish(struct waiter *w,pthread_t t){for(int i=0;i<500 && !__atomic_load_n(&w->done,__ATOMIC_ACQUIRE);i++){settle();}
 assert(__atomic_load_n(&w->done,__ATOMIC_ACQUIRE) && "the blocked F_SETLKW was never granted");
 pthread_join(t,NULL);assert(w->rc==0);}

int main(void){
 efs_ino_t f=4097;
 /* A file this mount never locked: close() sends nothing. */
 flush_of(f,A);assert(releases==0 && flushed==1 && replied==1 && reply_rc==0);
 /* close() removes the owner's locks, whole file, FCNTL domain, after the data flush and before the reply. */
 assert(!setlk(f,A,F_WRLCK,0,100,0));assert(!setlk(f,A,F_RDLCK,200,0,0));assert(held(f,A)==2);
 flush_of(f,A);
 assert(held(f,A)==0 && "close() left the record locks held");
 assert(releases==1 && whole_releases==1 && last_owner==(1234^A));
 assert(releases_at_flush==0 && releases_at_reply==1 && reply_rc==0);
 assert(!efs_client_ino_has_plock(f));
 flush_of(f,A);assert(releases==1); /* nothing left: no RPC */
 /* Another file and another owner (a forked child's descriptors) release nothing. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));
 flush_of(f,C);flush_of(f+1,A);assert(releases==0 && held(f,A)==1);
 assert(setlk(f,B,F_WRLCK,0,0,0)==-EAGAIN);
 flush_of(f,A);assert(held(f,A)==0 && !setlk(f,B,F_WRLCK,0,0,0));
 flush_of(f,B);assert(held(f,B)==0);
 /* A partial F_UNLCK leaves the rest of the range, in the row and in the member's record: close() removes it. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));assert(!setlk(f,A,F_UNLCK,0,50,0));
 assert(efs_client_ino_has_plock(f) && held(f,A)==1);
 flush_of(f,A);assert(held(f,A)==0 && !efs_client_ino_has_plock(f) && "a part of a range stayed after close()");
 /* A whole-file F_UNLCK that succeeded leaves nothing to do at close(). */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));assert(!setlk(f,A,F_UNLCK,0,0,0));assert(releases==1);
 flush_of(f,A);assert(releases==1);
 /* One that failed leaves the mark. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;SETFC(1);assert(setlk(f,A,F_UNLCK,0,0,0)==-EIO);
 flush_of(f,A);assert(held(f,A)==0 && releases==2);
 /* The data flush fails: the locks go all the same and close() reports the data error. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));data_rc=-EIO;flush_of(f,A);assert(reply_rc==EIO && held(f,A)==0);
 /* A waiter of the same mount, asleep in the mount's table, is granted by the other owner's close(). */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));
 {struct waiter w={f,B,0,0,-1,0};pthread_t t;assert(!pthread_create(&t,NULL,wait_run,&w));settle();
  assert(!__atomic_load_n(&w.done,__ATOMIC_ACQUIRE));flush_of(f,A);finish(&w,t);}
 assert(held(f,B)==1);flush_of(f,B);assert(held(f,B)==0);
 /* One thread of A waits in F_SETLKW (another mount holds the range) while another closes: A's held locks go, the
  * wait goes on, and the lock it is granted later goes at the next close(). */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));foreign(f,500,600);
 {struct waiter w={f,A,500,100,-1,0};pthread_t t;assert(!pthread_create(&t,NULL,wait_run,&w));
  for(int i=0;i<500 && !in_flight();i++){settle();}assert(in_flight());
  flush_of(f,A);assert(held(f,A)==0 && "close() beside a blocked F_SETLKW released nothing");assert(waits==0);
  assert(!__atomic_load_n(&w.done,__ATOMIC_ACQUIRE));
  foreign_end();finish(&w,t);}
 assert(held(f,A)==1);flush_of(f,A);assert(held(f,A)==0);
 /* The same, with the wait granted before that close() has finished: the mark stays for the next one. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));foreign(f,500,600);
 {struct waiter w={f,A,500,100,-1,0};pthread_t t;assert(!pthread_create(&t,NULL,wait_run,&w));
  for(int i=0;i<500 && !in_flight();i++){settle();}assert(in_flight());
  parked=&w;after_part=grant_now;flush_of(f,A);finish(&w,t);}
 assert(held(f,A)==1);flush_of(f,A);assert(held(f,A)==0 && "a lock granted during a close() was never removed");
 /* No answer: close() returns the data result, the table forgets the locks (the server decides for later requests),
  * and the next close() of the owner asks again. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_NET;SETFC(1);
 flush_of(f,A);assert(reply_rc==0 && releases==1 && held(f,A)==1 && efs_client_ino_has_plock(f) && "rows dropped with the release failed");
 assert(setlk(f,B,F_WRLCK,0,0,0)==-EAGAIN);flush_of(f,B);
 flush_of(f,A);assert(held(f,A)==0 && !efs_client_ino_has_plock(f));
 {unsigned n=releases;flush_of(f,A);assert(releases==n);}
 /* K226, second piece: the owner never closes again (exit, kill): the retry worker's visit sends the release again,
  * and says BUSY while it still gets no answer. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_NET;SETFC(2);
 flush_of(f,A);assert(held(f,A)==1);ref_gone=1; /* the process has gone: the mount holds no open row of the file */
 assert(efs_fuse_plock_owed_pass()==EFS_ERR_BUSY && held(f,A)==1 && efs_client_ino_has_plock(f));
 assert(efs_fuse_plock_owed_pass()==EFS_OK && held(f,A)==0 && !efs_client_ino_has_plock(f) && "an owed release was never sent again");
 {unsigned n=releases;assert(efs_fuse_plock_owed_pass()==EFS_OK && releases==n);flush_of(f,A);assert(releases==n);}
 /* A waiter of another owner on this mount is granted when the owed release is answered. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_NET;SETFC(1);flush_of(f,A);
 {struct waiter w={f,B,0,0,-1,0};pthread_t t;assert(!pthread_create(&t,NULL,wait_run,&w));settle();
  assert(!__atomic_load_n(&w.done,__ATOMIC_ACQUIRE));assert(efs_fuse_plock_owed_pass()==EFS_OK);finish(&w,t);}
 flush_of(f,B);
 /* The owner's next request is not held back by the owed release, and the release does not remove it afterwards. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;SETFC(1);flush_of(f,A);assert(held(f,A)==1);
 assert(!setlk(f,A,F_WRLCK,200,50,0) && held(f,A)==2 && "a request waited for the owed release");
 assert(efs_fuse_plock_owed_pass()==EFS_OK && held(f,A)==1 && covered(f,A,200,250) && !covered(f,A,0,100) && "the owed release removed a lock taken after the close");
 flush_of(f,A);assert(held(f,A)==0);
 /* A grant the members applied during the release is held and has a row of a later number: it keeps the mark. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));
 {struct waiter w={f,A,200,50,-1,0};
  pthread_mutex_lock(&srv);gate_on=1;__atomic_store_n(&gate_entered,0,__ATOMIC_RELEASE);pthread_mutex_unlock(&srv);
  late=&w;assert(!pthread_create(&late_t,NULL,late_run,&w));
  for(int i=0;i<500 && !__atomic_load_n(&gate_entered,__ATOMIC_ACQUIRE);i++)settle();
  assert(__atomic_load_n(&gate_entered,__ATOMIC_ACQUIRE));
  after_release=open_gate_and_join;flush_of(f,A);
  assert(w.rc==0 && held(f,A)==1 && efs_client_ino_has_plock(f) && "a grant applied during the release lost its mark");}
 flush_of(f,A);assert(held(f,A)==0 && "a lock granted during a close() was never removed (race)");
 /* More held ranges than the release can name one by one (a thread of the owner waits): the one left over stays
  * owed, and the owed release removes it once the wait is over. */
 reset();for(int i=0;i<EFS_LOCK_CAP+1;i++)assert(!setlk(f,A,F_WRLCK,i*10,5,0));foreign(f,1000,1100);
 {struct waiter w={f,A,1000,100,-1,0};pthread_t t;assert(!pthread_create(&t,NULL,wait_run,&w));
  for(int i=0;i<500 && !in_flight();i++){settle();}assert(in_flight());
  flush_of(f,A);assert(held(f,A)>=1 && efs_client_ino_has_plock(f) && "ranges past the array were forgotten");
  foreign_end();finish(&w,t);}
 assert(efs_fuse_plock_owed_pass()==EFS_OK);flush_of(f,A);assert(held(f,A)==0);

 /* A failed call changes nothing: the member granted a request, and a row of another owner that is not yet dropped (its
  * unlock was applied, this mount has not noted it) does not undo the grant, which would free A's older bytes. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));before_grant=stale_row;
 assert(setlk(f,A,F_WRLCK,10,10,0)==0 && covered(f,A,0,100) && "the older lock lost bytes to a rollback");
 remove_stale_row();flush_of(f,A);assert(held(f,A)==0);
 /* A failed F_UNLCK leaves the mount's rows: close() names them. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;SETFC(1);assert(setlk(f,A,F_UNLCK,10,10,0)==-EIO);
 assert(efs_client_ino_has_plock(f) && setlk(f,B,F_WRLCK,0,5,0)==-EAGAIN);
 flush_of(f,A);assert(held(f,A)==0 && !efs_client_ino_has_plock(f));
 /* The release carries a deadline of its own and gives the caller's back. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));flush_of(f,A);
 assert(deadline_seen==stats_now_ms()+EFS_IO_TIMEOUT_MS && efs_client_rpc_deadline_ms()==0);
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));efs_client_rpc_set_deadline_ms(stats_now_ms()+5);flush_of(f,A);
 assert(deadline_seen==stats_now_ms()+5);efs_client_rpc_set_deadline_ms(0);
 /* A full identity window refuses (BUSY): asked again until admitted, and not for ever. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_BUSY;SETFC(3);
 flush_of(f,A);assert(held(f,A)==0 && releases==4 && waits==3);
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_BUSY;SETFC(1000000);
 flush_of(f,A);assert(held(f,A)==1 && reply_rc==0 && waits>=30 && waits<=31);SETFC(0);
 flush_of(f,A);assert(held(f,A)==0);
 /* Threads of different owners locking and closing at once (ThreadSanitizer's case). */
 reset();
 {struct waiter w[4];pthread_t t[4];
  assert(!setlk(f,C,F_WRLCK,0,0,0));
  for(int i=0;i<4;i++){w[i]=(struct waiter){f+10+i,A+i,0,0,-1,0};assert(!pthread_create(&t[i],NULL,wait_run,&w[i]));}
  for(int i=0;i<200;i++){assert(!setlk(f,C,F_WRLCK,0,0,0));flush_of(f,C);}
  for(int i=0;i<4;i++){finish(&w[i],t[i]);flush_of(f+10+i,A+i);assert(held(f+10+i,A+i)==0);}}
 /* The worker's copy of an owed release (taken before the owner's next request) is sent after that request
  * was granted: the member keeps the later lock, whatever the order the two reach it in. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;SETFC(1);flush_of(f,A);assert(held(f,A)==1);
 {struct efs_plock_owed copy=*g_plock_owed;
  assert(!setlk(f,A,F_WRLCK,200,50,0) && held(f,A)==2);
  (void)plock_owed_try(&copy);
  assert(!g_plock_owed && held(f,A)==1 && covered(f,A,200,250) && !covered(f,A,0,100) && "a stale copy of an owed release removed a later lock");}
 flush_of(f,A);assert(held(f,A)==0);
 /* A close() replaced the owed numbers while the worker's older copy was answered: the entry stays for the newer one. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;SETFC(2);flush_of(f,A);
 {struct efs_plock_owed copy=*g_plock_owed;flush_of(f,A);assert(g_plock_owed && g_plock_owed->order.seq>copy.order.seq);
  SETFC(0);assert(plock_owed_try(&copy)==EFS_OK);
  assert(g_plock_owed && g_plock_owed->order.seq>copy.order.seq && "an answered older copy removed the newer owed release");}
 assert(efs_fuse_plock_owed_pass()==EFS_OK && held(f,A)==0);
 /* An F_SETLKW of the owner that was already waiting at the member when the close() failed is not a held lock: its
  * grant, after the close, survives the owed release that is sent again. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));foreign(f,500,600);
 {struct waiter w={f,A,500,100,-1,0};pthread_t t;assert(!pthread_create(&t,NULL,wait_run,&w));
  for(int i=0;i<500 && !in_flight();i++){settle();}assert(in_flight());
  fail_rc=EFS_ERR_NET;SETFC(1);flush_of(f,A);
  assert(held(f,A)==1 && g_plock_owed && g_plock_owed->order.nexc==1 && "the owed release does not name the waiting request");
  foreign_end();finish(&w,t);assert(held(f,A)==2);
  assert(efs_fuse_plock_owed_pass()==EFS_OK);
  assert(held(f,A)==1 && covered(f,A,500,600) && !covered(f,A,0,100) && "the owed release removed a lock granted after the close");}
 flush_of(f,A);assert(held(f,A)==0);
 /* B2: a fenced session's release is done: the members dropped its records at the fence. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_FENCED;SETFC(1000000);flush_of(f,A);
 assert(!g_plock_nowed && !efs_client_ino_has_plock(f) && "a release answered FENCED stayed owed");SETFC(0);
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;SETFC(1);flush_of(f,A);fail_rc=EFS_ERR_FENCED;SETFC(1000000);
 assert(efs_fuse_plock_owed_pass()==EFS_OK && !g_plock_nowed && "an owed release answered FENCED was sent again");SETFC(0);
 /* No cap: 300 owed releases (the old list held 256), all sent again; and no memory to owe one is EIO at close(). */
 reset();for(int i=0;i<300;i++)assert(!setlk(f+1000+i,A,F_WRLCK,0,10,0));
 fail_rc=EFS_ERR_NET;SETFC(1000000);for(int i=0;i<300;i++)flush_of(f+1000+i,A);
 assert(g_plock_nowed==300 && "an owed release was dropped for want of room");
 SETFC(0);{unsigned passes=0;while(efs_fuse_plock_owed_pass()!=EFS_OK)assert(++passes<100);assert(passes>=18);}
 for(int i=0;i<300;i++)assert(held(f+1000+i,A)==0);
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_NET;SETFC(1);__atomic_store_n(&calloc_fail,1,__ATOMIC_RELEASE);
 flush_of(f,A);assert(reply_rc==EIO && g_plock_nowed==0 && "a release that could not be owed was not reported");
 SETFC(0);flush_of(f,A);assert(held(f,A)==0 && reply_rc==0);
 /* Oldest first, and one that is not answered goes behind the others: 40 owed, 16 tried per pass, all tried in 3. */
 reset();for(int i=0;i<40;i++)assert(!setlk(f+2000+i,A,F_WRLCK,0,10,0));
 fail_rc=EFS_ERR_NET;SETFC(1000000);for(int i=0;i<40;i++)flush_of(f+2000+i,A);
 nsent=0;for(int pass=0;pass<3;pass++)assert(efs_fuse_plock_owed_pass()==EFS_ERR_BUSY);
 {int seen[40]={0};for(unsigned k=0;k<nsent;k++)seen[sent[k]-(f+2000)]++;
  assert(nsent<=48);for(int i=0;i<40;i++)assert(seen[i]>=1 && "an owed release never got a turn");}
 SETFC(0);
 while(efs_fuse_plock_owed_pass()!=EFS_OK){}
 /* K235: an open file description lock has an owner of its own (the description's), not the closing process's: FLUSH
  * never finds it; the RELEASE of the description does, once, and only for the description. */
 reset();
 {enum{D1=7001,D2=7002};
  assert(!setlk_d(f,900,D1,F_WRLCK,0,100,0) && !setlk_d(f,901,D2,F_WRLCK,200,100,0));
  flush_of(f,5);
  assert(held(f,900)==1 && held(f,901)==1 && "FLUSH of the closing process released an open file description lock");
  release_of(f,D1);
  assert(held(f,900)==0 && held(f,901)==1 && "the RELEASE of a description did not release its lock, or released another's");
  release_of(f,D1);assert(held(f,901)==1);
  release_of(f,D2);assert(held(f,901)==0);}
 /* A classic lock the process took through another description after its FLUSH is not taken by the earlier one's RELEASE. */
 reset();
 {assert(!setlk_d(f,5,7003,F_WRLCK,0,100,0));flush_of(f,5);assert(held(f,5)==0);
  assert(!setlk_d(f,5,7004,F_WRLCK,300,10,0));release_of(f,7003);
  assert(held(f,5)==1 && "the RELEASE of an old description removed a later lock of the process");release_of(f,7004);}
 /* K235 review B3/F1: the kernel may give a reopened file the lock owner of the description it closed. The RELEASE of the
  * old description takes its numbers and its release order in one section: a request through the new description is
  * numbered after it and is not removed. When the new request came first the mark names the new description, the old
  * RELEASE finds nothing, and the old bytes stay until the new description is closed (held longer, never lost). */
 reset();
 {assert(!setlk_d(f,6,7003,F_WRLCK,0,100,0));release_of(f,7003);assert(held(f,6)==0);
  assert(!setlk_d(f,6,7004,F_WRLCK,200,100,0));assert(held(f,6)==1 && "a request after the RELEASE of the old description was removed");
  release_of(f,7004);assert(held(f,6)==0);
  assert(!setlk_d(f,6,7005,F_WRLCK,0,100,0));assert(!setlk_d(f,6,7006,F_WRLCK,200,100,0));
  release_of(f,7005);assert(held(f,6)==2 && "the old RELEASE took a mark the new description now names");
  release_of(f,7006);assert(held(f,6)==0);}
 /* Nothing owed: the worker sends nothing. */
 {unsigned n=releases;assert(efs_fuse_plock_owed_pass()==EFS_OK && releases==n);}
 puts("K226 record locks at close: PASS");
 return 0;
}
'''


def run(plock, ll, d, quiet=False):
    src = d / 'k226.c'
    src.write_text(HEAD + plock + ll + CASES)
    exe = d / 'k226'
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=c11', '-D_GNU_SOURCE', '-D_DEFAULT_SOURCE', '-Wall', '-Wextra',
          '-Werror', '-Wno-unused-function', '-pthread', '-I' + str(root / 'include')] + \
        shlex.split(os.environ.get('EFS_TEST_CFLAGS', '')) + cflags()
    r = subprocess.run(cc + [str(src), '-o', str(exe)], capture_output=True, text=True, timeout=timeout(60))
    if r.returncode:
        return 'build', r.stderr
    try:
        r = subprocess.run(wrap() + [str(exe)], capture_output=True, text=True, timeout=timeout(20))
    except subprocess.TimeoutExpired:
        return 'run', 'no end in time'
    if not quiet:
        print(r.stdout, end='')
    return ('ok' if r.returncode == 0 else 'run'), r.stdout + r.stderr


FLUSH_CALL = ('    int lock_rc = efs_fuse_plock_flush(ino, fi); /* K226: after the data, whatever its result */\n'
                  '    if (!rc)\n        rc = lock_rc;\n')
UN = '    const uint32_t op = EFS_FLOCK_UN | EFS_FLOCK_FCNTL;\n'
# name -> (file: 0 plock_init.c, 1 ll_run.c; old text; new text)
MUTANTS = {
    'no release at FLUSH': (1, FLUSH_CALL, ''),
    'release before the data flush': (1, '    rc = efs_fuse_flush_ino(ino, fi);\n' + FLUSH_CALL,
                                      '    int lock_rc = efs_fuse_plock_flush(ino, fi);\n    rc = efs_fuse_flush_ino(ino, fi);\n'
                                      '    if (!rc)\n        rc = lock_rc;\n'),
    'release for every owner': (0, '    struct plock_flush f;\n    return plock_flush_prepare(inum, owner, 0, &f) ? plock_flush_send(inum, &f) : 0;',
                                   '    struct plock_flush f = {.owner = owner, .rpc_owner = g_client.flock_token ^ (owner ? owner : 1ull)};\n'
                                   '    (void)plock_flush_prepare(inum, owner, 0, &f);\n    return plock_flush_send(inum, &f);'),
    'flock domain': (0, UN, '    const uint32_t op = EFS_FLOCK_UN;\n'),
    'RELEASE of a description releases nothing': (0, 'if (m->ino == inum && m->desc == desc)', 'if (0)'),
    'RELEASE takes every mark of the file': (0, 'if (m->ino == inum && m->desc == desc)', 'if (m->ino == inum)'),
    'wrong owner': (0, 'rc = plock_call(owed, inum, op, rpc_owner, 0, ~(uint64_t)0, ord);',
                    'rc = plock_call(owed, inum, op, owner, 0, ~(uint64_t)0, ord);'),
    'BUSY not asked again': (0, '        if (rc != EFS_ERR_BUSY)\n            break;\n', '        break;\n'),
    'ranges past the array forgotten': (0, '        rc = more ? EFS_ERR_BUSY : EFS_OK;\n', '        rc = more ? EFS_OK : EFS_OK;\n'),
    'owed release asks the open row': (0, '    return owed ? efs_client_rpc_flock_ordered(', '    return owed && 0 ? efs_client_rpc_flock_ordered('),
    'a waiting thread waited out': (0, '        *parts = plock_owner_asking(inum, owner);\n', ''),
    'no release beside a waiting thread': (0, '    if (*parts) {\n', '    if (0) {\n'),
    'rows kept': (0, '    int left = plock_rows_drop_upto(inum, owner, snap);\n', '    int left = 0;\n    (void)snap;\n'),
    'rows of a later grant dropped': (0, '            if (p->seq <= seq) {\n', '            if (p->seq <= seq || 1) {\n'),
    'no wake-up': (0, '    pthread_cond_broadcast(&g_plock_cv);\n}\n\n/* The release was not answered',
                   '}\n\n/* The release was not answered'),
    'rows dropped when the release failed': (0, '    if (rc == EFS_OK)\n        plock_released(inum, f->owner, f->asked, f->snap, f->ord.seq);\n'
                                               '    else\n        owed = plock_owe(inum, f->owner, f->rpc_owner, f->asked, f->snap, &f->ord);\n',
                                               '    plock_released(inum, f->owner, f->asked, f->snap, f->ord.seq);\n'),
    'failed release not owed': (0, '    else\n        owed = plock_owe(inum, f->owner, f->rpc_owner, f->asked, f->snap, &f->ord);\n', '    else\n        owed = 0;\n'),
    'mark dropped beside a later grant': (0, '    if (!left)\n', '    if (left >= 0)\n'),
    'mark never dropped': (0, '        plock_mark_drop(inum, owner, asked);\n    struct efs_plock_owed',
                           '        (void)asked;\n    struct efs_plock_owed'),
    'release names no order': (0, '    o->seq = ++g_plock_ord;\n', '    o->seq = (++g_plock_ord, 0);\n'),
    'waiting requests not named': (0, '            o->exc[o->nexc++] = w->ord;', '            (void)w;'),
    'unsent request not rotated': (0, '        if (*pp && (*pp)->next) {', '        if (0 && *pp && (*pp)->next) {'),
    'owed list capped': (0, '        if (!(e = calloc(1, sizeof(*e))))\n            return 0;',
                         '        if (g_plock_nowed >= 256 || !(e = calloc(1, sizeof(*e))))\n            return 0;'),
    'close() does not report a release it could not owe': (0, '    return rc == EFS_OK || owed ? 0 : -EIO;', '    return 0;'),
    'answered older copy removes the newer entry': (0, '    if (*pp && (*pp)->order.seq <= ord) {', '    if (*pp && ord + 1) {'),
    'partial F_UNLCK drops the mark': (0, 'if (rc == EFS_OK && !rs && re == ~(uint64_t)0)', 'if (rc == EFS_OK)'),
    'failed F_UNLCK drops the mark': (0, 'if (rc == EFS_OK && !rs && re == ~(uint64_t)0)',
                                      'if (!rs && re == ~(uint64_t)0)'),
    'FENCED is not a release done': (0, 'rc == EFS_ERR_NOT_FOUND || rc == EFS_ERR_FENCED;', 'rc == EFS_ERR_NOT_FOUND;'),
    'request never counted done': (0, '    m->busy--; /* a busy mark is never freed */\n', ''),
    'no deadline': (0, '    efs_client_rpc_set_deadline_ms(deadline);\n', ''),
    'deadline kept': (0, '    efs_client_rpc_set_deadline_ms(previous);\n', ''),
    'caller deadline extended': (0, '    if (previous && previous < deadline)\n        deadline = previous;\n', ''),
}


def main():
    plock, ll = sources()
    with tempfile.TemporaryDirectory(prefix='efs-k226-', dir=os.environ.get('TMPDIR')) as d:
        if sys.argv[1:] != ['--mutants']:
            got, text = run(plock, ll, Path(d))
            assert got == 'ok', f'{got}:\n{text[-3000:]}'
            return
        lived = []
        for name, (which, old, new) in MUTANTS.items():
            src = [plock, ll]
            assert src[which].count(old) == 1, f'{name}: the text to change is there {src[which].count(old)} times'
            src[which] = src[which].replace(old, new)
            got, text = run(*src, Path(d), quiet=True)
            assert got != 'build', f'{name}: does not compile\n{text[-2000:]}'
            print(f'{name}: {"killed" if got == "run" else "LIVED"}', flush=True)
            lived += [name] if got == 'ok' else []
        assert not lived, f'mutants that lived: {lived}'
        print(f'K226 mutants: {len(MUTANTS)} of {len(MUTANTS)} killed')


if __name__ == '__main__':
    main()
