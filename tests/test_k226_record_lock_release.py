#!/usr/bin/env python3
"""K226: close() removes the process's fcntl() record locks on the file (POSIX, fcntl(2) "Advisory record locking").

The product text of src/client/efs_fuse/plock_init.c (the lock table, F_SETLK/F_SETLKW and the release at FLUSH) and
of ll_flush_run (ll_run.c) is compiled against a model of the server's records: a grant replaces the owner's
overlapping records, a release removes the owner's record of that exact range or, for the whole file, all of them
(src/meta/lock.c), and a release is answered BUSY while a blocking request of the same owner and an overlapping range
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
static __thread fuse_req_t t_req;
struct efs_open_intr {pthread_mutex_t mu;};
static void efs_open_intr_init(struct efs_open_intr*in){pthread_mutex_init(&in->mu,NULL);}
static void efs_open_intr_set(struct efs_open_intr*in){(void)in;}
static void efs_open_intr_fire(struct efs_open_intr*in){(void)in;}
static int efs_open_intr_fired(struct efs_open_intr*in){(void)in;return 0;}
static void fuse_req_interrupt_func(fuse_req_t r,void(*f)(fuse_req_t,void*),void*d){(void)r;(void)f;(void)d;}
static struct {unsigned export_id;uint64_t flock_token;} g_client={1,1234};
static efs_ino_t efs_file_ino(const struct fuse_file_info*f,efs_ino_t fallback){return f?f->fh:fallback;}
static uint64_t append_end_offset(efs_ino_t i){(void)i;return 0;}
static int efs_rc_to_errno(int rc){return rc==EFS_OK?0:rc==EFS_ERR_AGAIN?-EAGAIN:rc==EFS_ERR_NOLCK?-ENOLCK:-EIO;}

/* The model of the server and of open.c's barrier. */
#define NREC 64
struct rec_s {efs_ino_t ino;uint64_t owner,start,end;int ex,used;};
static struct rec_s rec[NREC];
static struct {efs_ino_t ino;uint64_t owner,start,end;int used;} flight[NREC];
static pthread_mutex_t srv=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t srv_cv=PTHREAD_COND_INITIALIZER;
static unsigned releases,whole_releases,grants;
static int fail_rc,fail_count;           /* the next releases answer this, and remove nothing */
static uint64_t last_owner,last_start,last_end;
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
static void cut(efs_ino_t ino,uint64_t owner,uint64_t start,uint64_t end){
 for(int i=0;i<NREC;i++)if(rec[i].used && rec[i].ino==ino && rec[i].owner==owner && overlap(start,end,rec[i].start,rec[i].end)){
  uint64_t rs=rec[i].start,re=rec[i].end;int ex=rec[i].ex;rec[i].used=0;
  for(int part=0;part<2;part++){
   uint64_t ps=part?end:rs,pe=part?re:start;if(part?end>=re:rs>=start)continue;
   for(int j=0;j<NREC;j++)if(!rec[j].used){rec[j]=(struct rec_s){.used=1,.ino=ino,.owner=owner,.start=ps,.end=pe,.ex=ex};break;}}}}
/* The bytes [s,e) are all covered by the owner's records. */
static int covered(efs_ino_t ino,uint64_t owner,uint64_t s,uint64_t e){
 pthread_mutex_lock(&srv);int ok=1;
 for(uint64_t b=s;b<e && ok;b++){int in=0;
  for(int i=0;i<NREC;i++)in|=rec[i].used && rec[i].ino==ino && rec[i].owner==(g_client.flock_token^owner) && rec[i].start<=b && b<rec[i].end;
  ok=in;}
 pthread_mutex_unlock(&srv);return ok;}
static void (*before_grant)(void);       /* runs once, before the next grant is applied (outside the lock) */
static int srv_call(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner,uint64_t start,uint64_t end,
                    struct efs_msg_inode_reply *out)
{
 (void)out;assert(ex==1 && (op&EFS_FLOCK_FCNTL)); /* K226 sends nothing in the flock() domain */
 if(!start && !end)end=UINT64_MAX;
 pthread_mutex_lock(&srv);
 if(op&EFS_FLOCK_UN) {
  releases++;whole_releases+=!start && end==UINT64_MAX;last_owner=owner;last_start=start;last_end=end;deadline_seen=deadline;
  for(int i=0;i<NREC;i++)if(flight[i].used && flight[i].ino==ino && flight[i].owner==owner &&
     overlap(start,end,flight[i].start,flight[i].end)){pthread_mutex_unlock(&srv);return EFS_ERR_BUSY;}
  if(fail_count){fail_count--;int rc=fail_rc;pthread_mutex_unlock(&srv);return rc;}
  cut(ino,owner,start,end);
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
 cut(ino,owner,start,end);
 for(int i=0;;i++){assert(i<NREC);if(!rec[i].used){rec[i].used=1;rec[i].ino=ino;rec[i].owner=owner;rec[i].start=start;
   rec[i].end=end;rec[i].ex=ex_lock;break;}}
 if(slot>=0)flight[slot].used=0;
 grants++;pthread_mutex_unlock(&srv);return EFS_OK;
}
static int ref_gone;                    /* the mount no longer holds the file open: efs_open_lock_call refuses (STALE) */
static int efs_client_rpc_flock_range(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner,uint64_t s,uint64_t e,
                                      struct efs_msg_inode_reply *out){return srv_call(ex,ino,op,owner,s,e,out);}
static int efs_open_lock_call(efs_export_id_t ex,efs_ino_t ino,uint32_t op,uint64_t owner,uint64_t start,uint64_t end,
                              struct efs_msg_inode_reply *out)
{
 if(ref_gone)return EFS_ERR_STALE;
 return srv_call(ex,ino,op,owner,start,end,out);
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
static __thread fuse_req_t t_req;
static int data_rc,flushed,replied,reply_rc;
static unsigned releases_at_flush,releases_at_reply;
static void lookup_memo_mutation_begin(void){}
static void lookup_memo_mutation_end(void){}
static int efs_fuse_flush_ino(fuse_ino_t i,struct fuse_file_info*f){(void)i;(void)f;flushed++;releases_at_flush=releases;return data_rc;}
static void fuse_reply_err(fuse_req_t r,int e){(void)r;__atomic_add_fetch(&replied,1,__ATOMIC_RELAXED);reply_rc=e;releases_at_reply=releases;}
void efs_fuse_plock_flush(fuse_ino_t ino,struct fuse_file_info*fi); /* absent in the unfixed tree: never called there */
'''

CASES = r'''
#define A 7001u
#define B 7002u
#define C 7003u
static int setlk(efs_ino_t ino,uint64_t owner,int type,off_t start,off_t len,int sleep){
 struct fuse_file_info f={.fh=ino,.lock_owner=owner};
 struct flock l={.l_type=type,.l_whence=SEEK_SET,.l_start=start,.l_len=len};
 return efs_fuse_setlk_ino(ino,&f,&l,sleep);}
static void flush_of(efs_ino_t ino,uint64_t owner){struct fuse_file_info f={.fh=ino,.lock_owner=owner};
 ll_flush_run(NULL,ino,&f);}
static void foreign(efs_ino_t ino,uint64_t s,uint64_t e){pthread_mutex_lock(&srv);assert(!rec[NREC-1].used);
 rec[NREC-1].used=1;rec[NREC-1].ino=ino;rec[NREC-1].owner=999999;rec[NREC-1].start=s;rec[NREC-1].end=e;rec[NREC-1].ex=1;
 pthread_mutex_unlock(&srv);}
static void foreign_end(void){pthread_mutex_lock(&srv);rec[NREC-1].used=0;pthread_cond_broadcast(&srv_cv);pthread_mutex_unlock(&srv);}
static int in_flight(void){int n=0;pthread_mutex_lock(&srv);for(int i=0;i<NREC;i++)n+=flight[i].used;pthread_mutex_unlock(&srv);return n;}
static void reset(void){memset(rec,0,sizeof(rec));releases=whole_releases=waits=0;fail_count=0;data_rc=0;ref_gone=0;}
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
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;fail_count=1;assert(setlk(f,A,F_UNLCK,0,0,0)==-EIO);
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
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_NET;fail_count=1;
 flush_of(f,A);assert(reply_rc==0 && releases==1 && held(f,A)==1 && efs_client_ino_has_plock(f) && "rows dropped with the release failed");
 assert(setlk(f,B,F_WRLCK,0,0,0)==-EAGAIN);flush_of(f,B);
 flush_of(f,A);assert(held(f,A)==0 && !efs_client_ino_has_plock(f));
 {unsigned n=releases;flush_of(f,A);assert(releases==n);}
 /* K226, second piece: the owner never closes again (exit, kill): the retry worker's visit sends the release again,
  * and says BUSY while it still gets no answer. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_NET;fail_count=2;
 flush_of(f,A);assert(held(f,A)==1);ref_gone=1; /* the process has gone: the mount holds no open row of the file */
 assert(efs_fuse_plock_owed_pass()==EFS_ERR_BUSY && held(f,A)==1 && efs_client_ino_has_plock(f));
 assert(efs_fuse_plock_owed_pass()==EFS_OK && held(f,A)==0 && !efs_client_ino_has_plock(f) && "an owed release was never sent again");
 {unsigned n=releases;assert(efs_fuse_plock_owed_pass()==EFS_OK && releases==n);flush_of(f,A);assert(releases==n);}
 /* A waiter of another owner on this mount is granted when the owed release is answered. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_NET;fail_count=1;flush_of(f,A);
 {struct waiter w={f,B,0,0,-1,0};pthread_t t;assert(!pthread_create(&t,NULL,wait_run,&w));settle();
  assert(!__atomic_load_n(&w.done,__ATOMIC_ACQUIRE));assert(efs_fuse_plock_owed_pass()==EFS_OK);finish(&w,t);}
 flush_of(f,B);
 /* The owner's next request waits for the owed release: it is not removed by it afterwards. */
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;fail_count=2;flush_of(f,A);assert(held(f,A)==1);
 assert(setlk(f,A,F_WRLCK,200,50,0)==-EAGAIN && held(f,A)==1);
 assert(!setlk(f,A,F_WRLCK,200,50,0) && held(f,A)==1);
 assert(efs_fuse_plock_owed_pass()==EFS_OK && held(f,A)==1 && "the owed release removed a lock taken after the close");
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
 reset();assert(!setlk(f,A,F_WRLCK,0,100,0));fail_rc=EFS_ERR_NET;fail_count=1;assert(setlk(f,A,F_UNLCK,10,10,0)==-EIO);
 assert(efs_client_ino_has_plock(f) && setlk(f,B,F_WRLCK,0,5,0)==-EAGAIN);
 flush_of(f,A);assert(held(f,A)==0 && !efs_client_ino_has_plock(f));
 /* The release carries a deadline of its own and gives the caller's back. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));flush_of(f,A);
 assert(deadline_seen==stats_now_ms()+EFS_IO_TIMEOUT_MS && efs_client_rpc_deadline_ms()==0);
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));efs_client_rpc_set_deadline_ms(stats_now_ms()+5);flush_of(f,A);
 assert(deadline_seen==stats_now_ms()+5);efs_client_rpc_set_deadline_ms(0);
 /* A full identity window refuses (BUSY): asked again until admitted, and not for ever. */
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_BUSY;fail_count=3;
 flush_of(f,A);assert(held(f,A)==0 && releases==4 && waits==3);
 reset();assert(!setlk(f,A,F_WRLCK,0,0,0));fail_rc=EFS_ERR_BUSY;fail_count=1000000;
 flush_of(f,A);assert(held(f,A)==1 && reply_rc==0 && waits>=30 && waits<=31);fail_count=0;
 flush_of(f,A);assert(held(f,A)==0);
 /* Threads of different owners locking and closing at once (ThreadSanitizer's case). */
 reset();
 {struct waiter w[4];pthread_t t[4];
  assert(!setlk(f,C,F_WRLCK,0,0,0));
  for(int i=0;i<4;i++){w[i]=(struct waiter){f+10+i,A+i,0,0,-1,0};assert(!pthread_create(&t[i],NULL,wait_run,&w[i]));}
  for(int i=0;i<200;i++){assert(!setlk(f,C,F_WRLCK,0,0,0));flush_of(f,C);}
  for(int i=0;i<4;i++){finish(&w[i],t[i]);flush_of(f+10+i,A+i);assert(held(f+10+i,A+i)==0);}}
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


FLUSH_CALL = '    efs_fuse_plock_flush(ino, fi); /* K226: after the data, whatever its result */\n'
UN = '    const uint32_t op = EFS_FLOCK_UN | EFS_FLOCK_FCNTL;\n'
# name -> (file: 0 plock_init.c, 1 ll_run.c; old text; new text)
MUTANTS = {
    'no release at FLUSH': (1, FLUSH_CALL, ''),
    'release before the data flush': (1, '    rc = efs_fuse_flush_ino(ino, fi);\n' + FLUSH_CALL,
                                      FLUSH_CALL + '    rc = efs_fuse_flush_ino(ino, fi);\n'),
    'release for every owner': (0, '    if (!m) {\n        pthread_mutex_unlock(&g_plock_mu);\n        return;\n    }\n'
                                   '    asked = m->asked;', '    asked = m ? m->asked : 0;'),
    'flock domain': (0, UN, '    const uint32_t op = EFS_FLOCK_UN;\n'),
    'wrong owner': (0, 'rc = plock_call(owed, inum, op, rpc_owner, 0, ~(uint64_t)0);',
                    'rc = plock_call(owed, inum, op, owner, 0, ~(uint64_t)0);'),
    'BUSY not asked again': (0, '        if (rc != EFS_ERR_BUSY)\n            break;\n', '        break;\n'),
    'ranges past the array forgotten': (0, '        rc = more ? EFS_ERR_BUSY : EFS_OK;\n', '        rc = more ? EFS_OK : EFS_OK;\n'),
    'owed release asks the open row': (0, '    return owed ? efs_client_rpc_flock_range(', '    return owed && 0 ? efs_client_rpc_flock_range('),
    'a waiting thread waited out': (0, '        *parts = plock_owner_asking(inum, owner);\n', ''),
    'no release beside a waiting thread': (0, '    if (*parts) {\n', '    if (0) {\n'),
    'rows kept': (0, '    int left = plock_rows_drop_upto(inum, owner, snap);\n', '    int left = 0;\n    (void)snap;\n'),
    'rows of a later grant dropped': (0, '            if (p->seq <= seq) {\n', '            if (p->seq <= seq || 1) {\n'),
    'no wake-up': (0, '    pthread_cond_broadcast(&g_plock_cv);\n}\n\n/* The release was not answered',
                   '}\n\n/* The release was not answered'),
    'rows dropped when the release failed': (0, '    if (rc == EFS_OK)\n        plock_released(inum, owner, asked, snap);\n'
                                               '    else\n        owed = plock_owe(inum, owner, rpc_owner, asked, snap);\n',
                                               '    plock_released(inum, owner, asked, snap);\n'),
    'failed release not owed': (0, '    else\n        owed = plock_owe(inum, owner, rpc_owner, asked, snap);\n', '    else\n        owed = 0;\n'),
    'mark dropped beside a later grant': (0, '    if (!left)\n', '    if (left >= 0)\n'),
    'mark never dropped': (0, '        plock_mark_drop(inum, owner, asked);\n    struct efs_plock_owed',
                           '        (void)asked;\n    struct efs_plock_owed'),
    'owed release not awaited by the next request': (0, '    if (plock_owed_settle(inum, owner) != EFS_OK)\n        return -EAGAIN;',
                                                     '    (void)plock_owed_settle(inum, owner);\n    if (0)\n        return -EAGAIN;'),
    'partial F_UNLCK drops the mark': (0, 'if (rc == EFS_OK && !rs && re == ~(uint64_t)0)', 'if (rc == EFS_OK)'),
    'failed F_UNLCK drops the mark': (0, 'if (rc == EFS_OK && !rs && re == ~(uint64_t)0)',
                                      'if (!rs && re == ~(uint64_t)0)'),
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
