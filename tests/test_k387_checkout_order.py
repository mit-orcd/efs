#!/usr/bin/env python3
"""K387: a PUT takes its members' connections in node-id order, so no PUT waits for one member's pool while it
holds a higher-numbered member's (no mount, no cluster).

Slices the real checkout and release from node_cache.c and the PUT's own checkout loop from write.c. Fragment order
rotates over three members, as placement does. A 10 ms pause after each checkout makes the PUTs overlap, and each holds
what it got for 20 ms. Two cells: 64 PUTs with a pool of 16 per member, and 96 PUTs with the stock pool of 64.
Each cell: no checkout waits out of member order, none times out, and every PUT gets three connections. Without the
ordering all 64 (all 96) wait out the 5 s checkout bound and get one (two). Only the checkouts run: no send, no reply."""
from pathlib import Path
import subprocess, sys, tempfile

from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/node_cache.c').read_text()


def func(head):
    a = s.index(head)
    return s[a:s.index('\n}', a) + 3]


cut = s.index('static int node_cut_slot_locked(')
q = s.find('static int node_reply_queued(')
body = (func('static int slot_for_conn(') + s[cut:s.index('enum { NODE_EX_FAILED')] + func('static void node_full_ended_locked(') + func('static int node_full_unheld_locked(') +
        (func('static int node_reply_queued(') if q >= 0 else '') +
        func('struct efs_conn *efs_client_conn_get(') + func('void efs_client_conn_release('))
ci = s.index('static void cv_init_monotonic(')
cvinit = ('#ifdef __APPLE__\n#define pthread_condattr_setclock(a,b) 0\n'
          '#define pthread_cond_timedwait timedwait_mono\n'
          'static int timedwait_mono(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *at){\n'
          ' struct timespec now,left={0};clock_gettime(CLOCK_MONOTONIC,&now);\n'
          ' long long ns=(at->tv_sec-now.tv_sec)*1000000000LL+at->tv_nsec-now.tv_nsec;\n'
          ' if(ns>0){left.tv_sec=ns/1000000000;left.tv_nsec=ns%1000000000;}\n'
          ' return pthread_cond_timedwait_relative_np(cv,mu,&left);}\n#endif\n' + s[ci:s.index('\n}', ci) + 3])
w = (root / 'src/client/write.c').read_text()
a = w.index('     * OK holding a single fragment). */\n') + len('     * OK holding a single fragment). */\n')
loop = w[a:w.index('    /* Send on every live conn before waiting', a)]

code = r'''
#include "client_internal.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include "efs/put_upload.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>
#include <poll.h>
#include <sys/socket.h>
struct efs_client g_client;
static __thread uint64_t deadline;
static int64_t monotonic_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int node_index_for_id(efs_node_id_t id){return (int)id-1;}
static int node_index_or_await(efs_node_id_t id){return (int)id-1;}
static int pool_size(void){return POOL;}
static void conn_reap_idle_locked(int idx,int64_t now){(void)idx;(void)now;}
int efs_conn_peer_closed(const struct efs_conn *c){(void)c;return 0;}
int efs_connect_tcp(const char *h,uint16_t p){(void)h;(void)p;return 42;}
int efs_set_recv_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
int efs_set_send_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
struct efs_conn *efs_conn_wrap_tcp(int fd,int server){(void)server;struct efs_conn *c=calloc(1,sizeof(*c));c->fd=fd;return c;}
int efs_rdma_available(void){return 0;}
int efs_rdma_client_upgrade(struct efs_conn *c){(void)c;return 0;}
int efs_net_remaining_ms(int cap){return cap;}
int efs_conn_declare(struct efs_conn *c){(void)c;return 0;}
int efs_rdma_transport(void){return EFS_TRANSPORT_TCP;}
void efs_conn_destroy(struct efs_conn *c){free(c);}
void efs_conn_bind_gen(struct efs_conn *c,uint64_t *p){(void)c;(void)p;}
void efs_conn_note_ok(struct efs_conn *c){(void)c;}
void efs_conn_expect_reply(struct efs_conn *c,uint32_t h,void *o,uint32_t n){(void)c;(void)h;(void)o;(void)n;}
void efs_client_op_silent_mark(efs_node_id_t n){(void)n;}
int efs_client_op_silent(efs_node_id_t n){(void)n;return 0;}
int efs_client_node_is_down(efs_node_id_t n){(void)n;return 0;}
#define efs_client_node_avoid efs_client_node_is_down
void efs_client_node_note_fail(efs_node_id_t n){(void)n;}
void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
/* The header bytes are not under test. It runs after each checkout: the pause makes the PUTs hold their first
 * connection together, as busy workers do, so the run does not depend on thread start order. */
#define efs_put_upload_header(t,e,i,h) ((void)(t),(void)(h),usleep(10000),0)
static int64_t report_clock_ms(void){return monotonic_ms();}
#define EFS_NODE_DOWN_FAILS 4
#define EFS_NODE_DOWN_MS 30000
static int node_refused[EFS_MAX_NODES];static uint32_t probe_verdicts[EFS_MAX_NODES]; /* K387 */
#define EFS_NODE_PROBE_MS 1000
#define EFS_NODE_ADMISSION_MS 5000
static void node_probe_maybe_start(int idx,int64_t now){(void)idx;(void)now;}
static void member_declared(int idx,int rc){(void)idx;(void)rc;} /* the declaration's vote is not under test */
''' + '''static __thread int t_held, t_want; /* highest member held, member asked for */
static int disorder; /* waits for a lower-numbered member while holding a higher one */
static int refused; /* checkouts that returned no connection */
#define NOTE_WAIT() ((void)(t_held > t_want ? __atomic_add_fetch(&disorder,1,__ATOMIC_RELAXED) : 0))
''' + cvinit.replace('\n#endif\n', '\n#endif\n') + body.replace('pthread_cond_timedwait(', '(NOTE_WAIT(), 0) + pthread_cond_timedwait(') + r'''
static struct efs_conn *ordered_get(efs_node_id_t n){
    t_want=(int)n;
    struct efs_conn *c=efs_client_conn_get(n);
    if(c&&(int)n>t_held)t_held=(int)n;
    if(!c)__atomic_add_fetch(&refused,1,__ATOMIC_RELAXED);
    return c;
}
#define efs_client_conn_get(n) ordered_get(n)
static int got[4]; /* PUTs that ended with 0..3 connections */
static void *put(void *arg){
    int t=(int)(long)arg;
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    for(int i=0;i<EFS_NUM_FRAGMENTS;i++)nodes[i]=1+(t+i)%3; /* efs_place_fragments rotates per stripe */
    struct efs_conn *conns[EFS_NUM_FRAGMENTS]={0};
    uint8_t hdrs[EFS_NUM_FRAGMENTS][EFS_PUT_UPLOAD_HEADER_LEN];
    int *acked_out=NULL,*failed_out=NULL,reachable=0,acks=0;
    struct efs_put_ticket *ticket=NULL;
    int64_t deadline_ms=monotonic_ms()+30000; /* EFS_IO_TIMEOUT_MS, the PUT's own budget */
    (void)acks;(void)ticket;(void)hdrs;(void)deadline_ms;
''' + loop + r'''
    usleep(20000);
    __atomic_add_fetch(&got[reachable],1,__ATOMIC_RELAXED);
    for(int i=0;i<EFS_NUM_FRAGMENTS;i++)if(conns[i])efs_client_conn_release(nodes[i],conns[i]);
    return NULL;
}
int main(void){
    for(int i=0;i<3;i++){pthread_mutex_init(&g_client.conn_lock[i],NULL);cv_init_monotonic(&g_client.conn_cv[i]);}
    pthread_t t[THREADS];
    for(long i=0;i<THREADS;i++)assert(!pthread_create(&t[i],NULL,put,(void*)i));
    for(int i=0;i<THREADS;i++)pthread_join(t[i],NULL);
    printf("puts=%d pool=%d: connections held at the end 3:%d 2:%d 1:%d 0:%d; waits out of member order: %d; checkouts timed out: %d\n",
           THREADS,POOL,got[3],got[2],got[1],got[0],disorder,refused);
    return got[3]==THREADS && !disorder && !refused ? 0 : 1;
}
'''
failed = 0
with tempfile.TemporaryDirectory(prefix='efs-checkout-order-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    for threads, pool in ((64, 16), (96, 64)):
        exe = str(Path(d) / f't{pool}')
        subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', f'-DTHREADS={threads}', f'-DPOOL={pool}',
                        '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), '-o', exe] + cflags(),
                       check=True)
        failed |= subprocess.run(wrap() + [exe], timeout=timeout(60)).returncode != 0
print('FAIL' if failed else 'PASS', 'test_k387_checkout_order')
sys.exit(failed)
