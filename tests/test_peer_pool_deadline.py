#!/usr/bin/env python3
"""Production pool checkout honors the caller budget without borrowing slots; the daemon's stop ends every wait on a
member that answers nothing (K223)."""
from pathlib import Path
import os, shlex, subprocess, tempfile
root=Path(__file__).resolve().parents[1]
efsd=(root/'src/server/efsd.c').read_text()
sd=efsd[efsd.index('static int sd_raft('):efsd.index('static int sd_peers(')]
assert 'server_peer_pool_stop();' in sd and sd.index('server_peer_pool_stop();') < sd.index('server_stop_heartbeat(s)') \
    < sd.index('server_raft_host_stop_checked()'), 'the stop ends peer waits before it joins the threads that wait'
code=r'''
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/telemetry.h"
#include <assert.h>
#include <pthread.h>
#include <errno.h>
#include <time.h>
#include <stdio.h>
#include <stdarg.h>
#ifdef __APPLE__
#define pthread_condattr_setclock(a,c) 0 /* macOS lacks it: both sides use the wall clock here; Linux hosts run the monotonic one */
#undef CLOCK_MONOTONIC
#define CLOCK_MONOTONIC CLOCK_REALTIME
#endif
#include <sys/socket.h>
void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
static int remaining=-1,waits,connects,destroys,live_fd=-1,rdma_on,upgrade_rc=-1;
static struct efs_conn live_conn;
static pthread_cond_t *last_signal;
static int watch_signal(pthread_cond_t *cv){last_signal=cv;return 0;}
int efs_net_remaining_ms(int cap){return remaining<0?cap:remaining<cap?remaining:cap;}
static __thread uint64_t dl,connect_dl,declare_dl; /* per thread, like the product's: dials run on several threads */
uint64_t efs_net_deadline_ms(void){return dl;}
void efs_net_set_deadline_ms(uint64_t d){dl=d;}
/* K223: with real_wait the caller sleeps on the pool's own condition variable. */
static int real_wait,waiting,timed_out;
static pthread_mutex_t wait_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t wait_cv=PTHREAD_COND_INITIALIZER;
static int controlled_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *end){
 if(real_wait){static __thread int counted;
  if(!counted){counted=1;pthread_mutex_lock(&wait_mu);waiting++;pthread_cond_signal(&wait_cv);pthread_mutex_unlock(&wait_mu);}
  int rc=pthread_cond_timedwait(cv,mu,end);if(rc==ETIMEDOUT)__atomic_add_fetch(&timed_out,1,__ATOMIC_SEQ_CST);return rc;}
 struct timespec now;clock_gettime(CLOCK_MONOTONIC,&now);
 long long delta=(end->tv_sec-now.tv_sec)*1000000000LL+end->tv_nsec-now.tv_nsec;
 assert(delta>0 && delta<=(remaining<0?5000:remaining)*1000000LL);
 assert(delta>=(remaining<0?4990:2)*1000000LL);waits++;return ETIMEDOUT;}
#define pthread_cond_timedwait controlled_wait
/* K223: no sockets: a shut fd is recorded, and a parked handshake waits for its own. */
static int test_shutdown(int fd,int how);
#define shutdown test_shutdown
/* K387: pause checkout A just before it takes the peer lock. */
static __thread uint64_t fake_ms;
static __thread pthread_mutex_t *pause_at;
static int paused, resume_checkout;
static int pool_clock(clockid_t id, struct timespec *ts){
 if(id!=CLOCK_MONOTONIC || !fake_ms)return clock_gettime(id,ts);
 ts->tv_sec=fake_ms/1000;ts->tv_nsec=(fake_ms%1000)*1000000;return 0;
}
static int pool_lock(pthread_mutex_t *mu){
 if(pause_at==mu){
  pause_at=NULL;
  pthread_mutex_lock(&wait_mu);
  paused=1;pthread_cond_signal(&wait_cv);
  while(!resume_checkout)pthread_cond_wait(&wait_cv,&wait_mu);
  pthread_mutex_unlock(&wait_mu);
  fake_ms=100003;
 }
 return pthread_mutex_lock(mu);
}
#define pthread_cond_signal watch_signal
#define clock_gettime pool_clock
#define pthread_mutex_lock pool_lock
#include "peer_pool.c"
#undef pthread_mutex_lock
#undef clock_gettime
#undef shutdown
#undef pthread_cond_timedwait
#undef pthread_cond_signal
static int stop_in_connect;
int efs_connect_tcp(const char *host,uint16_t port){(void)host;(void)port;__atomic_add_fetch(&connects,1,__ATOMIC_SEQ_CST);connect_dl=dl;
 if(stop_in_connect)server_peer_pool_stop();
 return live_fd;}
int efs_set_recv_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
int efs_set_send_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
static struct efs_conn second_conn;
struct efs_conn *efs_conn_wrap_tcp(int fd,int server){(void)server;if(fd<0)return NULL;
 struct efs_conn *c=fd==1001?&second_conn:&live_conn;c->fd=fd;return c;}
void efs_conn_destroy(struct efs_conn *conn){(void)conn;__atomic_add_fetch(&destroys,1,__ATOMIC_SEQ_CST);} /* two dials end at once */
int efs_conn_peer_closed(const struct efs_conn *conn){(void)conn;return 0;}
int efs_conn_fd_matches(const struct efs_conn *conn){return conn->fd!=2003;} /* 2003: the number was reused */
int efs_rdma_available(void){return rdma_on;}
int efs_rdma_client_upgrade(struct efs_conn *conn){(void)conn;return upgrade_rc;}
static int test_cut,cut_in_declare,declare_rc,declares,park_declare,stop_in_declare;
static pthread_mutex_t shut_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t shut_cv=PTHREAD_COND_INITIALIZER;
static int shut[16],shuts,parked;
static int was_shut(int fd){for(int i=0;i<shuts;i++)if(shut[i]==fd)return 1;return 0;}
static int test_shutdown(int fd,int how){assert(how==SHUT_RDWR);pthread_mutex_lock(&shut_mu);assert(shuts<16);
 shut[shuts++]=fd;pthread_cond_broadcast(&shut_cv);pthread_mutex_unlock(&shut_mu);return 0;}
int efs_conn_declare_server(struct efs_conn *c){__atomic_add_fetch(&declares,1,__ATOMIC_SEQ_CST);declare_dl=dl;if(cut_in_declare)test_cut=1;
 if(stop_in_declare){server_peer_pool_stop();return 0;} /* the reply arrived just before the stop */
 if(!park_declare)return declare_rc;
 pthread_mutex_lock(&shut_mu);parked++;pthread_cond_broadcast(&shut_cv);
 while(!was_shut(c->fd))pthread_cond_wait(&shut_cv,&shut_mu);
 pthread_mutex_unlock(&shut_mu);return -1;}
int efs_rdma_transport(void){return EFS_TRANSPORT_AUTO;}
static int armed_fd,arms,disarms,arm_refuses;
static int test_arm(int fd,void *ctx){assert(ctx==&armed_fd);armed_fd=fd;arms++;if(arm_refuses)test_cut=1;return arm_refuses;}
static void test_disarm(void *ctx){assert(ctx==&armed_fd);disarms++;}
static void *pooled_dial(void *arg){(void)arg;return server_peer_conn_get("127.0.0.1",17432);}
static void *private_dial(void *arg){(void)arg;return server_peer_conn_new("127.0.0.1",17432);}
static void wait_parked(int n){pthread_mutex_lock(&shut_mu);while(parked<n)pthread_cond_wait(&shut_cv,&shut_mu);
 pthread_mutex_unlock(&shut_mu);}
static void stop_ends_peer_waits(struct peer_slot *p){
 for(int i=0;i<EFS_PEER_CONNS_PER_NODE;i++){p->conn[i]=NULL;p->busy[i]=0;}
 p->fail_streak=0;p->down_until_ms=0;remaining=-1;rdma_on=0;declare_rc=0;cut_in_declare=0;arm_refuses=0;
 /* A pooled and a private dial wait in the hello of a member that answers nothing; slot 5 is in an exchange and
  * slot 6 idle. The stop shuts the two handshakes and the exchange, not the idle connection. */
 static struct efs_conn exchange,idle,stale;exchange.fd=2001;idle.fd=2002;stale.fd=2003;
 p->conn[5]=&exchange;p->busy[5]=1;p->conn[6]=&idle;p->conn[7]=&stale;p->busy[7]=1;
 pthread_t a,b;void *ra=&live_conn,*rb=&live_conn;park_declare=1;
 live_fd=1000;assert(!pthread_create(&a,NULL,pooled_dial,NULL));wait_parked(1);
 live_fd=1001;assert(!pthread_create(&b,NULL,private_dial,NULL));wait_parked(2);
 server_peer_pool_stop();
 assert(!pthread_join(a,&ra) && !pthread_join(b,&rb) && !ra && !rb);
 assert(shuts==3 && was_shut(1000) && was_shut(1001) && was_shut(2001) && !was_shut(2002) && !was_shut(2003));
 assert(!g_dials && !p->busy[0] && !p->conn[0]);
 /* Afterwards no handshake and no checkout starts, an idle connection included. */
 park_declare=0;live_fd=1000;p->fail_streak=0;p->down_until_ms=0;
 int d=declares,n=connects,w=arms;const struct server_peer_arm ar={test_arm,test_disarm,&armed_fd,&test_cut};
 assert(!server_peer_conn_new("127.0.0.1",17432) && !server_peer_conn_new_armed("127.0.0.1",17432,&ar));
 assert(declares==d && connects==n && arms==w && !g_dials);
 assert(!server_peer_conn_get("127.0.0.1",17432) && connects==n && !p->busy[6]);
 /* A new pool (server_peer_pool_init) dials again. */
 p->conn[5]=NULL;p->conn[6]=NULL;p->conn[7]=NULL;server_peer_pool_shutdown();server_peer_pool_init();
 p=peer_slot_for("127.0.0.1",17432);assert(p && server_peer_conn_get("127.0.0.1",17432)==&live_conn && declares==d+1);
 server_peer_conn_drop("127.0.0.1",17432,&live_conn);
 /* A hello answered while the stop runs: the connection is not handed out into a slot the stop already passed. */
 stop_in_declare=1;int gone=destroys;
 assert(!server_peer_conn_get("127.0.0.1",17432) && destroys==gone+1 && !p->busy[0] && !p->conn[0] && !g_dials);
 /* A stop that lands inside connect(): peer_dial_begin refuses the handshake. This passes without the check before
  * connect() (connects==n above is that check's red assertion); it is the only case that reaches the refusal. */
 server_peer_pool_shutdown();server_peer_pool_init();stop_in_declare=0;stop_in_connect=1;d=declares;
 assert(!server_peer_conn_new("127.0.0.1",17432) && declares==d && !g_dials);stop_in_connect=0;
 /* Three callers wait for a slot of one busy class: the stop wakes each of them, none waits out its bound. */
 server_peer_pool_shutdown();server_peer_pool_init();p=peer_slot_for("127.0.0.1",17432);assert(p);
 for(int i=0;i<EFS_PEER_DATA_CONNS;i++)p->busy[i]=1;
 pthread_t t[3];void *r[3];remaining=-1;real_wait=1;
 for(int i=0;i<3;i++)assert(!pthread_create(&t[i],NULL,pooled_dial,NULL));
 pthread_mutex_lock(&wait_mu);while(waiting<3)pthread_cond_wait(&wait_cv,&wait_mu);pthread_mutex_unlock(&wait_mu);
 server_peer_pool_stop();
 for(int i=0;i<3;i++)assert(!pthread_join(t[i],&r[i]) && !r[i]);
 assert(!timed_out);real_wait=0;
 puts("peer pool: the daemon's stop shuts parked handshakes and checked-out connections and refuses new ones (K223) PASS");
}
static void *delayed_checkout(void *arg){
 pause_at=arg;fake_ms=100000;
 return server_peer_conn_get("127.0.0.1",17433);
}
static void idle_scan_order(void){
 const char *host="127.0.0.1";
 struct peer_slot *p=peer_slot_for(host,17433);assert(p);
 struct efs_conn fresh={0},old={0},busy={0},boundary={0};
 pthread_t a;void *got;
 int before=destroys,saved_fd=live_fd;
 live_fd=-1; /* Refuse refill so a destroyed link cannot be replaced. */
 p->conn[0]=&fresh;p->busy[0]=1;p->reaped_ms=99002;
 assert(!pthread_create(&a,NULL,delayed_checkout,&p->lock));
 pthread_mutex_lock(&wait_mu);
 while(!paused)pthread_cond_wait(&wait_cv,&wait_mu);
 /* B completes a frame and returns its slot while A is delayed. */
 fresh.last_ok_ms=100001;fake_ms=100002;
 server_peer_conn_release(host,17433,&fresh);
 assert(p->reaped_ms==100002 && !p->busy[0] && destroys==before);
 resume_checkout=1;pthread_cond_signal(&wait_cv);pthread_mutex_unlock(&wait_mu);
 assert(!pthread_join(a,&got));
 fprintf(stderr,"K387 delayed checkout: destroys=%d scan=%llu retained=%d\n",
         destroys-before,(unsigned long long)p->reaped_ms,got==&fresh);
 assert(got==&fresh && p->reaped_ms==100002 && destroys==before);
 /* Both unsigned differences would wrap with A's stale timestamp. */
 old.last_ok_ms=busy.last_ok_ms=71001;boundary.last_ok_ms=71002;
 p->conn[1]=&old;p->conn[2]=&busy;p->busy[2]=1;p->conn[3]=&boundary;
 fake_ms=101001;server_peer_conn_release(host,17433,&fresh);
 assert(p->reaped_ms==100002 && p->conn[1]==&old && destroys==before);
 fake_ms=101002;assert(server_peer_conn_get(host,17433)==&fresh);
 assert(p->reaped_ms==101002 && !p->conn[1] && destroys==before+1);
 assert(p->busy[2] && p->conn[2]==&busy && p->conn[3]==&boundary);
 server_peer_conn_release(host,17433,&fresh);
 server_peer_conn_release(host,17433,&busy);
 p->conn[2]=p->conn[3]=NULL;
 p->reaped_ms=0;fake_ms=101003;
 assert(server_peer_conn_get(host,17433)==&fresh && p->reaped_ms==101003);
 server_peer_conn_release(host,17433,&fresh);
 p->conn[0]=NULL;fake_ms=0;live_fd=saved_fd;
}
int main(void){struct efs_conn owners[EFS_PEER_CONNS_PER_NODE];
 struct peer_slot *p=peer_slot_for("127.0.0.1",17432);assert(p);
 for(int i=0;i<EFS_PEER_CONNS_PER_NODE;i++){p->conn[i]=&owners[i];p->busy[i]=1;}
 remaining=12;assert(!server_peer_conn_get("127.0.0.1",17432) && waits==1 && !connects);
 remaining=-1;assert(!server_peer_conn_get("127.0.0.1",17432) && waits==2 && !connects);
 remaining=0;assert(!server_peer_conn_get("127.0.0.1",17432) && waits==2);
 p->busy[0]=0;assert(!server_peer_conn_get("127.0.0.1",17432) && !p->busy[0]);
 remaining=12;assert(server_peer_conn_get("127.0.0.1",17432)==&owners[0] && p->busy[0]);
 server_peer_conn_release("127.0.0.1",17432,&owners[0]);assert(!p->busy[0]);
 for(int i=1;i<EFS_PEER_CONNS_PER_NODE;i++)assert(p->busy[i] && p->conn[i]==&owners[i]);
 /* All ordinary slots can remain owned while two isolated reads progress. */
 assert(last_signal==&p->cv[PEER_DATA]);p->busy[0]=1;
 p->busy[EFS_PEER_DATA_CONNS]=0;
 struct efs_conn *read=server_peer_read_conn_get("127.0.0.1",17432);
 assert(read==&owners[EFS_PEER_DATA_CONNS] && p->busy[EFS_PEER_DATA_CONNS]);
 server_peer_conn_release("127.0.0.1",17432,read);
 assert(last_signal==&p->cv[PEER_READ] && !p->busy[EFS_PEER_DATA_CONNS]);
 int before=waits;assert(!server_peer_conn_get("127.0.0.1",17432) && waits==before+1);
 read=server_peer_read_conn_get("127.0.0.1",17432);assert(read==&owners[EFS_PEER_DATA_CONNS]);
 p->busy[EFS_PEER_DATA_CONNS+1]=0;
 assert(server_peer_read_conn_get("127.0.0.1",17432)==&owners[EFS_PEER_DATA_CONNS+1]);
 before=waits;assert(!server_peer_read_conn_get("127.0.0.1",17432) && waits==before+1);
 remaining=0;assert(!server_peer_read_conn_get("127.0.0.1",17432) && waits==before+1);
 remaining=12;server_peer_conn_drop("127.0.0.1",17432,read);
 assert(destroys==1 && !p->conn[EFS_PEER_DATA_CONNS] && !p->busy[EFS_PEER_DATA_CONNS] && last_signal==&p->cv[PEER_READ]);
 assert(!server_peer_read_conn_get("127.0.0.1",17432) && connects==1 && !p->busy[EFS_PEER_DATA_CONNS]);
 for(int i=0;i<EFS_PEER_DATA_CONNS;i++)assert(p->busy[i] && p->conn[i]==&owners[i]);
 /* DQ: forwarded STATUS has its own slots. With every STATUS and data slot
  * held (each STATUS waiting on a leader that needs a session proof), the
  * leaf proof still checks out; STATUS never takes a proof slot. */
 int st=EFS_PEER_DATA_CONNS+EFS_PEER_READ_CONNS;
 assert(EFS_PEER_CONNS_PER_NODE==st+EFS_PEER_STATUS_CONNS);
 p->conn[EFS_PEER_DATA_CONNS]=&owners[EFS_PEER_DATA_CONNS];p->busy[EFS_PEER_DATA_CONNS+1]=0;
 for(int i=0;i<EFS_PEER_STATUS_CONNS;i++){p->busy[st+i]=0;
  assert(server_peer_status_conn_get("127.0.0.1",17432)==&owners[st+i]);}
 before=waits;assert(!server_peer_status_conn_get("127.0.0.1",17432) && waits==before+1);
 assert(!p->busy[EFS_PEER_DATA_CONNS] && !p->busy[EFS_PEER_DATA_CONNS+1]);
 struct efs_conn *proof=server_peer_read_conn_get("127.0.0.1",17432);
 assert(proof==&owners[EFS_PEER_DATA_CONNS]);
 server_peer_conn_release("127.0.0.1",17432,&owners[st]);
 assert(last_signal==&p->cv[PEER_STATUS] && !p->busy[st] && p->busy[EFS_PEER_DATA_CONNS]);
 server_peer_conn_release("127.0.0.1",17432,proof);assert(last_signal==&p->cv[PEER_READ]);
 p->busy[EFS_PEER_DATA_CONNS]=p->busy[EFS_PEER_DATA_CONNS+1]=1;
 before=waits;assert(server_peer_status_conn_get("127.0.0.1",17432)==&owners[st] && waits==before);
 before=waits;assert(!server_peer_read_conn_get("127.0.0.1",17432) && waits==before+1);
 p->busy[EFS_PEER_DATA_CONNS]=0;p->conn[EFS_PEER_DATA_CONNS]=NULL;
 /* A peer in its connect cooldown is refused without a connect until the
  * heartbeat reaches it; server_peer_note_up then ends the cooldown. */
 p->fail_streak=EFS_PEER_DOWN_FAILS;p->down_until_ms=peer_now_ms()+EFS_PEER_DOWN_MS;
 before=connects;assert(!server_peer_read_conn_get("127.0.0.1",17432) && connects==before);
 server_peer_note_up("127.0.0.1",17433);assert(p->down_until_ms);  /* other peer, no slot made */
 for(int i=0;i<EFS_MAX_NODES;i++)assert(!(g_peers[i].in_use && g_peers[i].port==17433));
 server_peer_note_up("127.0.0.1",17432);assert(!p->down_until_ms && !p->fail_streak);
 assert(!server_peer_read_conn_get("127.0.0.1",17432) && connects==before+1);
 /* K94: a pooled setup runs on the connect bound, not on what is left of
  * the caller's budget, and the caller's deadline is restored after it. */
 p->fail_streak=0;p->down_until_ms=0;dl=7;before=connects;assert(!server_peer_read_conn_get("127.0.0.1",17432) && connects==before+1);
 assert(connect_dl+100>=peer_now_ms()+EFS_CONNECT_TIMEOUT_SEC*1000 && dl==7);
 /* K106: a dial whose caller set no deadline ends its whole setup, connect and hello, at the connect bound: a member out
  * of descriptors completes TCP and never answers the hello. */
 dl=0;assert(!server_peer_read_conn_get("127.0.0.1",17432) && connects==before+2);
 assert(connect_dl && connect_dl+100>=peer_now_ms()+EFS_CONNECT_TIMEOUT_SEC*1000 && connect_dl<=peer_now_ms()+EFS_CONNECT_TIMEOUT_SEC*1000 && !dl);
 dl=peer_now_ms()+10000;uint64_t longer=dl;  /* a longer caller budget is never shortened */
 assert(!server_peer_read_conn_get("127.0.0.1",17432) && connects==before+3 && connect_dl==longer && dl==longer);dl=0;
 /* The private dials (heartbeat, Raft sender, join, fence) and the pooled one: the hello runs under the bound, a
  * caller's shorter deadline is kept, a longer one is not cut, and the caller's scope is restored. */
 live_fd=1000;declare_rc=-1;rdma_on=0;
 dl=0;declare_dl=0;assert(!server_peer_conn_new("127.0.0.1",17432) && !dl);
 assert(declare_dl && declare_dl+100>=peer_now_ms()+EFS_CONNECT_TIMEOUT_SEC*1000 && declare_dl<=peer_now_ms()+EFS_CONNECT_TIMEOUT_SEC*1000);
 dl=7;assert(!server_peer_conn_new("127.0.0.1",17432) && declare_dl==7 && dl==7);
 dl=longer;assert(!server_peer_conn_new("127.0.0.1",17432) && declare_dl==longer && dl==longer);dl=0;
 p->fail_streak=0;p->down_until_ms=0;p->busy[0]=0;p->conn[0]=NULL;declare_dl=0;
 assert(!server_peer_conn_get("127.0.0.1",17432) && declare_dl && declare_dl<=peer_now_ms()+EFS_CONNECT_TIMEOUT_SEC*1000 && !dl);
 p->fail_streak=0;p->down_until_ms=0;declare_rc=0;live_fd=-1;
 /* K100: in auto mode only an upgrade that failed before its request went
  * out (or that the peer refused) stays TCP; one that broke after the send
  * may have left the peer on RDMA, so the connection is destroyed. */
 live_fd=3;rdma_on=1;upgrade_rc=-1;before=destroys;
 assert(server_peer_conn_new("127.0.0.1",17432)==&live_conn && destroys==before);
 upgrade_rc=EFS_RDMA_UPGRADE_BROKEN;
 assert(!server_peer_conn_new("127.0.0.1",17432) && destroys==before+1);
 /* K205: a checkout that dials arms the handshake with the caller's socket watch and disarms it; a pooled
  * connection is returned unarmed; a refused arm abandons the dial and frees the slot. */
 const struct server_peer_arm ar={test_arm,test_disarm,&armed_fd,&test_cut};
 rdma_on=0;live_fd=1000;p->fail_streak=0;p->down_until_ms=0;p->busy[0]=0;p->conn[0]=NULL;
 assert(server_peer_conn_get_armed("127.0.0.1",17432,&ar)==&live_conn && armed_fd==1000 && arms==1 && disarms==1);
 server_peer_conn_release("127.0.0.1",17432,&live_conn);
 assert(server_peer_conn_get_armed("127.0.0.1",17432,&ar)==&live_conn && arms==1);
 p->conn[0]=NULL;p->busy[0]=0;arm_refuses=1;
 assert(!server_peer_conn_get_armed("127.0.0.1",17432,&ar) && arms==2 && !p->busy[0]);
 /* K205: a dial the caller refused or shut is no failure of the peer, however often it happens. */
 assert(!p->fail_streak && !p->down_until_ms);
 arm_refuses=0;cut_in_declare=1;declare_rc=-1;p->fail_streak=EFS_PEER_DOWN_FAILS-1;
 for(int i=0;i<EFS_PEER_DOWN_FAILS;i++){test_cut=0;assert(!server_peer_conn_get_armed("127.0.0.1",17432,&ar) && !p->busy[0]);}
 assert(p->fail_streak==EFS_PEER_DOWN_FAILS-1 && !p->down_until_ms && disarms==1+EFS_PEER_DOWN_FAILS);
 arm_refuses=1;test_cut=0;assert(!server_peer_conn_get_armed("127.0.0.1",17432,&ar));
 assert(p->fail_streak==EFS_PEER_DOWN_FAILS-1 && !p->down_until_ms);
 /* An armed dial that fails on its own counts, as does one whose caller keeps no cut flag, a dial that never
  * got a socket, and an unarmed one. */
 arm_refuses=0;cut_in_declare=0;test_cut=0;p->fail_streak=0;
 assert(!server_peer_conn_get_armed("127.0.0.1",17432,&ar) && p->fail_streak==1);
 const struct server_peer_arm flagless={test_arm,test_disarm,&armed_fd,NULL};
 assert(!server_peer_conn_get_armed("127.0.0.1",17432,&flagless) && p->fail_streak==2);
 live_fd=-1;assert(!server_peer_conn_get_armed("127.0.0.1",17432,&ar) && p->fail_streak==3 && p->down_until_ms);
 live_fd=1000;p->fail_streak=0;p->down_until_ms=0;
 assert(!server_peer_conn_get("127.0.0.1",17432) && p->fail_streak==1 && !p->busy[0]);
 idle_scan_order();
 stop_ends_peer_waits(p);
 puts("peer pool: auto-mode upgrade broken after its send destroys the connection, an unsent or refused one stays tcp (K100) PASS");
 puts("peer pool: a dial its caller cut or refused does not count toward the down cooldown, every other failed dial does (K205) PASS");
 puts("peer pool: heartbeat ends a connect cooldown without creating slots PASS");
 puts("peer pool: pooled setup on at least the connect bound, a longer caller budget kept, caller deadline restored (K94), a dial without one ends its hello at the bound (K106) PASS");
 puts("peer pool: scoped wait12ms, unchanged unscoped5s, expired refusal, retained slot ownership and live checkout/release, saturated mutation pool, two isolated proof slots, STATUS slots apart from proofs (DQ) and class wakes PASS");}
'''
with tempfile.TemporaryDirectory(prefix='efs-peer-deadline-') as t:
    p=Path(t);(p/'test.c').write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/server'),str(p/'test.c'),'-o',str(p/'test')],check=True)
    subprocess.run([str(p/'test')],check=True,timeout=10)
