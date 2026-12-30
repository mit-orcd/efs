#!/usr/bin/env python3
"""K106 (a) / K550, unit: a member whose listen backlog is full, one request on a held connection never answered.

Production efs_client_conn_await_reply / node_exchange (src/client/node_cache.c) and efs_connect_tcp's connect_sockaddr
(src/common/network.c) on a real loopback listener that never accepts, with the source's time constants and no
operation deadline. Stubbed: the declaration (unanswered until its deadline) and the connection object. Linux only (a
full backlog drops the SYN). Takes up to 40 s.
Usage: test_k106_backlog_full.py full|open|held|allmarked|late|clear|give|twice|slow|again|again-rdma|twice-rdma
 again  K550: the member answers, later takes no connect again: the thread that cut it before cuts it again.
 again-rdma, twice-rdma  as again and twice, the waiting conns carrying an RDMA stub (conn->rc set).
 slow  K550: one connect times out (the mark is set) and the member answers at 3.5 s: no cut, no copy left out.
 allmarked  K550: the only other member carries the connect mark too: no cut, the wait runs to the conn's bound (12 s here).
 late  K550: the mark is set, the reply arrives at 3 s: no cut.
 clear  K550: the mark is set, the member answers: reading the mark probes it, and the mark is gone.
 twice  K550: the same thread's next wait on the member it just cut is not cut (a live, slow member is waited for).
 give  K550: a PUT gives a member up only marked and after 5 s, never a second one.
 full  backlog 0, filled by the held conn; a further connect times out (checked first). Asserts the wait ends < 10 s.
 open  control, the same listener with room: the declaration is unanswered; the wait ends at the verdict (5 to 10 s).
 held  as open, and replies of the member's other requests are noted every 500 ms (inode_rpc.c): prints what ends
       the wait and when, asserts nothing (design question)."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
from harness_build import build_harness
case = sys.argv[1]; assert case in ('full', 'open', 'held', 'allmarked', 'late', 'clear', 'give', 'twice', 'slow', 'again', 'again-rdma', 'twice-rdma'), case
if not sys.platform.startswith('linux'):
    print('NOTRUN: needs Linux (a full listen backlog drops the SYN)'); sys.exit(0)
root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/node_cache.c').read_text(); net = (root / 'src/common/network.c').read_text()
def cut(t, x, y): return t[t.index(x):t.index(y)]
def func(t, sig): a = t.index(sig); return t[a:t.index('\n}\n', a) + 3]
first = next(m for m in ('static int node_other_unmarked(', 'void efs_client_conn_await_reply(') if m in s)  # K550, devel
wait = cut(s, first, 'static char g_shutdown_reason')
call = 'int verdict = node_exchange(host, port, idx, 0);'
assert wait.count(call) == 1
wait = wait.replace(call, call + ' printf("probe at %lld ms: verdict %d (0 failed, 1 answered, 2 silent)\\n",'
                    ' (long long)(monotonic_ms() - t0), verdict);')
code = r'''
#define member_declared(idx, rc) ((void)(idx), (void)(rc))
#include "client_internal.h"
#include "efs/busy_pace.h"
#include "efs/network.h"
#include "efs/rdma.h"
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
struct efs_client g_client;
static int64_t monotonic_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
static int64_t t0;
/* the deadline calls, computing like the product's: per thread */
static __thread uint64_t dl;
uint64_t efs_client_rpc_deadline_ms(void){return dl;}
void efs_client_rpc_set_deadline_ms(uint64_t d){dl=d;}
uint64_t efs_net_deadline_ms(void){return dl;}
int efs_net_remaining_ms(int cap){if(!dl)return cap;int64_t r=(int64_t)dl-monotonic_ms();return r<=0?0:r<cap?(int)r:cap;}
int efs_tcp_keepalive(int fd){(void)fd;return 0;}
''' + func(net, 'static int connect_sockaddr(') + r'''
int efs_connect_tcp(const char *h,uint16_t p){struct sockaddr_in a={.sin_family=AF_INET,.sin_port=htons(p)};
 assert(inet_pton(AF_INET,h,&a.sin_addr)==1);return connect_sockaddr((struct sockaddr *)&a,sizeof a);}
int efs_set_recv_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
int efs_set_send_timeout(int fd,int ms){(void)fd;(void)ms;return 0;}
struct efs_conn *efs_conn_wrap_tcp(int fd,int server){(void)server;struct efs_conn *c=calloc(1,sizeof *c);c->fd=fd;return c;}
void efs_conn_destroy(struct efs_conn *c){close(c->fd);free(c);}
static volatile int answers;
/* unless told to, the member never answers a declaration: it ends at the exchange's deadline */
int efs_conn_declare(struct efs_conn *c){if(answers)return EFS_OK;struct pollfd p={.fd=c->fd,.events=POLLIN};while(efs_net_remaining_ms(INT_MAX))poll(&p,1,efs_net_remaining_ms(100));return EFS_ERR_NET;}
int efs_conn_peer_closed(const struct efs_conn *c){(void)c;return 0;}
void efs_conn_bind_gen(struct efs_conn *c,uint64_t *slot){(void)c;(void)slot;}
void efs_conn_note_ok(struct efs_conn *c){(void)c;}
void efs_conn_expect_reply(struct efs_conn *c,uint32_t h,void *b,uint32_t n){(void)c;(void)h;(void)b;(void)n;}
/* the RDMA stub's completion fd: a pipe nothing writes to */
int efs_conn_reply_watch(struct efs_conn *c){static int p[2];(void)c;if(!p[0])assert(!pipe(p));return p[0];}
int efs_rdma_message_poll_ms(struct efs_rdma_conn *r){(void)r;return -1;}
int efs_rdma_available(void){return 0;}
int efs_rdma_client_upgrade(struct efs_conn *c){(void)c;return 0;}
static void node_probe_maybe_start(int idx, int64_t now);
#define EFS_NODE_PROBE_MS 1000
#define EFS_NODE_DOWN_MS 30000
#define EFS_NODE_ADMISSION_MS 5000
#define EFS_NODE_DOWN_FAILS 4
static int node_refused[EFS_MAX_NODES];static uint32_t probe_verdicts[EFS_MAX_NODES];
static int node_index_or_await(efs_node_id_t);
''' + cut(s, 'static int pool_size(void)', 'void efs_client_conn_init(void)') + cut(s, '#define EFS_CLIENT_CONN_IDLE_MS', '/* K33 live client view') \
    + s[s.index('static int node_cut_slot_locked('):s.index('struct efs_conn *efs_client_conn_get(')] \
    + 'static int node_index_or_await(efs_node_id_t id){return node_index_for_id(id);}\nint efs_rdma_transport(void){return 0;}\n' \
    + cut(s, 'struct efs_conn *efs_client_conn_get(', '/* conn_wait: 0 no wait') \
    + cut(s, 'void efs_client_node_note_reply(', 'static void node_probe_maybe_start(int idx, int64_t now);') \
    + cut(s, '/* K106: members whose protocol', 'void efs_client_nodes_force_reprobe(void)') \
    + cut(s, '/* conn_wait: 0 no wait', 'void efs_client_conn_invalidate_node') \
    + cut(s, 'void efs_client_conn_invalidate_node', 'void efs_client_conn_drop_one(') \
    + cut(s, 'void efs_client_conn_drop_one(', '/* K106 (a): a request waiting') + wait \
    + '/* the helper\'s wait-scope calls: a read() has none */\nint efs_client_rpc_past_deadline(void){return 0;}\nuint64_t efs_wait_now_ms(void){return 0;}\nuint64_t (efs_wait_until)(struct efs_wait *w,const struct efs_progress *p){(void)w;(void)p;return 0;}\n' \
    + s[s.index('/* K387: members the start left without a conn.'):] + func(s, 'static void op_silent_drop(') \
    + s[s.index('static void op_silent_drop(') + len(func(s, 'static void op_silent_drop(')):s.index('\n}\n', s.index('int efs_client_nodes_wait_answer(')) + 3] + r'''
static volatile int stop;
static void *late(void *p){usleep(3000000);assert(write(*(int *)p,"x",1)==1);return NULL;}
static void *slow_reply(void *p){usleep(3500000);int c=accept(*(int *)p,NULL,NULL);assert(c>=0&&write(c,"x",1)==1);return NULL;}
static void *others(void *p){(void)p;while(!stop){efs_client_node_note_ok(3);usleep(500000);}return NULL;}
int main(int argc,char **argv){
 (void)argc;int rd=0;char *sfx=strstr(argv[1],"-rdma");if(sfx){*sfx=0;rd=1;}
 int full=!strcmp(argv[1],"slow")||!strcmp(argv[1],"full")||!strcmp(argv[1],"allmarked")||!strcmp(argv[1],"twice")||!strcmp(argv[1],"again"),held=!strcmp(argv[1],"held");setvbuf(stdout,NULL,_IOLBF,0);alarm(60);
 for(int i=0;i<EFS_MAX_NODES;i++){pthread_mutex_init(&g_client.conn_lock[i],NULL);cv_init_monotonic(&g_client.conn_cv[i]);g_client.node_probe_fd[i]=-1;}
 int l=socket(AF_INET,SOCK_STREAM,0);struct sockaddr_in a={.sin_family=AF_INET,.sin_addr={htonl(INADDR_LOOPBACK)}};socklen_t al=sizeof a;
 assert(l>=0&&!bind(l,(struct sockaddr *)&a,sizeof a)&&!listen(l,full?0:64)&&!getsockname(l,(struct sockaddr *)&a,&al));
 for(int i=1;i<3;i++){strcpy(g_client.nodes[i].addr,"127.0.0.1");g_client.nodes[i].port=ntohs(a.sin_port);g_client.nodes[i].id=3+i;}
 strcpy(g_client.nodes[0].addr,"127.0.0.1");g_client.nodes[0].port=ntohs(a.sin_port);g_client.nodes[0].id=3;g_client.node_count=2;
 if(!strcmp(argv[1],"give")){ efs_node_id_t n[3]={3,4,5};int pend[3]={1,1,1};g_client.node_count=3;
  g_client.node_probe_stop=1; /* no probe: the marks are set by hand */
  assert(!efs_client_put_give_up(n,pend,3,0,0,6000));            /* no mark */
  g_client.node_noconn[0]=1;
  assert(!efs_client_put_give_up(n,pend,3,0,0,4999));            /* a reply may still come in time */
  assert(efs_client_put_give_up(n,pend,3,0,0,5000));             /* two others still asked */
  g_client.node_noconn[1]=1;
  assert(!efs_client_put_give_up(n,pend,3,0,0,6000));            /* two marked, no ack: keep both */
  pend[2]=0;assert(!efs_client_put_give_up(n,pend,3,0,1,6000));  /* one ack, the other pending is marked: keep */
  g_client.node_noconn[1]=0;assert(efs_client_put_give_up(n,pend,3,0,1,6000)); /* one ack + one unmarked = 2 */
  return 0;}
 if(!strcmp(argv[1],"clear")){assert(!listen(l,64));answers=1;g_client.node_noconn[0]=1;
  assert(efs_client_node_noconn(3));usleep(1500000);assert(!efs_client_node_noconn(3));return 0;}
 int fd=efs_connect_tcp("127.0.0.1",g_client.nodes[0].port);assert(fd>=0); /* the held conn; never accepted, never answered */
 if(full){int64_t b=monotonic_ms();int more=efs_connect_tcp("127.0.0.1",g_client.nodes[0].port);int e=errno;int64_t ms=monotonic_ms()-b;
  if(more>=0||e!=ETIMEDOUT||ms<2000){printf("NOTRUN: the backlog is not full: connect %d errno %d after %lld ms\n",more,e,(long long)ms);return 77;}
  printf("backlog full: a further connect timed out after %lld ms\n",(long long)ms);}
 struct efs_conn *c=efs_conn_wrap_tcp(fd,0);if(rd)c->rc=(void *)1;g_client.conn[0][0]=c;g_client.conn_busy[0][0]=1;
 pthread_t t;t0=monotonic_ms();if(held)assert(!pthread_create(&t,NULL,others,NULL));
 int allmarked=!strcmp(argv[1],"allmarked"),lt=!strcmp(argv[1],"late");int peer=-1;pthread_t lw;
 if(allmarked){g_client.node_noconn[1]=1;c->recv_timeout_ms=12000;}
 if(lt){g_client.node_noconn[0]=1;g_client.node_probe_stop=1;g_client.node_exch_busy[0]=1;peer=accept(l,NULL,NULL);assert(peer>=0&&!pthread_create(&lw,NULL,late,&peer));}
 int slow=!strcmp(argv[1],"slow");if(slow){g_client.node_count=3;g_client.nodes[2].id=5;assert(!pthread_create(&lw,NULL,slow_reply,&l));}
 efs_client_conn_await_reply(3,c);
 if(slow){int64_t w=monotonic_ms()-t0;char y;efs_node_id_t n[3]={3,4,5};int pend[3]={1,1,1};pthread_join(lw,NULL);
  printf("slow: the reply ended the wait after %lld ms, mark %d\n",(long long)w,g_client.node_noconn[0]);
  assert(w>=3500&&w<4500&&recv(c->fd,&y,1,MSG_DONTWAIT)==1&&g_client.node_noconn[0]);
  assert(!efs_client_put_give_up(n,pend,3,0,0,(uint64_t)w));return 0;}
 if(!strcmp(argv[1],"again")){ int sp[2];assert(monotonic_ms()-t0<10000&&!socketpair(AF_UNIX,SOCK_STREAM,0,sp));
  struct efs_conn *c2=efs_conn_wrap_tcp(sp[0],0);c2->recv_timeout_ms=12000;if(rd)c2->rc=(void *)1;g_client.conn[0][1]=c2;g_client.conn_busy[0][1]=1;
  efs_client_node_note_reply(3);assert(!g_client.node_noconn[0]); /* it answered: the first outage is over */
  int64_t b=monotonic_ms();efs_client_conn_await_reply(3,c2);
  printf("again: the next outage's wait ran %lld ms\n",(long long)(monotonic_ms()-b));assert(monotonic_ms()-b<10000);return 0;}
 if(!strcmp(argv[1],"twice")){ int sp[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,sp));
  struct efs_conn *c2=efs_conn_wrap_tcp(sp[0],0);c2->recv_timeout_ms=12000;if(rd)c2->rc=(void *)1;g_client.conn[0][1]=c2;g_client.conn_busy[0][1]=1;
  assert(monotonic_ms()-t0<10000);int64_t b=monotonic_ms();efs_client_conn_await_reply(3,c2);
  printf("twice: the second wait ran %lld ms\n",(long long)(monotonic_ms()-b));assert(monotonic_ms()-b>=12000);return 0;}
 if(lt){int64_t w=monotonic_ms()-t0;char y;assert(w>=3000&&w<4500&&recv(c->fd,&y,1,MSG_DONTWAIT)==1);pthread_join(lw,NULL);return 0;}
 int64_t ms=monotonic_ms()-t0;stop=1;if(held)pthread_join(t,NULL);
 pthread_mutex_lock(&g_client.conn_lock[0]);
 int down=g_client.node_down_until_ms[0]>0,mute=g_client.node_mute[0],noaccept=g_client.node_noaccept[0];
 pthread_mutex_unlock(&g_client.conn_lock[0]);
 char x;int shut=recv(c->fd,&x,1,MSG_DONTWAIT)==0;
 printf("%s: wait ended after %lld ms by %s; marked down %d mute %d noaccept %d conn shut %d\n",argv[1],(long long)ms,
        down?"the probe's silent verdict":noaccept==0&&ms<12000&&full?"the connect mark":"the conn's recv bound",down,mute,noaccept,shut);
 assert(shut);
 if(allmarked){assert(ms>=12000);return 0;}
 if(full)assert(ms<10000&&!down&&g_client.node_noconn[0]);
 else if(!held&&!allmarked)assert(ms>=5000&&ms<10000&&down);
 return 0;}
'''
CC = shlex.split(os.environ.get('CC', 'cc'))
flags = ['-std=gnu11', '-D_GNU_SOURCE', '-include', str(root / 'src/client/progress.h'), '-include', str(root / 'tests/k171_wait_stubs.h'),
         '-pthread'] + cflags() + ['-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-I' + str(root / 'include'), '-I' + str(root / 'src/client')]
with tempfile.TemporaryDirectory(prefix='efs-k106-backlog-') as d:
    x = build_harness(Path(d) / 't.c', '#define efs_wait_watched() 0\n#undef efs_wait_cancelled\n#define efs_wait_cancelled() 0\n' + code, CC, flags)
    q = subprocess.run(wrap() + [x, case], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
    print(q.stdout, end='')
    if q.returncode == 77:
        sys.exit(0)
    assert q.returncode == 0, q.returncode
