#!/usr/bin/env python3
"""K106 (b): a down mark ends only when the peer answers the protocol declaration.

A stopped process's kernel still accepts TCP, so the old reprobe (a bare connect)
cleared the mark and every PUT placed on the halted member paid the declaration
wait again. Production node_exchange/efs_client_node_reprobe/node_probe_run,
with a peer that accepts and never answers; a caller never waits on a peer last seen mute. The probe asks again for as
long as the peer stays silent, so the mark does not run out; it ends on an answer, a refusal, or when a reply cleared the
mark. A reply queued at the bound is no silence; a connect that runs out its own bound is silence only for a peer already
marked mute (its listen backlog is full). Also: shutdown must cut a running probe short and wait for it before the
connection locks are destroyed.
Scenario short_read (K387, red until fixed): production read_reprobe_down of src/client/read.c, a member marked mute
that would answer. A read short of two fragments must probe it before failing, not only start the background probe.
Scenario wait_answer (K387, red until written): efs_client_nodes_wait_answer in the production node_cache.c. Until the
function exists a stand-in returns 0 at once, which is today's behaviour."""
from pathlib import Path
import os,shlex,subprocess,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import sanitize_env
root=Path(__file__).resolve().parents[1];s=(root/'src/client/node_cache.c').read_text()
a=s.find('enum { NODE_EX_FAILED')
if a<0:a=s.index('int efs_client_node_reprobe(') # the pre-K106 source: runs, then fails on its assertions
full=''
if 'static int node_full_unheld_locked(' in s: # K387: only the helper asks it; the exported caller of it is left out
 u=s.index('static int node_full_unheld_locked(');full='static int pool_size(void){return (int)(sizeof g_client.conn[0]/sizeof g_client.conn[0][0]);}\n'+s[u:s.index('\n}\n',u)+3]
 s=s[:u]+s[s.index('\n}\n',s.index('int efs_client_node_full_unheld('))+3:]
b=s.index('struct efs_conn *efs_client_conn_get(')
probe=s[a:b]
if 'int efs_client_nodes_wait_answer(' in s: # K387: the helper and what it drops
 h=s.index('static void op_silent_drop(');probe+=full+s[h:s.index('\n}\n',s.index('int efs_client_nodes_wait_answer('))+3]
r=(root/'src/client/read.c').read_text();k=r.index('static int read_reprobe_down(');short_read=r[k:r.index('\n}\n',k)+3]
ci=s.index('static void cv_init_monotonic(');cvinit='#ifdef __APPLE__ /* no condition clock there: unit tests only */\n#define pthread_condattr_setclock(a,b) 0\n#endif\n'+s[ci:s.index('\n}',ci)+3] # conn_cv as the product builds it
code=r'''
#define member_declared(idx, rc) ((void)(idx), (void)(rc))
#include "client_internal.h"
#include "efs/network.h"
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
struct efs_client g_client;
#define EFS_NODE_DOWN_MS 30000
enum{MUTE,ANSWER,BLOCK,REFUSE,CUT,FULL,EARLY,LATE};static _Atomic int mode,declares,connects; /* _Atomic: a case changes them under a live probe */static __thread uint64_t caller_dl;static int cancel_at_declare;static int64_t declare_costs;int cancelled;
#define DECLARES ((int)declares)
/* MUTE and FULL repeat `left` times, then the peer turns into `then`; left==0: for ever. */
static _Atomic int left,then,unheld,clear_at;static __thread int bound_hit;static _Atomic int64_t advance;
static void turn(void){if(left&&!--left)mode=then;}
static int64_t monotonic_ms(void);
static int peer[2];
int efs_connect_tcp(const char *h,uint16_t p){assert(!strcmp(h,"10.0.0.2")&&p==1234);connects++;
 if(mode==REFUSE){errno=ECONNREFUSED;return -1;}
 if(mode==EARLY){errno=ETIMEDOUT;return -1;}                    /* timed out without running a bound out */
 if(mode==FULL){advance+=EFS_CONNECT_TIMEOUT_SEC*1000;turn();errno=ETIMEDOUT;return -1;}
 assert(!socketpair(AF_UNIX,SOCK_STREAM,0,peer));return peer[0];}
int efs_set_recv_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
int efs_set_send_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
struct efs_conn *efs_conn_wrap_tcp(int fd,int server){(void)server;return (struct efs_conn *)(intptr_t)(fd+1);}
void efs_conn_destroy(struct efs_conn *c){close((int)(intptr_t)c-1);close(peer[1]);}
/* MUTE: accepted, the whole bound ran out unanswered; LATE: the same with the reply already queued; CUT: accepted and
 * cut at once (a reset), bound not reached; BLOCK: still waiting until the descriptor is shut down */
int efs_net_remaining_ms(int cap){if(bound_hit){bound_hit=0;return 0;}return cap;}
int efs_conn_declare(struct efs_conn *c){
 int n=++declares,m=mode;
 if(n>1&&(m==MUTE||m==BLOCK)){pthread_mutex_lock(&g_client.conn_lock[0]);unheld+=g_client.node_down_until_ms[0]<monotonic_ms()+EFS_NODE_DOWN_MS-1000;
  if(n==clear_at)g_client.node_down_until_ms[0]=0; /* a reply on an old connection cleared the mark */
  pthread_mutex_unlock(&g_client.conn_lock[0]);}
 if(n==cancel_at_declare)__atomic_store_n(&cancelled,1,__ATOMIC_SEQ_CST);
 advance+=declare_costs;
 if(m==ANSWER)return EFS_OK;
 if(m==LATE){assert(write(peer[1],"r",1)==1);bound_hit=1;return EFS_ERR_NET;}
 if(m==MUTE){bound_hit=1;turn();return EFS_ERR_NET;}
 if(m==CUT||m==REFUSE)return EFS_ERR_NET; /* REFUSE: the case changed the mode after the connect */
 char x;return recv((int)(intptr_t)c-1,&x,1,0)<=0?EFS_ERR_NET:EFS_OK;}
uint64_t efs_client_rpc_deadline_ms(void){return caller_dl;}
void efs_client_rpc_set_deadline_ms(uint64_t d){(void)d;}
int node_index_for_id(efs_node_id_t id){(void)id;return 0;}
#define EFS_NODE_PROBE_MS 1000
static void node_probe_maybe_start(int idx, int64_t now);
#define EFS_NODE_ADMISSION_MS 5000
#define EFS_NODE_DOWN_FAILS 4
static int64_t monotonic_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000+advance;}
'''+cvinit+r'''
/* K387: what the slice takes from elsewhere. The wait is outside any scope here; cancel is a flag. */
int efs_wait_cancelled(void){return __atomic_load_n(&cancelled,__ATOMIC_SEQ_CST);}
struct efs_wait_scope *efs_wait_current(void){return 0;}
uint64_t efs_wait_until(struct efs_wait *w,const struct efs_progress *p){(void)w;(void)p;abort();}
uint64_t efs_wait_now_ms(void){return 0;}
int efs_client_rpc_past_deadline(void){return caller_dl&&(uint64_t)monotonic_ms()>=caller_dl;}
static int op_marked;int efs_client_op_silent(efs_node_id_t n){(void)n;return op_marked;}
static efs_node_id_t op_silent[4];static int op_silent_n;
static int node_refused[EFS_MAX_NODES];static uint32_t probe_verdicts[EFS_MAX_NODES];
'''+probe+r'''
int efs_client_node_is_down(efs_node_id_t id){(void)id;return g_client.node_down_until_ms[0]>monotonic_ms();}
'''+short_read+r'''
static void wait_idle(void){for(int i=0;i<5000;i++){pthread_mutex_lock(&g_client.conn_lock[0]);int busy=g_client.node_probe_inflight[0];pthread_mutex_unlock(&g_client.conn_lock[0]);if(!busy)return;usleep(1000);}assert(!"probe did not finish");}
static int64_t mark;
static void down(void){mark=monotonic_ms()+2000;g_client.node_down_until_ms[0]=mark;g_client.node_fail_streak[0]=4;}
static void probe_now(void){pthread_mutex_lock(&g_client.conn_lock[0]);g_client.node_probe_after_ms[0]=0;node_probe_maybe_start(0,10000);pthread_mutex_unlock(&g_client.conn_lock[0]);}
static void peer_is(int m,int times,int after){mode=m;left=times;then=after;declares=connects=unheld=clear_at=0;}
#define HELD() (g_client.node_down_until_ms[0]>=monotonic_ms()+EFS_NODE_DOWN_MS-1000)
int main(int argc,char **argv){
 for(int i=0;i<EFS_MAX_NODES;i++){pthread_mutex_init(&g_client.conn_lock[i],NULL);cv_init_monotonic(&g_client.conn_cv[i]);g_client.node_probe_fd[i]=-1;}
 strcpy(g_client.nodes[0].addr,"10.0.0.2");g_client.nodes[0].port=1234;
 if(argc>1&&!strcmp(argv[1],"short_read")){
  const efs_node_id_t nodes[EFS_NUM_FRAGMENTS]={3,0,0};
  peer_is(ANSWER,0,0);g_client.node_mute[0]=0;down();assert(read_reprobe_down(nodes)==1&&DECLARES==1); /* not mute: as today */
  peer_is(ANSWER,0,0);g_client.node_mute[0]=1;down();
  assert(read_reprobe_down(nodes)==1&&"a short read probes a member marked mute before it fails");
  puts("client node probe: short read PASS");return 0;
 }
 if(argc>1&&!strcmp(argv[1],"wait_answer")){
  const efs_node_id_t nodes[1]={3};static struct efs_wait w;
  /* silent twice, then it answers: 1, and the mark is gone */
  peer_is(MUTE,2,ANSWER);g_client.node_mute[0]=1;down();g_client.node_probe_after_ms[0]=0;
  int rc=efs_client_nodes_wait_answer(nodes,1,&w);
  assert(rc==1&&!g_client.node_down_until_ms[0]&&"waits for a silent member until it answers");
  wait_idle();
  /* silent, then refused (killed): 0 within two probe periods */
  peer_is(MUTE,1,REFUSE);g_client.node_mute[0]=1;down();g_client.node_probe_after_ms[0]=0;
  int64_t from=monotonic_ms();rc=efs_client_nodes_wait_answer(nodes,1,&w);
  assert(rc==0&&connects>=2&&monotonic_ms()-from<2*EFS_NODE_PROBE_MS&&"a member that refuses is not waited for");
  wait_idle();node_refused[0]=0;
  /* a read (w NULL) waits one verdict of a member that stays silent, not the budget */
  peer_is(MUTE,0,0);g_client.node_mute[0]=1;down();g_client.node_probe_after_ms[0]=0;
  from=monotonic_ms();rc=efs_client_nodes_wait_answer(nodes,1,0);
  assert(rc==0&&DECLARES>=1&&monotonic_ms()-from<EFS_NODE_PROBE_MS&&__atomic_load_n(&g_client.node_mute[0],__ATOMIC_SEQ_CST)&&"a read waits one verdict");
  peer_is(REFUSE,0,0);wait_idle();node_refused[0]=0; /* a real silent verdict clears it */
  /* a put's wait ends at its deadline: each declaration costs 5 s of the fake clock */
  peer_is(MUTE,0,0);g_client.node_mute[0]=1;down();g_client.node_probe_after_ms[0]=0;declare_costs=5000;
  from=monotonic_ms();caller_dl=(uint64_t)from+20000;rc=efs_client_nodes_wait_answer(nodes,1,&w);
  assert(rc==0&&monotonic_ms()-from>=20000&&__atomic_load_n(&g_client.node_mute[0],__ATOMIC_SEQ_CST)&&"ends with the caller's time");
  peer_is(REFUSE,0,0);wait_idle();node_refused[0]=0;caller_dl=0;declare_costs=0;
  /* the caller is killed while it waits */
  peer_is(MUTE,0,0);g_client.node_mute[0]=1;down();g_client.node_probe_after_ms[0]=0;cancel_at_declare=2;
  rc=efs_client_nodes_wait_answer(nodes,1,&w);
  assert(rc==EFS_ERR_BUSY&&DECLARES>=2&&"a killed caller leaves");
  peer_is(REFUSE,0,0);wait_idle();node_refused[0]=0; /* a real silent verdict clears it */cancel_at_declare=0;cancelled=0;
  /* refused before the wait: nothing to wait for */
  g_client.node_mute[0]=1;down();node_refused[0]=1;from=monotonic_ms();
  assert(efs_client_nodes_wait_answer(nodes,1,&w)==0&&monotonic_ms()-from<50);node_refused[0]=0;
  puts("client node probe: wait answer PASS");return 0;
 }
 /* The halted member: TCP accepted, the declaration unanswered. One probe start asks again and again, holding the mark,
  * until the member answers; the answer ends the mark. */
 peer_is(MUTE,3,ANSWER);down();probe_now();wait_idle();
 assert(DECLARES==4&&!unheld&&!g_client.node_down_until_ms[0]&&!g_client.node_fail_streak[0]&&!g_client.node_mute[0]);
 /* A refusal ends the loop and leaves the held mark to run out. */
 peer_is(MUTE,2,REFUSE);down();probe_now();wait_idle();
 assert(DECLARES==2&&connects==3&&!unheld&&HELD()&&g_client.node_mute[0]&&g_client.node_fail_streak[0]==4);
 /* A reply cleared the mark while the probe asked: the loop ends and marks nothing. */
 peer_is(MUTE,0,0);clear_at=2;down();probe_now();wait_idle();
 assert(DECLARES==2&&!g_client.node_down_until_ms[0]);
 /* A caller never waits on a peer last seen mute: it kicks the probe and learns "still down" without I/O. */
 peer_is(MUTE,1,CUT);down();g_client.node_probe_after_ms[0]=0;
 assert(efs_client_node_reprobe(3)==0&&g_client.node_probe_after_ms[0]!=0);
 wait_idle();assert(DECLARES==2&&HELD());
 assert(efs_client_node_reprobe(3)==0&&DECLARES==2);            /* no second probe inside EFS_NODE_PROBE_MS */
 /* The reply is queued when the bound runs out: this client was late, which says nothing about the member. */
 peer_is(LATE,0,0);g_client.node_mute[0]=0;down();probe_now();wait_idle();
 assert(DECLARES==1&&!g_client.node_mute[0]&&g_client.node_down_until_ms[0]==mark);
 /* A full listen backlog: the connect runs out its own bound. For a member already marked mute that is still silence
  * (the mark is held, the probe goes on) ... */
 peer_is(FULL,3,ANSWER);g_client.node_mute[0]=1;down();probe_now();wait_idle();
 assert(connects==4&&DECLARES==1&&!g_client.node_down_until_ms[0]&&!g_client.node_mute[0]);
 peer_is(FULL,2,REFUSE);g_client.node_mute[0]=1;down();probe_now();wait_idle();
 assert(connects==3&&!DECLARES&&HELD()&&g_client.node_mute[0]);
 /* ... for one never seen mute (a powered-off host) it is nothing, and so is a time-out that ran no bound out. */
 peer_is(FULL,1,REFUSE);g_client.node_mute[0]=0;down();probe_now();wait_idle();
 assert(connects==1&&!g_client.node_mute[0]&&g_client.node_down_until_ms[0]<=mark);
 peer_is(EARLY,0,0);g_client.node_mute[0]=1;down();probe_now();wait_idle();
 assert(connects==1&&g_client.node_down_until_ms[0]==mark);
 /* Under the caller's own shorter deadline the connect time-out is the caller's. */
 peer_is(FULL,1,REFUSE);g_client.node_mute[0]=0;down();caller_dl=(uint64_t)monotonic_ms()+250;
 assert(efs_client_node_reprobe(3)==0&&connects==1&&!g_client.node_mute[0]&&g_client.node_down_until_ms[0]==mark);
 /* ... also for a marked mute one; and a mute member that is not marked (a waiter's exchange) is not held by it. */
 peer_is(FULL,0,0);g_client.node_mute[0]=1;down();
 assert(node_exchange("10.0.0.2",1234,0,0)==NODE_EX_FAILED);
 caller_dl=0;g_client.node_down_until_ms[0]=0;
 assert(node_exchange("10.0.0.2",1234,0,0)==NODE_EX_FAILED);
 down();assert(node_exchange("10.0.0.2",1234,0,0)==NODE_EX_SILENT);
 /* A refusal (a restart in progress) is no silence: not mute, and it does not extend the mark; a stale mute is not cleared by it. */
 peer_is(REFUSE,0,0);g_client.node_mute[0]=0;down();probe_now();wait_idle();
 assert(!g_client.node_mute[0]&&!DECLARES&&g_client.node_down_until_ms[0]==mark);
 g_client.node_mute[0]=1;down();probe_now();wait_idle();
 assert(g_client.node_mute[0]&&g_client.node_down_until_ms[0]==mark);
 /* An answer cut short before the bound (a reset) is no silence either: no mute, no re-armed mark. */
 peer_is(CUT,0,0);g_client.node_mute[0]=0;down();probe_now();wait_idle();
 assert(DECLARES==1&&!g_client.node_mute[0]&&g_client.node_down_until_ms[0]==mark&&g_client.node_fail_streak[0]==4);
 /* The caller's own short deadline (spare_reprobe's 250 ms) running out is not the member's silence. */
 peer_is(MUTE,0,0);g_client.node_mute[0]=0;down();caller_dl=(uint64_t)monotonic_ms()+250;
 assert(efs_client_node_reprobe(3)==0&&DECLARES==1&&!g_client.node_mute[0]);
 caller_dl=0;
 /* It stops answering after all: the caller waits the local bound once, then the peer is mute. */
 g_client.node_mute[0]=0;down();
 assert(efs_client_node_reprobe(3)==0&&DECLARES==2&&g_client.node_mute[0]&&g_client.node_down_until_ms[0]==mark);
 g_client.node_mute[0]=0;mode=ANSWER;down();                    /* it answers: the caller ends the mark */
 assert(efs_client_node_reprobe(3)==1&&DECLARES==3&&!g_client.node_down_until_ms[0]&&!g_client.node_fail_streak[0]&&!g_client.node_mute[0]);
 /* The background probe ends the mark of a mute peer that answers again. */
 g_client.node_mute[0]=1;down();probe_now();wait_idle();
 assert(!g_client.node_down_until_ms[0]&&!g_client.node_fail_streak[0]&&!g_client.node_mute[0]);
 /* Shutdown cuts a declaration the probe is blocked in, rounds into its loop, and waits for the probe before the locks go. */
 peer_is(MUTE,2,BLOCK);down();probe_now();
 for(int i=0;i<5000&&DECLARES<3;i++)usleep(1000);
 pthread_mutex_lock(&g_client.conn_lock[0]);assert(DECLARES==3&&!unheld);mark=g_client.node_down_until_ms[0];pthread_mutex_unlock(&g_client.conn_lock[0]);
 @STOP@
 assert(!g_client.node_probe_inflight[0]&&g_client.node_probe_fd[0]==-1);
 assert(g_client.node_down_until_ms[0]==mark&&g_client.node_fail_streak[0]==4); /* a cancelled probe is no verdict */
 for(int i=0;i<EFS_MAX_NODES;i++){pthread_cond_destroy(&g_client.conn_cv[i]);pthread_mutex_destroy(&g_client.conn_lock[i]);}
 puts("client node probe: the declaration must be answered, shutdown waits for the probe PASS");
}
'''
code=code.replace('@STOP@','node_probes_stop();' if 'node_probes_stop' in probe else '')
with tempfile.TemporaryDirectory(prefix='efs-node-probe-exchange-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+sanitize_env.cflags()+['-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run(sanitize_env.wrap()+[str(p.with_suffix(''))]+sys.argv[1:],check=True,timeout=sanitize_env.timeout(10))
