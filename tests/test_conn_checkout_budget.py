#!/usr/bin/env python3
"""Production pool checkout includes spurious wakeups and late connects in one budget."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/client/node_cache.c').read_text();a=s.index('struct efs_conn *efs_client_conn_get(');c=s.index('static int node_cut_slot_locked(');q=s.find('static int node_reply_queued(');x=s.index('static void node_full_ended_locked(');f=s[c:s.index('enum { NODE_EX_FAILED')]+s[x:s.index('\n}\n',x)+3]+s[s.index('static int node_full_unheld_locked('):s.index('\n}\n',s.index('static int node_full_unheld_locked('))+3]+(s[q:s.index('\n}',q)+3] if q>=0 else '')+s[a:s.index('\n}',a)+2]
na=s.index('void efs_client_node_note_fail(');note=s[na:s.index('\n}',na)+2]
ci=s.index('static void cv_init_monotonic(');cvinit='#ifdef __APPLE__ /* no condition clock there: unit tests only */\n#define pthread_condattr_setclock(a,b) 0\n#endif\n'+s[ci:s.index('\n}',ci)+3]
# The member-view waits of the same file are not built here: same clock, by source.
assert 'CLOCK_REALTIME' not in s and 'cv_init_monotonic(&g_view.cv);' in s and 'cv_init_monotonic(&g_client.conn_cv[i]);' in s
code=r'''
#include "client_internal.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>
#include <poll.h>
#include <sys/socket.h>
struct efs_client g_client;
static uint64_t deadline;static int64_t advance;static int late,destroyed,wrap_failure,connect_errno,closed;
static struct efs_conn connection;
static int64_t real_ms(void) {struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
static int64_t monotonic_ms(void) {return real_ms()+__atomic_load_n(&advance,__ATOMIC_RELAXED);}
uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
static int node_index_for_id(efs_node_id_t id) {assert(id==1);return 0;}
/* K33 live view: an unknown id waits for the view; id 1 is always known here. */
static int node_index_or_await(efs_node_id_t id) {return node_index_for_id(id);}
static int pool_size(void) {return 1;}
/* Idle reap (tests/test_conn_idle_reap.py) is not under test here. */
static void conn_reap_idle_locked(int idx,int64_t now) {(void)idx;(void)now;}
int efs_conn_peer_closed(const struct efs_conn *c) {(void)c;return 0;}
int efs_connect_tcp(const char *h,uint16_t p) {(void)h;(void)p;assert(late && deadline && deadline<= (uint64_t)monotonic_ms()+5000);if(late!=3 && late!=5)__atomic_fetch_add(&advance,late==4?6000:2000,__ATOMIC_RELAXED);errno=connect_errno;return late==1 || late==5?42:-1;}
int efs_set_recv_timeout(int fd,int ms) {(void)fd;(void)ms;return 0;}
int efs_set_send_timeout(int fd,int ms) {(void)fd;(void)ms;return 0;}
struct efs_conn *efs_conn_wrap_tcp(int fd,int server) {(void)fd;(void)server;return wrap_failure?NULL:&connection;}
int efs_rdma_available(void) {return 0;}
int efs_rdma_client_upgrade(struct efs_conn *c) {(void)c;return 0;}
static int declare_rc;static int64_t declare_advance;
int efs_net_remaining_ms(int cap){return deadline&&(uint64_t)monotonic_ms()>=deadline?0:cap;}
int efs_conn_declare(struct efs_conn *c){(void)c;__atomic_fetch_add(&advance,declare_advance,__ATOMIC_RELAXED);return declare_rc;}
int efs_rdma_transport(void) {return EFS_TRANSPORT_TCP;}
void efs_conn_destroy(struct efs_conn *c) {assert(c==&connection);destroyed++;}
void efs_conn_bind_gen(struct efs_conn *c,uint64_t *p) {(void)c;(void)p;}
void efs_conn_note_ok(struct efs_conn *c) {(void)c;}
void efs_client_op_silent_mark(efs_node_id_t n) {(void)n;}
static int fake_close(int fd) {assert(fd==42);closed++;return 0;}
#define close fake_close
#define EFS_NODE_DOWN_FAILS 4
#define EFS_NODE_DOWN_MS 30000
static int node_refused[EFS_MAX_NODES];/* K387 */
#define EFS_NODE_PROBE_MS 1000
#define EFS_NODE_ADMISSION_MS 5000
static int probes;
/* Background reprobe (tests/test_node_reprobe.py): never in the caller. */
static void node_probe_maybe_start(int idx,int64_t now) {(void)now;assert(idx==0);probes++;}
/* Each sleep ends within one slice on the monotonic clock. */
static int sleeps;
static int checked_timedwait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *at) {
 int64_t ms=(int64_t)at->tv_sec*1000+at->tv_nsec/1000000,now=real_ms();
 assert(ms<=now+51);sleeps++;
#ifdef __APPLE__ /* the condition's clock is the monotonic one, by hand */
 struct timespec left={.tv_nsec=ms>now?(long)(ms-now)*1000000:0};
 return pthread_cond_timedwait_relative_np(cv,mu,&left);
#else
 return pthread_cond_timedwait(cv,mu,at);
#endif
}
#define pthread_cond_timedwait checked_timedwait
'''+cvinit+f+note+r'''
#undef pthread_cond_timedwait
static void *wake(void *p) {(void)p;for(int i=0;i<3;i++){usleep(1000);pthread_mutex_lock(&g_client.conn_lock[0]);__atomic_fetch_add(&advance,2000,__ATOMIC_RELAXED);pthread_cond_broadcast(&g_client.conn_cv[0]);pthread_mutex_unlock(&g_client.conn_lock[0]);}return NULL;}
int main(void) {
 pthread_mutex_init(&g_client.conn_lock[0],NULL);cv_init_monotonic(&g_client.conn_cv[0]);
 g_client.conn_busy[0][0]=1;deadline=monotonic_ms()+10;int64_t start=real_ms();
 assert(!efs_client_conn_get(1)&&real_ms()-start<150);
 /* It sleeps and does not spin: four slices in 200 ms (a condition on the wall clock returns at once). */
 sleeps=0;deadline=monotonic_ms()+200;assert(!efs_client_conn_get(1)&&sleeps>0&&sleeps<=20);
 deadline=0;advance=0;pthread_t t;assert(!pthread_create(&t,NULL,wake,NULL));start=real_ms();
 assert(!efs_client_conn_get(1)&&real_ms()-start<150);assert(!pthread_join(t,NULL));
 advance=0;g_client.conn_busy[0][0]=0;deadline=monotonic_ms();assert(!efs_client_conn_get(1)&&!g_client.conn_busy[0][0]);
 deadline=0;g_client.conn[0][0]=&connection;connection.last_ok_ms=monotonic_ms();
 assert(efs_client_conn_get(1)==&connection&&g_client.conn_busy[0][0]);
 g_client.conn_busy[0][0]=0;g_client.conn[0][0]=NULL;late=1;deadline=monotonic_ms()+10;
 assert(!efs_client_conn_get(1)&&destroyed==1&&!g_client.conn_busy[0][0]&&!g_client.conn[0][0]);
 advance=0;late=2;deadline=monotonic_ms()+10;
 g_client.node_fail_streak[0]=EFS_NODE_DOWN_FAILS-1;
 assert(!efs_client_conn_get(1)&&!g_client.conn_busy[0][0]);
 assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS-1&&!g_client.node_down_until_ms[0]);
 advance=0;late=3;deadline=monotonic_ms()+1000;
 assert(!efs_client_conn_get(1)&&!g_client.conn_busy[0][0]);
 assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS&&g_client.node_down_until_ms[0]>monotonic_ms());
 g_client.node_down_until_ms[0]=0;g_client.node_fail_streak[0]=EFS_NODE_DOWN_FAILS-1;
 advance=0;late=4;deadline=0;
 assert(!efs_client_conn_get(1)&&!g_client.conn_busy[0][0]&&!deadline);
 assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS-1&&!g_client.node_down_until_ms[0]);
 advance=0;late=5;wrap_failure=1;deadline=monotonic_ms()+1000;
 uint64_t saved=deadline;
 assert(!efs_client_conn_get(1)&&closed==1&&!g_client.conn_busy[0][0]&&deadline==saved);
 assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS-1&&!g_client.node_down_until_ms[0]);
 wrap_failure=0;late=3;
 const int resources[]={ENOMEM,ENOBUFS,EAGAIN,EMFILE,ENFILE};
 for(unsigned i=0;i<sizeof(resources)/sizeof(resources[0]);i++){
  connect_errno=resources[i];deadline=monotonic_ms()+1000;saved=deadline;
  assert(!efs_client_conn_get(1)&&!g_client.conn_busy[0][0]&&deadline==saved);
  assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS-1&&!g_client.node_down_until_ms[0]);
 }
 connect_errno=0;
 /* K106: TCP accepted and the declaration unanswered for the whole local bound (a stopped member)
  * is the peer's silence and counts; the same wait cut short by the caller's deadline does not. */
 declare_rc=EFS_ERR_NET;declare_advance=5000;late=5;advance=0;deadline=monotonic_ms()+1000;
 assert(!efs_client_conn_get(1)&&!g_client.conn_busy[0][0]);
 assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS-1&&!g_client.node_down_until_ms[0]);
 /* ... and over the whole local bound one is enough, from a clean streak: the member is marked and probed. */
 deadline=0;advance=0;g_client.node_fail_streak[0]=0;assert(!probes);
 assert(!efs_client_conn_get(1)&&!g_client.conn_busy[0][0]);
 assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS&&g_client.node_down_until_ms[0]>monotonic_ms()&&g_client.node_mute[0]&&probes==1);
 probes=0;
 /* A declaration cut at once (a reset, a refusal) counts within the budget but is not silence: no mute. */
 g_client.node_down_until_ms[0]=0;g_client.node_fail_streak[0]=EFS_NODE_DOWN_FAILS-1;g_client.node_mute[0]=0;
 declare_rc=EFS_ERR_NET;declare_advance=0;late=5;deadline=0;advance=0;
 assert(!efs_client_conn_get(1)&&g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS&&!g_client.node_mute[0]);
 g_client.node_down_until_ms[0]=0;g_client.node_fail_streak[0]=EFS_NODE_DOWN_FAILS-1;g_client.node_mute[0]=0;declare_rc=0;declare_advance=0;late=3;
 deadline=monotonic_ms();efs_client_node_note_fail(1);
 assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS-1&&!g_client.node_down_until_ms[0]);
 deadline=monotonic_ms()+1000;efs_client_node_note_fail(1);
 assert(g_client.node_fail_streak[0]==EFS_NODE_DOWN_FAILS&&g_client.node_down_until_ms[0]>monotonic_ms());
 int64_t cooldown=g_client.node_down_until_ms[0];efs_client_node_note_fail(1);
 assert(g_client.node_down_until_ms[0]==cooldown);
 /* In cooldown a checkout refuses at once and only asks for a reprobe. */
 late=0;start=real_ms();assert(!efs_client_conn_get(1)&&probes==1&&real_ms()-start<50&&!g_client.conn_busy[0][0]);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-conn-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('connection checkout: shared DNS/connect budget, TLS restoration, local resource health, spurious wakeups and cleanup PASS')
