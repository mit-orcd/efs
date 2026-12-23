#!/usr/bin/env python3
"""K106 (a): a request waiting for its reply from a halted member is cut, one from a slow live member is not.

Production efs_client_conn_await_reply / node_exchange / release / slot lookup from src/client/node_cache.c and the
request gating from src/client/inode_rpc.c. A waiter that has heard nothing for EFS_NODE_PROBE_MS runs one real
exchange (one waiter per node at a time); silence for the whole bound marks the member down and shuts down the
conns of every waiter whose reply is not already readable, so their receive fails and the callers' retry runs; an
answered exchange leaves the wait alone. The stub declaration blocks on a semaphore the test releases, so no sleep
and no polling: a missed cut hangs the waiter and the alarm fails the test. EFS_NODE_PROBE_MS is scaled to 40 ms
and EFS_IO_TIMEOUT_MS to 300 ms.
Usage: test_node_waiter_cut.py halted|slow|two|noreply|deadline|race|gating|ticket_halted|ticket_slow|ticket_src|drop_one|dial_marks|dial_all_threads|dial_refused|dial_late|dial_deadline|dial_cut|dial_marked|dial_first|dial_answered|dial_answered_silent|dial_cuts_waits|dial_closed|dial_closed_wait|dial_closed_helper_held|dial_closed_says|dial_closed_once|dial_closed_two|dial_closed_ends|full_flush|dial_kept|dial_only|dial_back|dial_view|answers_dial|answers_exchange|answers_probe|rdma (one scenario each):
 halted   the peer sends nothing, its declaration is never answered: the waiter's conn is cut (a transport error);
 slow     the declaration is answered, the original reply comes later: not cut, completes, no node-waiter-cut line;
 two      two waiters on one node: one exchange runs, both get the verdict;
 noreply  every declaration is answered, the reply never comes, no operation deadline: the wait ends at the conn's
          recv bound and the conn is shut down so the receive fails at once;
 deadline a real operation deadline 20 s away and a halted member: the wait ends at the exchange verdict;
 race     two waiters, the exchange runs, one reply is readable before the cut: that waiter is not shut down and
          keeps its pool slot; the other is cut and its conn does not return to the pool;
 gating   which request types reach the hook: reads, the four directory mutations with an op-id, SETATTR with its op-id
          and a mask the host executes (truncate, chmod/chown, utimens), an APPEND with its ack suffix, CREATE_RETAINED
          probe=0, XATTR set/remove, HOLD and nonblocking FLOCK with their full op-id suffix (K114 receipts); a WAIT or
          retained FLOCK, a blocking FLOCK, any of these without its suffix and a REPORT without a publication id are never cut;
 ticket_halted  the PUT ticket exchange (rpc_mkfs_exchange, inode_rpc.c) against a halted leader: the wait
          ends at the exchange verdict with a transport error, so the caller's re-pick of another voter runs (K106, batch R);
 ticket_slow    the same exchange against a slow live member: the declaration is answered, the wait goes on and the reply is read;
 ticket_src     rpc_put_ticket, session_command_reply and efs_client_rpc_degraded_mark receive only through rpc_mkfs_exchange (source check);
 drop_one       the real efs_client_conn_drop_one destroys only its conn and keeps the member's idle conns; efs_client_conn_drop flushes them (K106);
 dial_marks     the real efs_client_conn_get: one dial whose declaration is silent for the whole bound marks the member
          down at once (mute, streak at the limit, 30 s mark), marks this operation (efs_client_op_silent, thread-local)
          and starts the background probe; a declaration whose reply is already readable at the bound is no silence
          (nothing marked), and a dial that first queued for a pool slot counts one failure without marking (K106);
 dial_all_threads  the down mark of a silent dial is seen by every thread, which then does not dial; the per-operation
          mark stays this thread's;
 dial_refused   a refused connect keeps today's counting: one failure, no mute, no operation mark;
 dial_deadline  a declaration silent only until the CALLER's operation deadline (shorter than the bound) is not a silent full bound: no mark;
 dial_late      a declaration answered inside the bound: a connection, nothing marked (the PUT-side gates are in test_put_retry_budget.py);
 dial_cut       a dial inside its declaration when a waiter's verdict marks the member: the dial's socket is shut down, so it ends at
          the verdict (not at its own bound, which here never ends) and counts as silent for this operation (K106);
 dial_marked    the verdict lands while the dial is still connecting: no declaration is sent, the dial ends as silent;
 dial_first     no waiter, no verdict: the first silent dial that marks the member ends the dials still inside their
          declaration (K106);
 dial_answered  the verdict shuts a dial's socket after the member has answered its declaration: the dial is not silent and
          the same checkout dials once more past the mark, which stands until that redial's declaration is answered; then the
          mark is cleared and the connection is used (K106);
 dial_answered_silent  as dial_answered, but the redial's declaration is not answered: the mark stands unchanged, no other
          checkout is let in while the redial waits, and the dial ends as cut (silent, no connection, no warning) (K106).
 dial_cuts_waits  a silent dial that marks the member also ends the replay-safe waits for its replies, but not one whose
          reply is readable, nor a conn whose owner may not be cut (K106, K148);
 answers_dial   a dial silent while the member's reply on another conn was accepted since the dial began: no mark, no
          count; checkouts then take or queue for the conns held and open none; with none held they dial, and an answered
          dial ends the state; a reply older than the dial does not count, the member is marked (K106, no new connections);
 answers_exchange  the same for a waiter's exchange: no mark and no cut; the next exchange, with no reply since it began, marks;
 answers_probe  in that state a checkout starts the probe: silent changes nothing (it asks nothing of the held conns, and a
          quiet mount would otherwise mark a serving member), answered ends the state. Mutants: scripts/evidence/k106/mutants_hello.py;
 rdma           a conn with an RDMA channel (stub: completion fd, control socket), the same wait (K205). In turn: a reply that lands
          between the arm and the poll ends it at once by the completion fd; a socket shut there ends it by the control socket; with a
          credit repost owed it looks again after efs_rdma_message_poll_ms; a live member's late reply is not cut; a completion wake
          that is no reply does not end the wait, and a halted member is then cut, its conn not pooled again. Mutants:
          scripts/evidence/k205b/mutants.py."""
from pathlib import Path
import os,shlex,subprocess,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent));from sanitize_env import cflags,wrap
from harness_build import build_harness
case=sys.argv[1];assert case in('halted','slow','two','noreply','deadline','race','gating','ticket_halted','ticket_slow','ticket_src','drop_one','dial_marks','dial_all_threads','dial_refused','dial_late','dial_deadline','dial_cut','dial_marked','dial_first','dial_answered','dial_answered_silent','dial_cuts_waits','dial_closed','dial_closed_two','dial_closed_wait','dial_closed_says','dial_closed_once','dial_closed_helper_held','dial_closed_ends','dial_closed_reset','dial_closed_held','dial_closed_dies','dial_closed_silent','full_flush','dial_kept','dial_only','dial_back','dial_view','answers_dial','answers_exchange','answers_probe','rdma'),case
root=Path(__file__).resolve().parents[1];s=(root/'src/client/node_cache.c').read_text();r=(root/'src/client/inode_rpc.c').read_text()
def cut(t,x,y):return t[t.index(x):t.index(y)]
CC=shlex.split(os.environ.get('CC','cc'))
def build(d,code):
 flags=['-std=gnu11', '-include', str(root/'src/client/progress.h'), '-include',
        str(root/'tests/k171_wait_stubs.h'), '-pthread'] + cflags()
 flags+=['-Wall','-Wextra','-Werror','-Wno-unused-function','-I'+str(root/'include'),'-I'+str(root/'src/client')]
 return build_harness(Path(d)/'t.c',code,CC,flags)
if case=='gating':
 code=r'''
#include "client_internal.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
'''+cut(r,'static int rpc_identified(','static const char *rpc_req_ident(')+cut(r,'static int rpc_type_mutates(','static int rpc_send_recv_shard_once(')+r'''
static const uint8_t held[]={EFS_MSG_INODE_SETATTR,EFS_MSG_INODE_APPEND,EFS_MSG_INODE_HOLD,EFS_MSG_REPORT_CHUNKS};
int main(void){
 uint8_t buf[512];memset(buf,0,sizeof buf);
 /* a plain request of every type: only the mutating types are not cut; the four directory ops need their op-id */
 for(int t=0;t<256;t++){
  int mut=0;for(unsigned i=0;i<sizeof held;i++)mut|=t==held[i];
  mut|=t==EFS_MSG_INODE_CREATE||t==EFS_MSG_INODE_UNLINK||t==EFS_MSG_INODE_LINK||t==EFS_MSG_INODE_RENAME_AT||t==EFS_MSG_CREATE_RETAINED||t==EFS_MSG_INODE_FLOCK||t==EFS_MSG_XATTR;
  if(t==EFS_MSG_CREATE_RETAINED||t==EFS_MSG_INODE_FLOCK||t==EFS_MSG_XATTR)continue; /* body decides, below */
  if(rpc_reply_wait_cut((uint8_t)t,buf,16)!=!mut){fprintf(stderr,"type %d cut=%d\n",t,rpc_reply_wait_cut((uint8_t)t,buf,16));return 1;}
 }
 struct{uint8_t t;uint32_t len;}id[]={{EFS_MSG_INODE_CREATE,sizeof(struct efs_msg_inode_create)},{EFS_MSG_INODE_UNLINK,sizeof(struct efs_msg_inode_unlink)},
  {EFS_MSG_INODE_LINK,sizeof(struct efs_msg_inode_link)},{EFS_MSG_INODE_RENAME_AT,sizeof(struct efs_msg_inode_rename_at)}};
 for(unsigned i=0;i<4;i++){
  assert(rpc_reply_wait_cut(id[i].t,buf,id[i].len+EFS_OPID_WIRE_LEN));  /* with its op-id: cut */
  assert(!rpc_reply_wait_cut(id[i].t,buf,id[i].len));                  /* without: waits as before */
 }
 struct efs_msg_inode_flock fl;memset(&fl,0,sizeof fl);
 fl.op=EFS_FLOCK_GETLK;assert(rpc_reply_wait_cut(EFS_MSG_INODE_FLOCK,&fl,sizeof fl));
 fl.op=EFS_FLOCK_SH;assert(!rpc_reply_wait_cut(EFS_MSG_INODE_FLOCK,&fl,sizeof fl));
 {uint8_t fb[sizeof fl+EFS_FLOCK_RANGE_LEN+EFS_FLOCK_ORDER_LEN+EFS_OPID_WIRE_LEN+EFS_FLOCK_WAIT_EXTRA_LEN];memset(fb,0,sizeof fb);
  uint32_t full=sizeof fl+EFS_FLOCK_RANGE_LEN+EFS_FLOCK_ORDER_LEN+EFS_OPID_WIRE_LEN;
  uint32_t ops[]={EFS_FLOCK_EX|EFS_FLOCK_NB,EFS_FLOCK_SH|EFS_FLOCK_NB,EFS_FLOCK_UN,EFS_FLOCK_EX|EFS_FLOCK_NB|EFS_FLOCK_FCNTL,
   EFS_FLOCK_EX,EFS_FLOCK_SH,EFS_FLOCK_EX|EFS_FLOCK_WAIT,EFS_FLOCK_EX|EFS_FLOCK_NB|EFS_FLOCK_WAIT,EFS_FLOCK_EX|EFS_FLOCK_NB|EFS_FLOCK_RETAINED,
   EFS_FLOCK_UN|EFS_FLOCK_RETAINED};
  for(unsigned i=0;i<sizeof ops/sizeof*ops;i++){
   memcpy(fb+offsetof(struct efs_msg_inode_flock,op),&ops[i],4);
   int want=i<4;
   if(rpc_reply_wait_cut(EFS_MSG_INODE_FLOCK,fb,full)!=want){fprintf(stderr,"flock op %x cut=%d\n",ops[i],!want);return 1;}
   assert(!rpc_reply_wait_cut(EFS_MSG_INODE_FLOCK,fb,full-1));   /* no full op-id */
   assert(!rpc_reply_wait_cut(EFS_MSG_INODE_FLOCK,fb,full-EFS_OPID_WIRE_LEN+EFS_SESS_WIRE_LEN)); /* session-only suffix */
   assert(!rpc_reply_wait_cut(EFS_MSG_INODE_FLOCK,fb,full+EFS_FLOCK_WAIT_EXTRA_LEN));
  }}
 struct efs_msg_xattr xa;memset(&xa,0,sizeof xa);
 xa.op=EFS_XATTR_GET;assert(rpc_reply_wait_cut(EFS_MSG_XATTR,&xa,sizeof xa));
 xa.op=EFS_XATTR_SET;assert(!rpc_reply_wait_cut(EFS_MSG_XATTR,&xa,sizeof xa));
 xa.op=EFS_XATTR_REMOVE;assert(!rpc_reply_wait_cut(EFS_MSG_XATTR,&xa,sizeof xa));
 {uint8_t xb[sizeof xa+300];memset(xb,0,sizeof xb);struct efs_msg_xattr *xp=(struct efs_msg_xattr*)xb;xp->nlen=5;xp->vlen=17;
  uint32_t full=sizeof xa+5+17+EFS_OPID_WIRE_LEN;
  uint8_t xops[]={EFS_XATTR_SET,EFS_XATTR_REMOVE,EFS_XATTR_GET,EFS_XATTR_LIST};
  for(unsigned i=0;i<4;i++){xp->op=xops[i];
   if(i<2){assert(rpc_reply_wait_cut(EFS_MSG_XATTR,xb,full));
    assert(!rpc_reply_wait_cut(EFS_MSG_XATTR,xb,full-1));assert(!rpc_reply_wait_cut(EFS_MSG_XATTR,xb,full+1));
    assert(!rpc_reply_wait_cut(EFS_MSG_XATTR,xb,full-EFS_OPID_WIRE_LEN+EFS_SESS_WIRE_LEN));assert(!rpc_reply_wait_cut(EFS_MSG_XATTR,xb,full-EFS_OPID_WIRE_LEN));}
   else assert(rpc_reply_wait_cut(EFS_MSG_XATTR,xb,full)); /* a read */
  }}
 struct efs_msg_create_retained cr;memset(&cr,0,sizeof cr);
 cr.probe=0;assert(rpc_reply_wait_cut(EFS_MSG_CREATE_RETAINED,&cr,sizeof cr));      /* K114: its op-id window */
 cr.probe=1;assert(rpc_reply_wait_cut(EFS_MSG_CREATE_RETAINED,&cr,sizeof cr));
 assert(!rpc_reply_wait_cut(EFS_MSG_CREATE_RETAINED,&cr,sizeof cr-1));
 /* SETATTR: every mask the host executes (truncate, chmod/chown, utimens) carrying its op-id; mixed or unknown masks are INVAL there */
 struct efs_msg_inode_setattr sa;memset(&sa,0,sizeof sa);uint8_t sb[sizeof sa+EFS_OPID_WIRE_LEN];
 uint32_t masks[]={EFS_SETATTR_SIZE|EFS_SETATTR_MTIME,EFS_SETATTR_SIZE,EFS_SETATTR_MODE,EFS_SETATTR_UID,EFS_SETATTR_GID,
  EFS_SETATTR_MODE|EFS_SETATTR_UID|EFS_SETATTR_GID,EFS_SETATTR_MTIME,EFS_SETATTR_ATIME,EFS_SETATTR_MTIME|EFS_SETATTR_ATIME,0,EFS_SETATTR_SIZE|EFS_SETATTR_MODE,EFS_SETATTR_SIZE|EFS_SETATTR_ATIME,
  EFS_SETATTR_SIZE|EFS_SETATTR_MTIME|EFS_SETATTR_ATIME,EFS_SETATTR_MODE|EFS_SETATTR_MTIME,EFS_SETATTR_UID|EFS_SETATTR_ATIME,0x100u,0x80000000u|EFS_SETATTR_MODE};
 for(unsigned i=0;i<sizeof masks/sizeof*masks;i++){
  sa.mask=masks[i];memcpy(sb,&sa,sizeof sa);
  int want=i<9;
  if(rpc_reply_wait_cut(EFS_MSG_INODE_SETATTR,sb,sizeof sb)!=want){fprintf(stderr,"setattr mask %x cut=%d\n",masks[i],!want);return 1;}
  assert(!rpc_reply_wait_cut(EFS_MSG_INODE_SETATTR,sb,sizeof sa));                /* no op-id suffix: waits */
 }
 /* APPEND: only the form with uuid, epoch, seq and ack (the receipt identity) */
 assert(rpc_reply_wait_cut(EFS_MSG_INODE_APPEND,buf,sizeof(struct efs_msg_inode_append)+EFS_APPEND_ACK_LEN));
 assert(!rpc_reply_wait_cut(EFS_MSG_INODE_APPEND,buf,sizeof(struct efs_msg_inode_append)+EFS_APPEND_OPID_LEN));
 assert(!rpc_reply_wait_cut(EFS_MSG_INODE_APPEND,buf,sizeof(struct efs_msg_inode_append)+EFS_SESS_WIRE_LEN));
 assert(!rpc_reply_wait_cut(EFS_MSG_INODE_APPEND,buf,sizeof(struct efs_msg_inode_append)));
 /* HOLD: only with its full op-id suffix, in no other length */
 for(uint32_t n=0;n<200;n++)assert(rpc_reply_wait_cut(EFS_MSG_INODE_HOLD,buf,n)==(n==sizeof(struct efs_msg_inode_hold)+EFS_OPID_WIRE_LEN));
 /* REPORT: only with a publication id (K106; the guard on a late copy and its open exception: K122) */
 struct efs_msg_report_chunks rp;memset(&rp,0,sizeof rp);
 rp.sync=EFS_REPORT_F_SESSION;assert(!rpc_reply_wait_cut(EFS_MSG_REPORT_CHUNKS,&rp,sizeof rp));
 rp.sync=EFS_REPORT_F_SESSION|EFS_REPORT_F_SYNC;assert(!rpc_reply_wait_cut(EFS_MSG_REPORT_CHUNKS,&rp,sizeof rp));
 rp.sync=EFS_REPORT_F_SESSION|EFS_REPORT_F_PUBID;assert(rpc_reply_wait_cut(EFS_MSG_REPORT_CHUNKS,&rp,sizeof rp));
 rp.sync|=EFS_REPORT_F_SYNC;assert(rpc_reply_wait_cut(EFS_MSG_REPORT_CHUNKS,&rp,sizeof rp));
 assert(!rpc_reply_wait_cut(EFS_MSG_REPORT_CHUNKS,&rp,sizeof rp-1));
 assert(!rpc_reply_wait_cut(EFS_MSG_REPORT_CHUNKS,NULL,sizeof rp));
 puts("client waiter cut: scenario PASS");return 0;}
'''
 with tempfile.TemporaryDirectory(prefix='efs-node-waiter-gate-') as d:
  x=build(d,code);q=subprocess.run(wrap()+[x],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=90)
  print(q.stdout,end='');assert q.returncode==0,(q.returncode,q.stderr)
 sys.exit(0)
if case=='ticket_src':
 for f,end in(('static int rpc_put_ticket(','int efs_client_rpc_put_ticket('),('static int session_command_reply(','int efs_client_rpc_identity_revoked('),('int efs_client_rpc_degraded_mark(','int efs_client_rpc_publication(')):
  body=cut(r,f,end);assert 'rpc_mkfs_exchange(' in body and 'efs_conn_recv_msg' not in body and 'efs_conn_send_msg' not in body,f
 h=cut(r,'static int rpc_mkfs_exchange(','/* Raw session replies');assert h.index('efs_conn_send_msg')<h.index('efs_client_conn_await_reply')<h.index('efs_conn_recv_msg')
 print('client waiter cut: scenario PASS');sys.exit(0)
a=s.find('static int node_cut_slot_locked(')
if a<0:a=s.index('enum { NODE_EX_FAILED') # a source without the shared cut: with this tree's client_internal.h (conn_dial_fd, verify_fix.sh) it runs and fails on assertions; with its own the dial_ scenarios do not compile
b=s.index('struct efs_conn *efs_client_conn_get(')
# the pool_size slice below carries cv_init_monotonic: conn_cv as the product builds it
macclock='#ifdef __APPLE__ /* no condition clock there: unit tests only */\n#define pthread_condattr_setclock(a,b) 0\n#endif\n'
code=r'''
#include "client_internal.h"
#include "efs/busy_pace.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <semaphore.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
struct efs_client g_client;
static int64_t monotonic_ms(void);
enum{SILENT,ANSWER,CLOSED};static _Atomic int closing; /* K387: the member closes every dial unanswered */static _Atomic int mode;static int declares,gated; /* a probe thread reads what a case sets */static int64_t deadline_abs;
static sem_t entered,go;static pthread_t runner;
#define DECLARES __atomic_load_n(&declares,__ATOMIC_SEQ_CST)
static int peer[2];static int refuse,mark_in_connect,late_answer,queued,slot_waits;static int64_t connect_mark;static __thread int mine; /* a test thread: any other is the background probe */
static sem_t probed;static __thread int hang,answered;static sem_t dialing;
static int redial_silent,seen_mute;static int64_t seen_down;static sem_t redialing,redial_go;
int efs_conn_peer_closed(const struct efs_conn *c){(void)c;return 0;}
void efs_conn_bind_gen(struct efs_conn *c,uint64_t *slot){(void)c;(void)slot;}
void efs_conn_note_ok(struct efs_conn *c){(void)c;}
static int forgotten; /* K270: a release leaves no receive destination on the conn */
void efs_conn_expect_reply(struct efs_conn *c,uint32_t h,void *b,uint32_t n){(void)c;assert(!h&&!b&&!n);forgotten++;}
int efs_rdma_available(void){return 0;}
int efs_rdma_client_upgrade(struct efs_conn *c){(void)c;return 0;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t n){(void)c;(void)t;(void)b;(void)n;return 0;}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *n){char x;if(recv(c->fd,&x,1,0)!=1)return -1;*t=0;*p=NULL;*n=0;return 0;}
static _Atomic int probe_dials,cap_after;static int reply_in_declare; /* probe connects that succeed; a reply on another conn lands during a declaration */
int efs_connect_tcp(const char *h,uint16_t p){if(closing){int sv[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,sv));if(closing==2)assert(write(sv[0],"x",1)==1); /* unread at its close: a reset */close(sv[1]);peer[1]=-1;return sv[0];}
 if(!mine&&cap_after&&probe_dials<=0){int sv[2];sem_post(&probed);mode=CLOSED;assert(!socketpair(AF_UNIX,SOCK_STREAM,0,sv));close(sv[1]);peer[1]=-1;return sv[0];} /* the member at its limit */
 if(!mine){sem_post(&probed);if(probe_dials<=0){errno=ECONNREFUSED;return -1;} /* a probe here only has to be seen starting */
 probe_dials--;assert(!socketpair(AF_UNIX,SOCK_STREAM,0,peer));return peer[0];}
 if(refuse){errno=ECONNREFUSED;return -1;}assert(!strcmp(h,"10.0.0.2")&&p==1234);assert(!socketpair(AF_UNIX,SOCK_STREAM,0,peer));
 if(mark_in_connect){g_client.node_mute[0]=1;g_client.node_down_until_ms[0]=connect_mark=monotonic_ms()+20000;}return peer[0];}
int efs_set_recv_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
int efs_set_send_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
static int real_conns; /* a case that takes a pooled conn a second time needs a conn that can be read */
struct efs_conn *efs_conn_wrap_tcp(int fd,int server){(void)server;if(real_conns){struct efs_conn *c=calloc(1,sizeof(*c));c->fd=fd;return c;}return (struct efs_conn *)(intptr_t)(fd+1);}
static int destroyed;static void *destroyed_conn;
void efs_conn_destroy(struct efs_conn *c){if((uintptr_t)c<65536){close((int)(intptr_t)c-1);close(peer[1]);}else{destroyed++;destroyed_conn=c;}}
uint64_t efs_net_deadline_ms(void){return (uint64_t)deadline_abs;}
static __thread int silent_once; /* the exchange's own bound has run out */
int efs_net_remaining_ms(int cap){if(silent_once){silent_once=0;return 0;}if(!deadline_abs)return cap;int64_t r=deadline_abs-monotonic_ms();return r<=0?0:r<cap?(int)r:cap;}
int efs_conn_declare(struct efs_conn *c){
 __atomic_fetch_add(&declares,1,__ATOMIC_SEQ_CST);
 if(reply_in_declare)efs_client_node_note_ok(3);
 if(answered){ /* the redial */
  pthread_mutex_lock(&g_client.conn_lock[0]);seen_mute=g_client.node_mute[0];seen_down=g_client.node_down_until_ms[0];pthread_mutex_unlock(&g_client.conn_lock[0]);
  if(!redial_silent)return EFS_OK;
  sem_post(&redialing);while(sem_wait(&redial_go)&&errno==EINTR);return EFS_ERR_NET;}
 if(hang){char x;sem_post(&dialing);while(recv((int)(intptr_t)c-1,&x,1,0)<0&&errno==EINTR){} /* ends only when its socket is shut down */
  if(late_answer){answered=1;return EFS_OK;}return EFS_ERR_NET;} /* late_answer: the reply was read just before the shutdown */
 if(mode==CLOSED)return EFS_ERR_NET;
 runner=pthread_self();
 if(gated){sem_post(&entered);while(sem_wait(&go)&&errno==EINTR);}
 if(mode==ANSWER)return EFS_OK;
 if(queued)assert(write(peer[1],"r",1)==1);
 silent_once=1;return EFS_ERR_NET;}
/* A checkout that queues for a slot: the wait itself frees slot 0. */
static int free_a_slot(pthread_mutex_t *m){slot_waits++;
 if(closing){pthread_mutex_unlock(m);struct timespec t={0,10000000};nanosleep(&t,NULL);pthread_mutex_lock(m);return 0;}
 g_client.conn_busy[0][0]=0;return 0;}
/* An RDMA conn: cq is its completion fd, `reply` a whole frame in its ring, conn->fd the control socket. `act` is what
 * happens between the first arm and the poll that follows it. */
struct efs_rdma_conn{int cq[2],reply,looks,act;};
enum{LAND=1,SHUT,REPOST,SPUR};
int efs_conn_reply_watch(struct efs_conn *c){
 struct efs_rdma_conn *r=c->rc;char x;
 __atomic_fetch_add(&r->looks,1,__ATOMIC_SEQ_CST);
 while(read(r->cq[0],&x,1)==1){}
 if(__atomic_load_n(&r->reply,__ATOMIC_SEQ_CST))return EFS_CONN_REPLY_READY;
 if(recv(c->fd,&x,1,MSG_PEEK|MSG_DONTWAIT)==0)return -1;                  /* retired */
 if(__atomic_load_n(&r->looks,__ATOMIC_SEQ_CST)==1){
  if(r->act==LAND||r->act==REPOST)__atomic_store_n(&r->reply,1,__ATOMIC_SEQ_CST);
  if(r->act==LAND||r->act==SPUR)assert(write(r->cq[1],"c",1)==1);
  if(r->act==SHUT)shutdown(c->fd,SHUT_RDWR);
 }
 return r->cq[0];
}
int efs_rdma_message_poll_ms(struct efs_rdma_conn *r){return r->act==REPOST?1:-1;}
static _Atomic uint64_t rpc_dl; /* a probe reads it while a case sets it */uint64_t efs_client_rpc_deadline_ms(void){return rpc_dl;}
void efs_client_rpc_set_deadline_ms(uint64_t d){(void)d;}
static int probe_ms=40;
#define EFS_NODE_PROBE_MS probe_ms
#undef EFS_IO_TIMEOUT_MS
#define EFS_IO_TIMEOUT_MS 300
static void node_probe_maybe_start(int idx, int64_t now);
#define EFS_NODE_DOWN_MS 30000
static int node_refused[EFS_MAX_NODES];static uint32_t probe_verdicts[EFS_MAX_NODES]; /* K387 */
#define EFS_NODE_ADMISSION_MS 5000
#define EFS_NODE_DOWN_FAILS 4
static int64_t monotonic_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
'''+macclock+'static int node_index_or_await(efs_node_id_t);\n'+cut(s,'static int pool_size(void)','void efs_client_conn_init(void)')+cut(s,'#define EFS_CLIENT_CONN_IDLE_MS','/* K33 live client view')+s[a:b]+'static int node_index_or_await(efs_node_id_t id){return node_index_for_id(id);}\nint efs_rdma_transport(void){return 0;}\n#define pthread_cond_timedwait(c,m,t) free_a_slot(m)\n'+cut(s,'struct efs_conn *efs_client_conn_get(','/* conn_wait: 0 no wait')+'#undef pthread_cond_timedwait\n'+cut(s,'void efs_client_node_note_reply(','static void node_probe_maybe_start(int idx, int64_t now);')+cut(s,'/* K106: members whose protocol','void efs_client_nodes_force_reprobe(void)')+cut(s,'/* conn_wait: 0 no wait','void efs_client_conn_invalidate_node')+cut(s,'void efs_client_conn_invalidate_node','void efs_client_conn_drop_one(')+cut(s,'void efs_client_conn_drop_one(','/* K106 (a): a request waiting')+cut(s,'void efs_client_conn_await_reply(','static char g_shutdown_reason')+'/* the helper\'s wait-scope calls: a read() has none */\nint efs_client_rpc_past_deadline(void){return 0;}\nint efs_wait_cancelled(void){return 0;}\nuint64_t efs_wait_now_ms(void){return 0;}\nuint64_t (efs_wait_until)(struct efs_wait *w,const struct efs_progress *p){(void)w;(void)p;return 0;}\n'+s[s.index('/* K387: members the start left without a conn.'):]+s[s.index('static void op_silent_drop('):s.index('\n}\n',s.index('int efs_client_nodes_wait_answer('))+3]+r'''
/* the member-list poll's one round, as the product has it; its view is not under test */
#include "efs/membership.h"
#define EFS_VIEW_INVALID 0
static struct {pthread_mutex_t mu;uint32_t next;struct efs_membership cur;} g_view={.mu=PTHREAD_MUTEX_INITIALIZER};
static int view_asked;
static int view_reply(int fd,struct efs_conn *c,struct efs_membership *o){(void)fd;(void)c;(void)o;view_asked++;return EFS_OK;}
static int view_consider(efs_node_id_t id,const struct efs_membership *m){(void)id;(void)m;return 0;}
static void view_refused_locked(int why,efs_node_id_t id,const struct efs_membership *m,const char *t){(void)why;(void)id;(void)m;(void)t;}
'''+cut(s,'/* One round: ask the next member','static void *view_thread(')+cut(r,'static int rpc_mkfs_exchange(','/* Raw session replies')+r'''
struct W{struct efs_conn *c;int sv[2];int done;pthread_t t;};
static void *waiter(void *p){struct W *w=p;mine=1;efs_client_conn_await_reply(3,w->c);__atomic_store_n(&w->done,1,__ATOMIC_SEQ_CST);return NULL;}
static int xrc;static int other_saw;
static void *other_thread_sees(void *p){(void)p;mine=1;other_saw=efs_client_op_silent(3)*2+efs_client_node_is_down(3);assert(!efs_client_conn_get(3));return NULL;}
static void *xchg(void *p){struct W *w=p;mine=1;uint8_t t;void *pl=NULL;uint32_t n;xrc=rpc_mkfs_exchange(3,w->c,(const uint8_t *)"b",1,&t,&pl,&n);free(pl);__atomic_store_n(&w->done,1,__ATOMIC_SEQ_CST);return NULL;}
static void *(*body)(void *)=waiter;
/* K387: one checkout of a member; the milliseconds it took. It must give no conn, no count and no down mark. */
static int64_t refused_ms_of(efs_node_id_t id,struct efs_conn *(*get)(efs_node_id_t)){int i=id==3?0:1;int64_t t=monotonic_ms();assert(!get(id));t=monotonic_ms()-t;
 pthread_mutex_lock(&g_client.conn_lock[i]);assert(!g_client.node_down_until_ms[i]&&!g_client.node_mute[i]&&!g_client.node_fail_streak[i]);
 pthread_mutex_unlock(&g_client.conn_lock[i]);assert(!efs_client_op_silent(id));return t;}
static int noaccept_now(void){pthread_mutex_lock(&g_client.conn_lock[0]);int v=g_client.node_noaccept[0];pthread_mutex_unlock(&g_client.conn_lock[0]);return v;}
static int64_t refused_ms(efs_node_id_t id){return refused_ms_of(id,efs_client_conn_get);}
/* 64 callers short of this member: each waits in the helper, as a short read() does */
static int woke;static void *wait64(void *p){(void)p;efs_node_id_t n=3;if(efs_client_nodes_wait_answer(&n,1,NULL)==1)__atomic_fetch_add(&woke,1,__ATOMIC_SEQ_CST);return NULL;}
static struct efs_conn *dial_got;static int dial_op;
static void *dialer(void *p){(void)p;mine=1;hang=1;dial_got=efs_client_conn_get(3);dial_op=efs_client_op_silent(3);return NULL;}
static void start(struct W *w,int slot){assert(!socketpair(AF_UNIX,SOCK_STREAM,0,w->sv));w->c=calloc(1,sizeof(*w->c));w->c->fd=w->sv[0];w->c->rc=NULL;
 w->done=0;g_client.conn[0][slot]=w->c;g_client.conn_busy[0][slot]=1;assert(!pthread_create(&w->t,NULL,body,w));}
static void reset(void){
 g_client.node_exch_end_ms[0]=0;memset(g_client.node_mute,0,sizeof g_client.node_mute);g_client.node_fail_streak[0]=0;g_client.node_down_until_ms[0]=0;
 declares=0;}
static void *take(void *a){(void)a;return efs_client_conn_park_take(3)?(void *)1:NULL;}
static void probe_ended(void){for(int busy=1;busy;){pthread_mutex_lock(&g_client.conn_lock[0]);busy=g_client.node_probe_inflight[0];pthread_mutex_unlock(&g_client.conn_lock[0]);}}
static void finish(struct W *w,int slot){close(w->sv[0]);close(w->sv[1]);free(w->c);g_client.conn[0][slot]=NULL;g_client.conn_busy[0][slot]=0;}
int main(int argc,char **argv){
 (void)argc;const char *which=argv[1];
 alarm(60);mine=1;sem_init(&entered,0,0);sem_init(&go,0,0);sem_init(&probed,0,0);
 for(int i=0;i<EFS_MAX_NODES;i++){pthread_mutex_init(&g_client.conn_lock[i],NULL);cv_init_monotonic(&g_client.conn_cv[i]);g_client.node_probe_fd[i]=-1;}
 strcpy(g_client.nodes[0].addr,"10.0.0.2");g_client.nodes[0].port=1234;g_client.nodes[0].id=3;g_client.node_count=1;
 char x;struct W w[2];reset();
 if(!strcmp(which,"rdma")){
  struct efs_rdma_conn r;
  #define RDMA(a) do{reset();memset(&r,0,sizeof r);r.act=(a);assert(!pipe(r.cq)&&!fcntl(r.cq[0],F_SETFL,O_NONBLOCK));\
   assert(!socketpair(AF_UNIX,SOCK_STREAM,0,w[0].sv));w[0].c=calloc(1,sizeof(*w[0].c));w[0].c->fd=w[0].sv[0];w[0].c->rc=&r;\
   w[0].c->recv_timeout_ms=30000;w[0].done=0;g_client.conn[0][0]=w[0].c;g_client.conn_busy[0][0]=1;\
   assert(!pthread_create(&w[0].t,NULL,waiter,&w[0]));}while(0)
  #define JOINED() do{pthread_join(w[0].t,NULL);close(r.cq[0]);close(r.cq[1]);}while(0)
  #define OPEN_AND_UNMARKED() (recv(w[0].sv[0],&x,1,MSG_DONTWAIT)<0&&errno==EAGAIN&&!g_client.node_down_until_ms[0]&&!g_client.node_mute[0]&&!g_client.conn_wait[0][0])
  mode=ANSWER;probe_ms=500;      /* the three below end long before a probe step: an exchange means an event was missed */
  RDMA(LAND);JOINED();assert(r.looks==2&&!DECLARES&&OPEN_AND_UNMARKED());finish(&w[0],0);
  RDMA(SHUT);JOINED();assert(r.looks==2&&!DECLARES&&!g_client.conn_wait[0][0]&&!g_client.node_down_until_ms[0]);finish(&w[0],0);
  RDMA(REPOST);JOINED();assert(r.looks==2&&!DECLARES&&OPEN_AND_UNMARKED());finish(&w[0],0);
  probe_ms=40;gated=1;RDMA(0);   /* a live member: its declaration is answered, the reply lands later */
  sem_wait(&entered);gated=0;sem_post(&go);
  assert(!__atomic_load_n(&w[0].done,__ATOMIC_SEQ_CST));
  __atomic_store_n(&r.reply,1,__ATOMIC_SEQ_CST);assert(write(r.cq[1],"c",1)==1);JOINED();
  assert(DECLARES>=1&&OPEN_AND_UNMARKED());finish(&w[0],0);
  mode=SILENT;destroyed=0;RDMA(SPUR);JOINED();   /* a wake that is no reply, then silence */
  assert(DECLARES==1&&g_client.node_mute[0]&&g_client.node_down_until_ms[0]>monotonic_ms()+EFS_NODE_DOWN_MS-1000);
  assert(recv(w[0].sv[0],&x,1,MSG_DONTWAIT)==0&&g_client.conn_wait[0][0]==CONN_WAIT_CUT);
  efs_client_conn_release(3,w[0].c);assert(destroyed==1&&destroyed_conn==w[0].c&&!g_client.conn[0][0]&&!g_client.conn_wait[0][0]);
  finish(&w[0],0);
  puts("client waiter cut: scenario PASS");return 0;
 }
 if(!strcmp(which,"drop_one")){
  /* Two idle conns and a busy one (the unanswered request) of one member: drop_one destroys the busy one only; drop flushes the idle ones too. */
  struct efs_conn *c[3];for(int i=0;i<3;i++){c[i]=calloc(1,sizeof(*c[i]));g_client.conn[0][i]=c[i];}
  g_client.conn_busy[0][2]=1;destroyed=0;
  efs_client_conn_drop_one(3,c[2]);
  assert(destroyed==1&&g_client.conn[0][0]==c[0]&&g_client.conn[0][1]==c[1]&&!g_client.conn[0][2]&&!g_client.conn_busy[0][2]);
  g_client.conn[0][2]=c[2];g_client.conn_busy[0][2]=1;destroyed=0;
  efs_client_conn_drop(3,c[2]);
  assert(destroyed==3&&!g_client.conn[0][0]&&!g_client.conn[0][1]&&!g_client.conn[0][2]);
  for(int i=0;i<3;i++)free(c[i]);
  puts("client waiter cut: scenario PASS");return 0;
 }
 if(!strcmp(which,"full_flush")){
  /* K387: while the member takes no new conn, only a failed conn is closed and the reap leaves one. */
  struct efs_conn *c[3];
  /* static: a destroyed conn is only counted here, so nothing frees it */
  static struct efs_conn slot3[64];static int used3;
  #define THREE() do{for(int i=0;i<3;i++){assert(used3<64);c[i]=&slot3[used3++];c[i]->last_ok_ms=1;g_client.conn[0][i]=c[i];g_client.conn_busy[0][i]=0;}destroyed=0;}while(0)
  #define HELD() (!!g_client.conn[0][0]+!!g_client.conn[0][1]+!!g_client.conn[0][2])
  g_client.node_noaccept[0]=2;                                                    /* at its cap */
  THREE();g_client.conn_busy[0][2]=1;efs_client_conn_drop(3,c[2]);assert(destroyed==1&&HELD()==2);
  THREE();efs_client_conn_invalidate_node(3);assert(!destroyed&&HELD()==3);
  conn_reaped_ms[0]=0;conn_reap_idle_locked(0,monotonic_ms()+100000);assert(HELD()==1);
  /* K502: unused for longer than one probe's pace is idle while the member is at its cap, and not otherwise */
  #define AGED() do{THREE();int64_t at=monotonic_ms();c[0]->last_ok_ms=c[1]->last_ok_ms=at-EFS_NODE_PROBE_MS-500;c[2]->last_ok_ms=at;conn_reaped_ms[0]=0;conn_reap_idle_locked(0,at);}while(0)
  AGED();assert(destroyed==2&&HELD()==1&&g_client.conn[0][2]==c[2]);
  g_client.node_noaccept[0]=0;AGED();assert(!destroyed&&HELD()==3);                                                    /* the state is over: as before */
  THREE();g_client.conn_busy[0][2]=1;efs_client_conn_drop(3,c[2]);assert(destroyed==3&&!HELD());
  THREE();efs_client_conn_invalidate_node(3);assert(destroyed==3&&!HELD());
  /* The reap keeps one conn whether or not the member is known to be at its cap: a mount idle past 30 s must
   * not give up its last conn to a member that filled meanwhile. */
  THREE();conn_reaped_ms[0]=0;conn_reap_idle_locked(0,monotonic_ms()+100000);assert(destroyed==2&&HELD()==1);
  puts("client waiter cut: scenario PASS");return 0;
 }
 if(!strncmp(which,"dial_",5)){
  /* The real efs_client_conn_get: a dial of the member in slot 0 of an empty pool. */
  struct efs_conn *g;
  if(!strcmp(which,"dial_marks")){
   mode=SILENT;
   g=efs_client_conn_get(3);
   assert(!g&&DECLARES==1&&g_client.node_mute[0]&&g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS&&g_client.node_down_until_ms[0]>monotonic_ms()+EFS_NODE_DOWN_MS-1000);
   assert(efs_client_op_silent(3)&&!efs_client_op_silent(2)&&efs_client_node_is_down(3));
   while(sem_wait(&probed)&&errno==EINTR);                                       /* the probe started at the mark */
   efs_client_op_silent_mark(3);efs_client_op_silent_mark(3);efs_client_op_silent_mark(2);   /* idempotent, per member */
   efs_client_op_silent_clear();
   assert(!efs_client_op_silent(3)&&!efs_client_op_silent(2)&&efs_client_node_is_down(3));
   for(int busy=1;busy;){pthread_mutex_lock(&g_client.conn_lock[0]);busy=g_client.node_probe_inflight[0];pthread_mutex_unlock(&g_client.conn_lock[0]);}
   /* the reply is queued when the bound runs out (this client was late, not the member): no silence, no mark */
   reset();queued=1;
   g=efs_client_conn_get(3);
   assert(!g&&DECLARES==1&&!g_client.node_mute[0]&&!g_client.node_down_until_ms[0]&&g_client.node_fail_streak[0]==1&&!efs_client_op_silent(3));
   /* a dial that queued for a pool slot had only the rest of the bound: counted, not a mark by itself */
   reset();queued=0;for(int i=0;i<pool_size();i++)g_client.conn_busy[0][i]=1;
   g=efs_client_conn_get(3);
   assert(!g&&slot_waits==1&&DECLARES==1&&g_client.node_mute[0]&&g_client.node_fail_streak[0]==1&&!g_client.node_down_until_ms[0]&&efs_client_op_silent(3));
  }else if(!strcmp(which,"dial_cuts_waits")){
   /* Slot 0: a replay-safe wait, nothing to read. Slot 1: the same, its reply queued. Slot 2: a request that may not be
    * cut. A silent dial (slot 3) marks the member. */
   struct efs_conn c[3];int sv[3][2];mode=SILENT;g_client.node_probe_after_ms[0]=INT64_MAX;
   for(int i=0;i<3;i++){memset(&c[i],0,sizeof c[i]);assert(!socketpair(AF_UNIX,SOCK_STREAM,0,sv[i]));c[i].fd=sv[i][0];
    g_client.conn[0][i]=&c[i];g_client.conn_busy[0][i]=1;g_client.conn_wait[0][i]=i<2;}
   assert(write(sv[1][1],"r",1)==1);
   g=efs_client_conn_get(3);assert(!g&&DECLARES==1&&g_client.node_down_until_ms[0]>monotonic_ms());
   assert(recv(sv[0][0],&x,1,MSG_DONTWAIT)==0&&g_client.conn_wait[0][0]==CONN_WAIT_CUT);
   assert(recv(sv[1][0],&x,1,MSG_DONTWAIT)==1&&x=='r'&&recv(sv[1][0],&x,1,MSG_DONTWAIT)<0&&errno==EAGAIN&&g_client.conn_wait[0][1]==1);
   assert(recv(sv[2][0],&x,1,MSG_DONTWAIT)<0&&errno==EAGAIN&&!g_client.conn_wait[0][2]);
  }else if(!strcmp(which,"dial_all_threads")){
   mode=SILENT;g_client.node_probe_after_ms[0]=INT64_MAX;
   g=efs_client_conn_get(3);
   assert(!g&&efs_client_op_silent(3)&&efs_client_node_is_down(3));
   pthread_t o;assert(!pthread_create(&o,NULL,other_thread_sees,NULL));pthread_join(o,NULL);
   assert(other_saw==1&&DECLARES==1&&efs_client_op_silent(3));   /* down there, not that thread's operation mark, no second dial */
   efs_client_op_silent_clear();
  }else if(!strcmp(which,"dial_deadline")){
   mode=SILENT;g_client.node_probe_after_ms[0]=INT64_MAX;rpc_dl=(uint64_t)monotonic_ms()+100;
   g=efs_client_conn_get(3);
   assert(!g&&!efs_client_op_silent(3)&&!g_client.node_down_until_ms[0]);
  }else if(!strcmp(which,"dial_refused")){
   refuse=1;
   g=efs_client_conn_get(3);
   assert(!g&&DECLARES==0&&!g_client.node_mute[0]&&g_client.node_fail_streak[0]==1&&!g_client.node_down_until_ms[0]&&!efs_client_op_silent(3));
  }else if(!strcmp(which,"dial_closed")||!strcmp(which,"dial_closed_reset")){
   /* a new mount at a member at its cap: no conn at once, no count, no mark, no dial of its own again */
   closing=which[11]?2:1;mode=CLOSED;
   assert(refused_ms(3)<1000&&g_client.node_noaccept[0]);
   for(int i=0;i<50;i++)assert(refused_ms(3)<100);
   probe_ended();assert(DECLARES<=2&&g_client.node_noaccept[0]);   /* the dial that found it and at most one probe */
  }else if(!strcmp(which,"dial_closed_held")){
   /* a warm mount: the held conn is handed out; with it busy the caller queues for it, as for a busy pool */
   g_client.conn[0][0]=calloc(1,sizeof(struct efs_conn));g_client.conn[0][0]->last_ok_ms=monotonic_ms();
   g_client.conn_busy[0][0]=1;closing=1;mode=CLOSED;
   rpc_dl=(uint64_t)monotonic_ms()+200;int64_t t=monotonic_ms();assert(!efs_client_conn_get(3)&&monotonic_ms()-t>=150);rpc_dl=0;
   assert(g_client.node_noaccept[0]&&!g_client.node_fail_streak[0]&&!g_client.node_down_until_ms[0]);
   g_client.conn_busy[0][0]=0;g_client.conn[0][0]->last_ok_ms=monotonic_ms();
   assert(efs_client_conn_get(3)==g_client.conn[0][0]);                          /* still busy from here */
   closing=0;mode=ANSWER;probe_dials=100;int64_t until=monotonic_ms()+3000;    /* the probe ends the state */
   while(noaccept_now()&&monotonic_ms()<until){rpc_dl=(uint64_t)monotonic_ms()+100;(void)efs_client_conn_get(3);}
   probe_ended();assert(!g_client.node_noaccept[0]);rpc_dl=0;
  }else if(!strcmp(which,"dial_closed_dies")){
   /* it dies while the state is set: counted and marked, not waited for */
   closing=1;mode=CLOSED;assert(refused_ms(3)<1000&&g_client.node_noaccept[0]);
   closing=0;refuse=1;probe_ended();int64_t until=monotonic_ms()+5000;
   while(!g_client.node_down_until_ms[0]&&monotonic_ms()<until){assert(!efs_client_conn_get(3));usleep(10000);}
   assert(g_client.node_down_until_ms[0]&&!g_client.node_noaccept[0]);probe_ended();
  }else if(!strcmp(which,"dial_closed_silent")){
   /* it stops answering while the state is set: the silent path, the state ends */
   closing=1;mode=CLOSED;assert(refused_ms(3)<1000&&g_client.node_noaccept[0]);
   probe_ended();closing=0;mode=SILENT;g_client.node_probe_after_ms[0]=INT64_MAX;
   g_client.node_noaccept[0]=0;                                                    /* the next dial is the caller's */
   assert(!efs_client_conn_get(3)&&g_client.node_mute[0]&&!g_client.node_noaccept[0]);probe_ended();
  }else if(!strcmp(which,"dial_closed_two")){
   strcpy(g_client.nodes[1].addr,"10.0.0.2");g_client.nodes[1].port=1234;g_client.nodes[1].id=4;g_client.node_count=2;
   closing=1;mode=CLOSED;
   assert(refused_ms(3)<1000&&refused_ms(4)<1000&&refused_ms(3)<100&&refused_ms(4)<100);   /* the caller decides */
   probe_ended();
  }else if(!strcmp(which,"dial_closed_ends")){
   closing=1;mode=CLOSED;assert(refused_ms(3)<1000);
   probe_ended();closing=0;mode=ANSWER;probe_dials=100;int64_t until=monotonic_ms()+3000;g=NULL;
   while(!g&&monotonic_ms()<until){g=efs_client_conn_get(3);usleep(10000);}
   assert(g&&!g_client.node_noaccept[0]);efs_client_conn_drop_one(3,g);probe_ended();
   closing=1;mode=CLOSED;assert(refused_ms(3)<1000&&g_client.node_noaccept[0]);    /* a new state */
   probe_ended();
  }else if(!strcmp(which,"dial_only")){
   /* a parking delegation poll leaves callers a conn, or a dial while the member takes dials */
   for(int i=0;i<2;i++){g_client.conn[0][i]=calloc(1,sizeof(struct efs_conn));g_client.conn[0][i]->last_ok_ms=monotonic_ms();}
   g_client.node_noaccept[0]=2;closing=1;mode=CLOSED;     /* a full member: the probe's dials are closed too */
   pthread_t t[2];void *won[2];                             /* two watchers at the same moment, two conns */
   for(int i=0;i<2;i++)assert(!pthread_create(&t[i],NULL,take,NULL));
   for(int i=0;i<2;i++)pthread_join(t[i],&won[i]);
   assert(!!won[0]+!!won[1]==1);                            /* one parks, the other asks unparked */
   int64_t t0=monotonic_ms();struct efs_conn *c=efs_client_conn_get(3);
   assert(c&&monotonic_ms()-t0<500);efs_client_conn_release(3,c);  /* a PUT gets one at once */
   probe_ended();                                           /* nothing else writes the state below */
   efs_client_conn_park_give(3);
   g_client.conn[0][2]=calloc(1,sizeof(struct efs_conn));g_client.conn[0][2]->last_ok_ms=monotonic_ms();
   assert(efs_client_conn_park_take(3)&&efs_client_conn_park_take(3)&&!efs_client_conn_park_take(3)); /* three: both */
   efs_client_conn_park_give(3);efs_client_conn_park_give(3);
   g_client.conn_wait[0][1]=CONN_WAIT_CUT;g_client.conn_wait[0][2]=CONN_WAIT_CUT;
   assert(!efs_client_conn_park_take(3));                   /* a cut conn is not handed out: one left */
   g_client.conn_wait[0][1]=g_client.conn_wait[0][2]=0;
   efs_client_conn_drop(3,g_client.conn[0][2]);efs_client_conn_drop(3,g_client.conn[0][1]);
   assert(!efs_client_conn_park_take(3));                   /* the pool shrank to one */
   g_client.node_noaccept[0]=NOACCEPT_SILENT;assert(!efs_client_conn_park_take(3)); /* no dial then either */
   g_client.node_noaccept[0]=0;                             /* dials open: one conn parks, a pool of one never */
   if(pool_size()>2){assert(efs_client_conn_park_take(3));efs_client_conn_park_give(3);}
   assert(!node_parked[0]);
   uint32_t n=g_client.node_count;                           /* a member is added while a poll is parked */
   assert(efs_client_conn_park_take(3));
   g_client.nodes[n].id=9;__atomic_store_n(&g_client.node_count,n+1,__ATOMIC_RELEASE);
   efs_client_conn_park_give(3);assert(!node_parked[0]&&!node_parked[n]);
   g_client.node_count=n;
  }else if(!strcmp(which,"dial_back")){
   real_conns=1;
   /* the probe that clears a down mark leaves the pooled conn, with no call and no further dial */
   mode=ANSWER;probe_dials=100;g_client.node_down_until_ms[0]=monotonic_ms()+EFS_NODE_DOWN_MS;
   assert(efs_client_node_is_down(3));probe_ended();
   assert(g_client.conn[0][0]&&!g_client.conn_busy[0][0]&&!g_client.node_down_until_ms[0]);
   assert(probe_dials==98&&DECLARES==2);                         /* the hello, then the pooled one */
   struct efs_conn *c=efs_client_conn_get(3);assert(c&&probe_dials==98);efs_client_conn_drop_one(3,c);
   /* at its limit: the mark is cleared, no conn is made and the probe does not go on */
   probe_dials=1;cap_after=1;g_client.node_probe_after_ms[0]=0;g_client.node_down_until_ms[0]=monotonic_ms()+EFS_NODE_DOWN_MS;
   while(!sem_trywait(&probed)){}
   assert(efs_client_node_is_down(3));probe_ended();usleep(200000);
   int dials=0;while(!sem_trywait(&probed))dials++;
   assert(dials==2&&!g_client.conn[0][0]&&!g_client.node_down_until_ms[0]&&!g_client.node_fail_streak[0]&&g_client.node_noaccept[0]==NOACCEPT_FULL);
   /* the pooled dial fails: counted once, as any caller's, and no retry */
   g_client.node_noaccept[0]=0;mode=ANSWER;cap_after=0;probe_dials=1;g_client.node_probe_after_ms[0]=0;
   g_client.node_down_until_ms[0]=monotonic_ms()+EFS_NODE_DOWN_MS;
   assert(efs_client_node_is_down(3));probe_ended();usleep(200000);
   dials=0;while(!sem_trywait(&probed))dials++;
   assert(dials==2&&!g_client.conn[0][0]&&!g_client.node_down_until_ms[0]&&g_client.node_fail_streak[0]==1);
  }else if(!strcmp(which,"dial_view")){
   /* one round of the member-list poll starts the probe of every down member, at 3 members and at 9, and still asks one */
   for(int i=1;i<9;i++){g_client.nodes[i]=g_client.nodes[0];g_client.nodes[i].id=10+i;}
   for(uint32_t n=3;n<=9;n+=6){
    for(uint32_t down=1;down<=2;down++){
     g_client.node_count=n;g_view.next=0;view_asked=0;probe_dials=0;
     for(uint32_t i=0;i<n;i++){g_client.node_probe_after_ms[i]=0;g_client.node_down_until_ms[i]=i>=n-down?monotonic_ms()+EFS_NODE_DOWN_MS:0;
      if(!g_client.conn[i][0]){g_client.conn[i][0]=calloc(1,sizeof(struct efs_conn));}
      g_client.conn[i][0]->last_ok_ms=monotonic_ms();}
     int64_t t0=monotonic_ms();view_round(0);assert(monotonic_ms()-t0<500&&view_asked==1);
     uint32_t seen=0;while(seen<down&&monotonic_ms()-t0<2000){if(!sem_trywait(&probed))seen++;else usleep(1000);}
     if(seen!=down){fprintf(stderr,"n=%u down=%u: %u probes in one round\n",n,down,seen);return 1;}
     for(uint32_t i=0;i<n;i++)for(int busy=1;busy;){pthread_mutex_lock(&g_client.conn_lock[i]);busy=g_client.node_probe_inflight[i];pthread_mutex_unlock(&g_client.conn_lock[i]);}
    }
   }
  }else if(!strcmp(which,"dial_kept")){
   real_conns=1;
   /* marked down at the start: the start does not wait, and a conn is held once the member answers, with no call */
   g_client.node_mute[0]=1;g_client.node_down_until_ms[0]=monotonic_ms()+EFS_NODE_DOWN_MS;mode=ANSWER;probe_dials=100;int64_t t0=monotonic_ms();
   assert(efs_client_hold_members((uint64_t)t0+10000)==0&&monotonic_ms()-t0<1000);
   int held=0;
   while(!held&&monotonic_ms()-t0<5000){usleep(10000);pthread_mutex_lock(&g_client.conn_lock[0]);held=g_client.conn[0][0]!=NULL;pthread_mutex_unlock(&g_client.conn_lock[0]);}
   assert(held&&!g_client.node_down_until_ms[0]);probe_ended();
  }else if(!strcmp(which,"dial_closed_once")){
   /* the member closes exactly one dial and takes the next: what the call after it gets. test_k387_oneshot.py models this */
   closing=1;mode=CLOSED;struct efs_conn *a=efs_client_conn_get(3);closing=0;mode=ANSWER;probe_dials=100;int64_t t0=monotonic_ms();
   struct efs_conn *b=efs_client_conn_get(3);
   printf("K387 once: first %s, second %s after %lld ms\n",a?"a conn":"NULL",b?"a conn":"NULL",(long long)(monotonic_ms()-t0));fflush(stdout);
   assert(!a&&!b&&"head: the call after one closed dial is refused undialled");
   while(!b&&monotonic_ms()-t0<3000){usleep(10000);b=efs_client_conn_get(3);}
   assert(b&&"and gets a conn once the probe is answered");efs_client_conn_drop_one(3,b);probe_ended();
  }else if(!strcmp(which,"dial_closed_says")){
   /* a state that lasts is said again once a minute, with its age and the closed probes */
   closing=1;mode=CLOSED;assert(refused_ms(3)<1000);probe_ended();
   g_client.node_full_since_ms[0]-=61000;g_client.node_full_said_ms[0]-=61000;
   for(int i=0;i<2;i++){usleep(60000);assert(refused_ms(3)<1000);probe_ended();}   /* one line for both probes */
   assert(g_client.node_full_probes[0]>=2);
  }else if(!strcmp(which,"dial_closed_helper_held")){
   /* a full member with a held conn is usable: a read short of two does not wait for it; with the conn gone it does */
   g_client.conn[0][0]=calloc(1,sizeof(struct efs_conn));g_client.conn[0][0]->last_ok_ms=monotonic_ms();
   g_client.conn_busy[0][0]=1;closing=1;mode=CLOSED;
   rpc_dl=(uint64_t)monotonic_ms()+200;assert(!efs_client_conn_get(3));efs_node_id_t n=3;
   rpc_dl=(uint64_t)monotonic_ms()+40000;int64_t t0=monotonic_ms();
   assert(g_client.node_noaccept[0]&&efs_client_nodes_wait_answer(&n,1,NULL)==0&&monotonic_ms()-t0<200);
   /* the conn goes: now waited for; it comes back: answered */
   struct efs_conn *kept=g_client.conn[0][0];pthread_mutex_lock(&g_client.conn_lock[0]);g_client.conn[0][0]=NULL;pthread_mutex_unlock(&g_client.conn_lock[0]);
   pthread_t t;assert(!pthread_create(&t,NULL,wait64,NULL));usleep(500000);assert(!__atomic_load_n(&woke,__ATOMIC_SEQ_CST));
   pthread_mutex_lock(&g_client.conn_lock[0]);g_client.conn[0][0]=kept;pthread_mutex_unlock(&g_client.conn_lock[0]);
   pthread_join(t,NULL);assert(woke==1);rpc_dl=0;probe_ended();
  }else if(!strcmp(which,"dial_closed_wait")){
   /* 64 callers wait for one member: one dial per probe period for all of them; a dial that gets through wakes all */
   closing=1;mode=CLOSED;assert(refused_ms(3)<1000);
   pthread_t t[64];int64_t from=monotonic_ms();rpc_dl=(uint64_t)from+40000; /* the read()s have a deadline; past_deadline is stubbed */
  for(int i=0;i<64;i++)assert(!pthread_create(&t[i],NULL,wait64,NULL));
   usleep(3500000);int dials=DECLARES;assert(dials>=2&&dials<=2+(monotonic_ms()-from)/EFS_NODE_PROBE_MS);
   assert(!__atomic_load_n(&woke,__ATOMIC_SEQ_CST));
   closing=0;mode=ANSWER;probe_dials=100;for(int i=0;i<64;i++)pthread_join(t[i],NULL);
   if(woke!=64)fprintf(stderr,"woke=%d noaccept=%d\n",woke,noaccept_now());
   assert(woke==64);rpc_dl=0;probe_ended();
  }else if(!strcmp(which,"dial_cut")){
   alarm(10);sem_init(&dialing,0,0);mode=SILENT;g_client.node_probe_after_ms[0]=INT64_MAX;
   pthread_t d;assert(!pthread_create(&d,NULL,dialer,NULL));sem_wait(&dialing);   /* the dial holds slot 0 */
   start(&w[0],1);pthread_join(w[0].t,NULL);pthread_join(d,NULL);
   assert(!dial_got&&dial_op&&DECLARES==2&&g_client.node_mute[0]&&g_client.node_down_until_ms[0]>0);
   assert(!g_client.conn[0][0]&&!g_client.conn_busy[0][0]&&!g_client.conn_wait[0][0]&&!g_client.conn_dial_fd[0][0]);
   assert(recv(w[0].sv[0],&x,1,MSG_DONTWAIT)==0);finish(&w[0],1);
  }else if(!strcmp(which,"dial_answered")){
   alarm(10);sem_init(&dialing,0,0);mode=SILENT;late_answer=1;g_client.node_probe_after_ms[0]=INT64_MAX;
   pthread_t d;assert(!pthread_create(&d,NULL,dialer,NULL));sem_wait(&dialing);   /* the dial holds slot 0 */
   start(&w[0],1);pthread_join(w[0].t,NULL);pthread_join(d,NULL);
   assert(dial_got&&!dial_op&&DECLARES==3&&g_client.conn[0][0]==dial_got&&g_client.conn_busy[0][0]);
   assert(seen_mute&&seen_down>monotonic_ms());                                    /* the mark stood during the redial */
   assert(!g_client.node_mute[0]&&!g_client.node_fail_streak[0]&&!g_client.node_down_until_ms[0]);
   assert(!g_client.conn_wait[0][0]&&!g_client.conn_dial_fd[0][0]);
   efs_client_conn_release(3,dial_got);finish(&w[0],1);
  }else if(!strcmp(which,"dial_answered_silent")){
   alarm(10);sem_init(&dialing,0,0);sem_init(&redialing,0,0);sem_init(&redial_go,0,0);mode=SILENT;late_answer=redial_silent=1;g_client.node_probe_after_ms[0]=INT64_MAX;
   pthread_t d;assert(!pthread_create(&d,NULL,dialer,NULL));sem_wait(&dialing);   /* the dial holds slot 0 */
   start(&w[0],1);pthread_join(w[0].t,NULL);sem_wait(&redialing);                 /* the redial is inside its declaration */
   assert(seen_mute&&seen_down>monotonic_ms());
   g=efs_client_conn_get(3);                                                     /* no other checkout is let in */
   assert(!g&&DECLARES==3);
   sem_post(&redial_go);pthread_join(d,NULL);
   assert(!dial_got&&dial_op&&DECLARES==3&&g_client.node_mute[0]&&g_client.node_down_until_ms[0]==seen_down);
   assert(!g_client.conn[0][0]&&!g_client.conn_busy[0][0]&&!g_client.conn_wait[0][0]&&!g_client.conn_dial_fd[0][0]);
   finish(&w[0],1);
  }else if(!strcmp(which,"dial_first")){
   alarm(10);sem_init(&dialing,0,0);mode=SILENT;g_client.node_probe_after_ms[0]=INT64_MAX;
   pthread_t d;assert(!pthread_create(&d,NULL,dialer,NULL));sem_wait(&dialing);   /* the dial holds slot 0 */
   g=efs_client_conn_get(3);                                                     /* silent for its bound: marks and ends it */
   assert(!g);pthread_join(d,NULL);
   assert(!dial_got&&dial_op&&DECLARES==2&&g_client.node_down_until_ms[0]>monotonic_ms());
   assert(!g_client.conn_busy[0][0]&&!g_client.conn_wait[0][0]&&!g_client.conn_dial_fd[0][0]);
  }else if(!strcmp(which,"dial_marked")){
   mode=SILENT;mark_in_connect=1;g_client.node_probe_after_ms[0]=INT64_MAX;
   g=efs_client_conn_get(3);
   assert(!g&&DECLARES==0&&efs_client_op_silent(3)&&!g_client.conn_busy[0][0]&&!g_client.conn_dial_fd[0][0]);
   assert(g_client.node_down_until_ms[0]==connect_mark&&g_client.node_fail_streak[0]==1);   /* a refused dial is no new evidence */
  }else{
   mode=ANSWER;g=efs_client_conn_get(3);
   assert(g&&DECLARES==1&&!g_client.node_mute[0]&&!g_client.node_fail_streak[0]&&!g_client.node_down_until_ms[0]&&!efs_client_op_silent(3));
   efs_client_conn_release(3,g);
  }
  puts("client waiter cut: scenario PASS");return 0;
 }
 if(!strcmp(which,"answers_dial")){
  /* K106: a member that answers the conns held and takes no new one (out of descriptors). */
  struct efs_conn *held=calloc(1,sizeof(*held)),*g;mode=SILENT;g_client.node_probe_after_ms[0]=INT64_MAX;
  g_client.conn[0][0]=held;g_client.conn_busy[0][0]=1;reply_in_declare=1;
  g=efs_client_conn_get(3);                       /* dials slot 1; silent, a reply landed meanwhile */
  assert(!g&&DECLARES==1&&g_client.node_noaccept[0]&&!g_client.node_down_until_ms[0]&&!g_client.node_fail_streak[0]);
  assert(efs_client_op_silent(3)&&!g_client.conn_busy[0][1]);efs_client_op_silent_clear();
  g_client.conn_busy[0][0]=0;g=efs_client_conn_get(3);assert(g==held&&DECLARES==1);            /* the held conn, no dial */
  g=efs_client_conn_get(3);assert(g==held&&DECLARES==1&&slot_waits==1);   /* busy, slot 1 empty: it queues, no dial */
  g_client.conn[0][0]=NULL;g_client.conn_busy[0][0]=0;reply_in_declare=0;mode=ANSWER;   /* none held: dial as before */
  g=efs_client_conn_get(3);assert(g&&g!=held&&DECLARES==2&&!g_client.node_noaccept[0]);
  efs_client_conn_release(3,g);efs_conn_destroy(g);g_client.conn[0][0]=NULL;
  /* a reply from before the dial is no answer to it */
  reset();mode=SILENT;g_client.node_reply_ms[0]=monotonic_ms()-1000;g_client.conn[0][0]=held;g_client.conn_busy[0][0]=1;
  g=efs_client_conn_get(3);
  assert(!g&&DECLARES==1&&!g_client.node_noaccept[0]&&g_client.node_down_until_ms[0]>monotonic_ms());
  free(held);
 }else if(!strcmp(which,"answers_exchange")){
  mode=SILENT;gated=1;g_client.node_probe_after_ms[0]=INT64_MAX;start(&w[0],0);
  sem_wait(&entered);efs_client_node_note_reply(3);sem_post(&go);       /* a BUSY or COMMIT reply during the exchange */
  sem_wait(&entered);                                     /* the next exchange runs: the first verdict is applied */
  pthread_mutex_lock(&g_client.conn_lock[0]);
  assert(g_client.node_noaccept[0]&&!g_client.node_down_until_ms[0]&&g_client.conn_wait[0][0]==1);
  pthread_mutex_unlock(&g_client.conn_lock[0]);
  assert(recv(w[0].sv[0],&x,1,MSG_DONTWAIT)<0&&errno==EAGAIN);
  sem_post(&go);pthread_join(w[0].t,NULL);                /* no reply since this one began */
  assert(DECLARES==2&&g_client.node_down_until_ms[0]>monotonic_ms()&&recv(w[0].sv[0],&x,1,MSG_DONTWAIT)==0);
  finish(&w[0],0);
 }else if(!strcmp(which,"answers_probe")){
  struct efs_conn *held=calloc(1,sizeof(*held)),*g;g_client.conn[0][0]=held;
  #define PROBED(m) do{mode=(m);probe_dials=1;g_client.node_probe_after_ms[0]=0;\
   g=efs_client_conn_get(3);assert(g==held);probe_ended();g_client.conn_busy[0][0]=0;assert(!probe_dials);}while(0)
  g_client.node_noaccept[0]=1;
  PROBED(SILENT);assert(DECLARES==1&&g_client.node_noaccept[0]&&!g_client.node_down_until_ms[0]);  /* nothing was asked of it */
  PROBED(ANSWER);assert(!g_client.node_noaccept[0]&&!g_client.node_down_until_ms[0]);
  free(held);
 }else if(!strcmp(which,"ticket_halted")){
  /* The ticket exchange against a halted leader: the request is sent, no reply ever comes and the declaration is
   * not answered. The wait ends at the verdict with a transport error, so the caller's loop re-picks another voter. */
  body=xchg;mode=SILENT;start(&w[0],0);pthread_join(w[0].t,NULL);
  assert(xrc!=0&&DECLARES==1&&g_client.node_mute[0]&&g_client.node_down_until_ms[0]>monotonic_ms()+EFS_NODE_DOWN_MS-1000);
  finish(&w[0],0);
 }else if(!strcmp(which,"ticket_slow")){
  /* The same exchange against a slow live member: the declaration is answered, so the wait is left alone and the reply read. */
  body=xchg;mode=ANSWER;gated=1;start(&w[0],0);
  sem_wait(&entered);sem_post(&go);
  assert(!__atomic_load_n(&w[0].done,__ATOMIC_SEQ_CST));
  assert(write(w[0].sv[1],"r",1)==1);pthread_join(w[0].t,NULL);
  assert(xrc==0&&!g_client.node_down_until_ms[0]&&!g_client.node_mute[0]&&!g_client.conn_wait[0][0]);
  finish(&w[0],0);
 }else if(!strcmp(which,"halted")){
  /* The halted member: the peer sends nothing and its declaration is never answered. The waiter marks it down and
   * its own conn is shut down, so the receive that follows fails (EOF) instead of waiting out the transport timeout. */
  mode=SILENT;start(&w[0],0);pthread_join(w[0].t,NULL);
  assert(DECLARES==1&&g_client.node_mute[0]&&g_client.node_down_until_ms[0]>monotonic_ms()+EFS_NODE_DOWN_MS-1000&&g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS);
  assert(recv(w[0].sv[0],&x,1,MSG_DONTWAIT)==0);                 /* shut down: the transport error of the retry path */
  finish(&w[0],0);
 }else if(!strcmp(which,"slow")){
  /* A slow but live member: its declaration is answered, the original reply comes later. Not cut, and it completes. */
  mode=ANSWER;gated=1;start(&w[0],0);
  sem_wait(&entered);sem_post(&go);                              /* the exchange ran and was answered */
  assert(!__atomic_load_n(&w[0].done,__ATOMIC_SEQ_CST));
  assert(recv(w[0].sv[0],&x,1,MSG_DONTWAIT)<0&&errno==EAGAIN);   /* still open, still waiting */
  assert(write(w[0].sv[1],"r",1)==1);pthread_join(w[0].t,NULL);
  assert(recv(w[0].sv[0],&x,1,0)==1&&x=='r'&&!g_client.node_down_until_ms[0]&&!g_client.node_mute[0]&&!g_client.conn_wait[0][0]);
  finish(&w[0],0);
 }else if(!strcmp(which,"two")){
  /* Two waiters on one node, the exchange held open: one exchange runs (the other keeps waiting for its verdict),
   * both get the verdict and both conns are shut down. */
  mode=SILENT;gated=1;start(&w[0],0);start(&w[1],1);
  sem_wait(&entered);sem_post(&go);
  pthread_join(w[0].t,NULL);pthread_join(w[1].t,NULL);
  assert(DECLARES==1&&g_client.node_mute[0]&&g_client.node_down_until_ms[0]>0);
  assert(recv(w[0].sv[0],&x,1,MSG_DONTWAIT)==0&&recv(w[1].sv[0],&x,1,MSG_DONTWAIT)==0);
  finish(&w[0],0);finish(&w[1],1);
 }else if(!strcmp(which,"deadline")){
  /* A real operation deadline 20 s away and a halted member: the verdict ends the wait, not the deadline. */
  mode=SILENT;deadline_abs=monotonic_ms()+20000;start(&w[0],0);pthread_join(w[0].t,NULL);
  assert(monotonic_ms()<deadline_abs-10000&&DECLARES==1&&g_client.node_mute[0]&&g_client.node_down_until_ms[0]>0);
  assert(recv(w[0].sv[0],&x,1,MSG_DONTWAIT)==0);finish(&w[0],0);
 }else if(!strcmp(which,"race")){
  /* Two waiters, the exchange held open. The runner's reply becomes readable before the verdict: it is not shut down,
   * reads its reply and keeps its pool slot on release. The other is cut and its conn never returns to the pool. */
  mode=SILENT;gated=1;start(&w[0],0);start(&w[1],1);
  sem_wait(&entered);                                            /* the runner is inside the exchange */
  int ri=pthread_equal(runner,w[0].t)?0:1,oi=1-ri;
  assert(write(w[ri].sv[1],"r",1)==1);sem_post(&go);
  pthread_join(w[0].t,NULL);pthread_join(w[1].t,NULL);
  assert(DECLARES==1&&g_client.node_down_until_ms[0]>0);
  assert(recv(w[ri].sv[0],&x,1,0)==1&&x=='r'&&recv(w[ri].sv[0],&x,1,MSG_DONTWAIT)<0&&errno==EAGAIN&&g_client.conn_wait[0][ri]==0);
  assert(recv(w[oi].sv[0],&x,1,MSG_DONTWAIT)==0&&g_client.conn_wait[0][oi]==CONN_WAIT_CUT);
  efs_client_conn_release(3,w[ri].c);assert(forgotten==1&&g_client.conn[0][ri]==w[ri].c&&!g_client.conn_busy[0][ri]&&!destroyed);
  efs_client_conn_release(3,w[oi].c);assert(!g_client.conn[0][oi]&&!g_client.conn_busy[0][oi]&&destroyed==1&&destroyed_conn==w[oi].c&&g_client.conn_wait[0][oi]==0);
  finish(&w[0],0);finish(&w[1],1);
 }else{
  /* A live member that answers every declaration but never sends the reply, no operation deadline: the wait ends
   * at the conn's recv bound with the conn shut down, no cut verdict, the member not marked down. */
  mode=ANSWER;start(&w[0],0);pthread_join(w[0].t,NULL);
  assert(recv(w[0].sv[0],&x,1,MSG_DONTWAIT)==0&&!g_client.node_down_until_ms[0]&&!g_client.node_mute[0]);
  assert(g_client.conn_wait[0][0]==CONN_WAIT_CUT);               /* shut down at the bound: release would destroy it */
  finish(&w[0],0);
 }
 puts("client waiter cut: scenario PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-node-waiter-cut-') as d:
 x=build(d,code)
 q=subprocess.run(wrap()+[x,case],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=90)
 print(q.stdout,end='');err=q.stderr
 assert q.returncode==0,(q.returncode,err)
cutl=[l for l in err.splitlines() if l.startswith('node-waiter-cut:')]
want={'rdma':['conns=1 '],'drop_one':[],'dial_marks':[],'dial_all_threads':[],'dial_refused':[],'dial_late':[],'dial_deadline':[],'dial_cut':['conns=1 dials=1 '],'dial_marked':[],'dial_first':[],'dial_answered':['conns=1 dials=1 '],'dial_answered_silent':['conns=1 dials=1 '],'dial_cuts_waits':[],'dial_closed':[],'dial_closed_two':[],'dial_closed_wait':[],'dial_closed_helper_held':[],'dial_closed_says':[],'dial_closed_once':[],'dial_closed_ends':[],'dial_closed_reset':[],'dial_closed_held':[],'dial_closed_dies':[],'dial_closed_silent':[],'full_flush':[],'dial_kept':[],'dial_only':[],'dial_back':[],'dial_view':[],'ticket_halted':['conns=1 '],'ticket_slow':[],'halted':['conns=1 '],'two':['conns=2 '],'deadline':['conns=1 '],'race':['conns=1 '],'slow':[],'noreply':[],'answers_dial':[],'answers_exchange':['conns=1 '],'answers_probe':[]}[case]   # a live member's request is never cut
assert case!='dial_answered_silent' or 'did not answer the protocol' not in err,err
assert len(cutl)==len(want) and all('node=3 '+w in l for l,w in zip(cutl,want)),cutl
# one line per mark a dial made, with the dials it ended
marked=[l for l in err.splitlines() if l.startswith('node-dial-silent:')]
ended={'dial_marks':[(0,0)],'dial_all_threads':[(0,0)],'dial_first':[(1,0)],'dial_cuts_waits':[(0,1)],'dial_closed_silent':[(0,0)],'answers_dial':[(0,0)]}.get(case,[])
if case.startswith('dial_closed'):
 # one line when the state begins, one when it ends
 full=[l.split(':')[0]+l.split('node=')[1][:1] for l in err.splitlines() if l.startswith('node-full')]
 assert full=={'dial_closed':['node-full3'],'dial_closed_wait':['node-full3','node-full-ended3'],'dial_closed_helper_held':['node-full3'],'dial_closed_says':['node-full3','node-full3'],'dial_closed_once':['node-full3','node-full-ended3'],'dial_closed_two':['node-full3','node-full4'],'dial_closed_ends':['node-full3','node-full-ended3','node-full3'],'dial_closed_reset':['node-full3'],
  'dial_closed_held':['node-full3','node-full-ended3'],'dial_closed_dies':['node-full3','node-full-ended3'],'dial_closed_silent':['node-full3']}[case],full
assert marked==['node-dial-silent: node=3 marked down, other dials ended=%d waits ended=%d'%n for n in ended],marked
