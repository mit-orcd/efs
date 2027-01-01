#!/usr/bin/env python3
"""K595: over TCP a member whose socket takes nothing does not delay the sends to the other members.

The real put_fragments_parallel_once of src/client/write.c over real sockets (socketpairs; a full one is filled to
EAGAIN), and the real retry loop put_fragments_parallel_run over it. The connection pool, the node marks and the reply
side are stubs; a send is a real write."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/write.c').read_text()


def fn(name):
    a = s.index(name)
    return s[a:s.index('\n}', a) + 2] + '\n'


early = s[s.index('static void put_early_exit_note('):s.index('static int put_fragments_parallel_once(')]
code = r'''
#include "efs/protocol.h"
#include "efs/put_upload.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

struct efs_conn {void *rc; int fd;};
__attribute__((unused)) static __thread uint32_t put_answered_err;
static struct efs_conn conns[3];
static int peer[3];
static struct {uint32_t export_id;} g_client;
static uint64_t deadline;
static uint64_t report_clock_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static int efs_client_rpc_past_deadline(void){return deadline && report_clock_ms()>=deadline;}

/* What left, in order: 'S' a frame written, 'R' a connection returned, 'D' dropped; `held` is how many of the other
 * members' frames were in their peers' receive buffers at that moment. */
static struct {char what; int member, held; uint64_t waited;} ev[16]; /* four attempts of three */
static int nev, fails, outpolls, expired;
static uint64_t blocked_ms;
static int held(int but){int n=0;for(int i=0;i<3;i++){int b=0;if(i!=but&&peer[i]>=0){assert(!ioctl(peer[i],FIONREAD,&b));n+=b==EFS_PUT_UPLOAD_HEADER_LEN+1;}}return n;}
static void note(char what,int m){assert(nev<16);ev[nev].what=what;ev[nev].member=m;ev[nev].held=held(m);ev[nev].waited=blocked_ms;nev++;}
static int member(const struct efs_conn *c){return (int)(c-conns);}
static int part=-1; /* this member's send writes a part of the frame and fails */
static int slow=-1,slow_ms; /* this member's send takes this long */
static int (*real_poll)(struct pollfd *,nfds_t,int)=poll;
static int eintr, pollerr=-1; /* the next send polls fail with EINTR; POLLERR reported for this member */
static int test_poll(struct pollfd *f,nfds_t n,int t){
 int out=0;for(nfds_t i=0;i<n;i++)out|=f[i].fd>=0&&(f[i].events&POLLOUT);
 uint64_t a=report_clock_ms();
 if(out&&eintr){eintr--;outpolls++;errno=EINTR;return -1;}
 int r=poll(f,n,t);
 for(nfds_t i=0;out&&pollerr>=0&&i<n;i++)if(f[i].fd==conns[pollerr].fd){r+=!f[i].revents;f[i].revents=POLLERR;}
 if(out){outpolls++;blocked_ms+=report_clock_ms()-a;expired+=r==0&&t>0;} /* the zero-wait first look is not a wait that ran out */
 return r;}
#define poll test_poll

static int efs_client_node_is_down(efs_node_id_t n){(void)n;return 0;}
#define efs_client_put_give_up(n,p,c,i,a,waited) ((void)(waited),0) /* K550: the connect mark has its own unit */
static int efs_client_op_silent(efs_node_id_t n){(void)n;return 0;}
static int get_ms; /* the checkout of member 3, the last, takes this long */
static struct efs_conn *efs_client_conn_get(efs_node_id_t n){if(n==3&&get_ms)usleep(get_ms*1000);return &conns[n-1];}
static void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;note('D',member(c));}
static void efs_client_conn_drop_one(efs_node_id_t n,struct efs_conn *c){(void)n;note('D',member(c));}
static void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;note('R',member(c));}
static void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
static void efs_client_node_note_fail(efs_node_id_t n){(void)n;fails++;}
static void efs_client_node_note_ok(efs_node_id_t n){(void)n;}
int efs_put_ticket_encode(const struct efs_put_ticket *t,uint8_t out[EFS_PUT_TICKET_WIRE_LEN]){(void)t;memset(out,7,EFS_PUT_TICKET_WIRE_LEN);return 0;}
int efs_conn_send_msg_held(struct efs_conn *c,uint8_t t,const void *a,uint32_t an,const void *b,uint32_t bn){
 (void)t;struct iovec v[2]={{(void *)a,an},{(void *)b,bn}};
 if(member(c)==slow)usleep(slow_ms*1000);
 if(member(c)==part){assert(write(c->fd,a,5)==5);return -1;}
 if(writev(c->fd,v,2)!=(ssize_t)(an+bn))return -1;
 note('S',member(c));return 0;}
int efs_conn_put_reply_watch(struct efs_conn *c,int budget){(void)c;(void)budget;return EFS_CONN_REPLY_READY;}
__attribute__((unused)) static void efs_wait_event(void){}
__attribute__((unused)) static void efs_store_moved(void){}
__attribute__((unused)) static int efs_wait_one_clock(void){return 0;}
#define efs_wait_cut_rc() EFS_ERR_BUSY
struct efs_progress;static __thread struct efs_progress *t_bg_report;static void efs_progress_event(struct efs_progress *r){(void)r;}
static void efs_file_stored(efs_ino_t ino){(void)ino;}
static void put_full_accepted(efs_node_id_t n){(void)n;}
static int put_full_refused(efs_node_id_t n,const struct efs_put_full *a){(void)n;(void)a;return 0;}
static uint64_t noted;static uint64_t efs_client_commit_note(efs_node_id_t n){(void)n;return ++noted;}
int efs_conn_recv_put_reply(struct efs_conn *c,uint8_t *t,uint8_t *status,uint8_t *path,uint64_t *epoch,uint64_t *ack,struct efs_put_full *full){(void)c;(void)full;*epoch=123;*ack=0;*t=EFS_MSG_PUT_CHUNK_REPLY;*status=EFS_PUT_CHUNK_OK;*path=0xff;return 0;}
''' + fn('static int put_recv_reply(') + fn('static void put_drain_verdict(') + fn('static int put_reply_pollfds(') \
    + early + fn('static int put_fragments_parallel_once(') + r'''
/* what the retry loop uses beyond one attempt; none of it is reached when members are only slow */
struct efs_wait;
#include "put_phase.h"
static const unsigned PUT_FULL_ASK_MS=50;
static void *efs_wait_current(void){return NULL;}
static void efs_wait_moved(struct efs_wait *w,uint64_t t){(void)w;(void)t;}
static uint64_t efs_wait_now_ms(void){return report_clock_ms();}
static int own_wait_expired(struct efs_wait *w){(void)w;return 0;}
static void node_note_back(efs_node_id_t n){(void)n;}
static int put_quota_has_spares(const efs_node_id_t *n,uint32_t m){(void)n;(void)m;return 0;}
static void efs_client_conn_invalidate_node(efs_node_id_t n){(void)n;fails++;}
static int put_full_member(efs_node_id_t n){(void)n;return 0;}
/* No open flush windows in this placement/transport fixture. */
static int put_win_quota(efs_ino_t ino, uint32_t ci, uint64_t seq, int final) { (void)ino; (void)ci; (void)seq; (void)final; return 0; }
static int put_full_slots_final(const efs_node_id_t *n,uint32_t m){(void)n;(void)m;return 0;}
const char *efs_strerror(int e){(void)e;return "no quorum";}
static int report_retry_pause(useconds_t us){usleep(us);return EFS_OK;}
static int efs_client_node_reprobe(efs_node_id_t n){(void)n;return 0;}
static int efs_client_node_full_unheld(efs_node_id_t n){(void)n;return 0;}
static int efs_client_nodes_wait_answer(const efs_node_id_t *n,int c,struct efs_wait *w){(void)n;(void)c;(void)w;return 0;}
static void efs_client_nodes_force_reprobe(void){}
static int degraded_record(efs_ino_t i,uint32_t c,uint64_t o,const efs_node_id_t *n,uint32_t m,int f){(void)i;(void)c;(void)o;(void)n;(void)m;(void)f;return EFS_OK;}
''' + fn('static int put_fragments_parallel_run(') + r'''
static void setup(void){
 for(int i=0;i<3;i++){int sv[2];assert(!socketpair(AF_UNIX,SOCK_STREAM,0,sv));conns[i].fd=sv[0];peer[i]=sv[1];}
 nev=fails=outpolls=expired=0;blocked_ms=0;}
static void done(void){for(int i=0;i<3;i++){close(conns[i].fd);if(peer[i]>=0)close(peer[i]);}}
static void fill(int i){char z[4096]={0};int fl=fcntl(conns[i].fd,F_GETFL);fcntl(conns[i].fd,F_SETFL,fl|O_NONBLOCK);
 while(write(conns[i].fd,z,sizeof z)>0){}while(write(conns[i].fd,z,1)>0){}assert(errno==EAGAIN||errno==EWOULDBLOCK);
 fcntl(conns[i].fd,F_SETFL,fl);struct pollfd p={.fd=conns[i].fd,.events=POLLOUT};assert(!real_poll(&p,1,0));}
static int drain_ms=20;
static void *drain_later(void *a){char z[4096];usleep(drain_ms*1000);int fd=*(int *)a;fcntl(fd,F_SETFL,O_NONBLOCK);while(read(fd,z,sizeof z)>0){}return NULL;}
static int failed[3],acked[3],rc;
static void run(uint64_t budget){
 struct efs_put_ticket ticket={.ino=1,.ci=0,.nodes={1,2,3},.fragment_len=1};
 static const uint8_t byte=9;const uint8_t *fr[3]={&byte,&byte,&byte};int quota[3]={0};uint64_t seq[3]={0},epoch[3]={0},pos[3]={0};
 memset(acked,0,sizeof acked);deadline=report_clock_ms()+budget;
 rc=put_fragments_parallel_once(&ticket,fr,failed,acked,quota,seq,epoch,pos);
 printf("  rc=%d events:",rc);for(int i=0;i<nev;i++)printf(" %c%d/%d",ev[i].what,ev[i].member,ev[i].held);
 printf(" pollout=%d expired=%d blocked_ms=%llu\n",outpolls,expired,(unsigned long long)blocked_ms);fflush(stdout);}
static const char *cell;
#define CHECK(x) do{if(!(x)){printf("  FAIL %s: %s\n",cell,#x);bad++;}}while(0)
static int at(char what,int m){for(int i=0;i<nev;i++)if(ev[i].what==what&&ev[i].member==m)return i;return -1;}
int main(void){
 int bad=0;g_client.export_id=1;
 /* every socket writable: three sends in fragment order, one poll, nothing waited */
 cell="healthy";puts(cell);setup();run(5000);
 CHECK(rc==EFS_OK&&at('S',0)==0&&at('S',1)==1&&at('S',2)==2&&outpolls==1&&!expired);done();
 /* the first member's socket is full: the other two frames are with their members before it is given up */
 cell="first full";puts(cell);setup();fill(0);run(5000);
 CHECK(rc==EFS_OK&&at('S',0)<0&&at('R',0)>=0&&at('D',0)<0&&failed[0]==2&&!failed[1]&&!failed[2]&&!fails);
 CHECK(at('R',0)>=0&&ev[at('R',0)].held==2);CHECK(expired==1&&blocked_ms>=90&&blocked_ms<150);done();
 /* two full: the third leaves first, and the two have 200 ms together */
 cell="two full";puts(cell);setup();fill(0);fill(1);run(5000);
 CHECK(rc==EFS_ERR_NO_QUORUM&&at('S',2)==0&&at('R',0)>0&&at('R',1)>0&&failed[0]==2&&failed[1]==2&&!failed[2]&&!fails);
 CHECK(expired==1&&blocked_ms>=190&&blocked_ms<260);done();
 /* a socket that becomes writable inside the bound is sent on, after the others */
 cell="drains";puts(cell);setup();fill(0);{pthread_t th;int fd=peer[0];assert(!pthread_create(&th,NULL,drain_later,&fd));run(5000);pthread_join(th,NULL);}
 CHECK(rc==EFS_OK&&at('S',1)==0&&at('S',2)==1&&at('S',0)==2&&!failed[0]&&!expired);done();
 /* one of two full sockets drains: the other keeps both members' bound, which one poll per member could have given it */
 cell="drains late";puts(cell);setup();fill(0);fill(1);drain_ms=60;{pthread_t th;int fd=peer[0];assert(!pthread_create(&th,NULL,drain_later,&fd));run(5000);pthread_join(th,NULL);}
 CHECK(rc==EFS_OK&&at('S',0)>=0&&failed[1]==2&&blocked_ms>=190&&blocked_ms<260);done();
 /* an RDMA member's frame does not wait for TCP sockets */
 cell="rdma beside full";puts(cell);setup();conns[2].rc=(void *)1;fill(0);fill(1);run(5000);
 CHECK(at('S',2)==0&&ev[0].waited<50&&failed[0]==2&&failed[1]==2);done();conns[2].rc=NULL;
 /* a closed peer is a dead member, not back-pressure */
 cell="closed";puts(cell);setup();close(peer[0]);peer[0]=-1;run(5000);
 CHECK(rc==EFS_OK&&at('D',0)>=0&&at('S',0)<0&&failed[0]==1&&fails==1);done();
 /* the caller's deadline is inside the bound: the others leave first and the miss comes at the deadline */
 cell="deadline";puts(cell);setup();fill(0);run(30);
 CHECK(at('S',1)>=0&&at('S',2)>=0&&failed[0]==2&&blocked_ms<80);done();
 /* the deadline passes between the checkouts and the first send: nothing is written, all three go back */
 cell="deadline before the first send";puts(cell);setup();get_ms=60;run(30);get_ms=0;
 CHECK(nev==3&&at('R',0)>=0&&at('R',1)>=0&&at('R',2)>=0&&failed[0]==2&&failed[1]==2&&failed[2]==2&&!fails);done();
 /* the deadline passes inside member 1's send: the others, writable at the look, get nothing and go back unused */
 cell="deadline inside a send";puts(cell);setup();slow=0;slow_ms=60;run(30);slow=-1;
 CHECK(at('S',0)>=0&&at('S',1)<0&&at('S',2)<0&&at('R',1)>=0&&at('R',2)>=0&&at('D',1)<0&&at('D',2)<0&&failed[1]==2&&failed[2]==2);done();
 /* a send that outlasts the bound, no deadline: a member not writable at the look is looked at again before it is given up */
 cell="slow send beside full";puts(cell);setup();fill(1);slow=0;slow_ms=150;{pthread_t th;int fd=peer[1];drain_ms=20;assert(!pthread_create(&th,NULL,drain_later,&fd));run(5000);pthread_join(th,NULL);}slow=-1;
 CHECK(rc==EFS_OK&&at('S',1)>=0&&!failed[1]);done();
 /* poll() interrupted: nothing is sent on, dropped or blamed for it; the next poll goes on. An interrupted
  * first look shows nothing writable, so it gives all three members time: 300 ms, still no more than one poll each */
 cell="eintr";puts(cell);setup();fill(0);eintr=3;run(5000);
 CHECK(rc==EFS_OK&&!eintr&&at('S',1)==0&&at('S',2)==1&&at('R',0)>=0&&at('D',0)<0&&ev[at('R',0)].held==2&&failed[0]==2&&!fails);
 CHECK(expired==1&&blocked_ms<360);done();
 /* an error on one member while another waits: the one is dropped and blamed, the other is only late */
 cell="pollerr beside a waiting member";puts(cell);setup();fill(0);pollerr=1;run(5000);pollerr=-1;
 CHECK(at('D',1)==0&&at('S',2)==1&&at('R',0)>at('S',2)&&at('S',1)<0&&failed[1]==1&&failed[0]==2&&!failed[2]&&fails==1);
 CHECK(blocked_ms<150);done();
 /* all three full, never writable: three members' bound, so four attempts wait as long as one poll per member did */
 cell="all full";puts(cell);{uint64_t four=0;for(int k=0;k<4;k++){setup();fill(0);fill(1);fill(2);run(5000);four+=blocked_ms;
 CHECK(rc==EFS_ERR_NO_QUORUM&&nev==3&&at('R',0)>=0&&at('R',1)>=0&&at('R',2)>=0&&failed[0]==2&&failed[1]==2&&failed[2]==2&&!fails);
 CHECK(expired==1&&blocked_ms>=290&&blocked_ms<360);done();}CHECK(four>=1190);}
 /* the same through the retry loop: four attempts and its pauses, no sooner than with one poll per member */
 cell="all full, retry loop";puts(cell);setup();fill(0);fill(1);fill(2);{
  struct efs_put_ticket ticket={.ino=1,.ci=0,.nodes={1,2,3},.fragment_len=1};
  static const uint8_t byte=9;const uint8_t *fr[3]={&byte,&byte,&byte};uint32_t quota=0,full=0,unreachable=0;uint64_t seq[3],epoch[3],pos[3];
  deadline=report_clock_ms()+30000;uint64_t from=report_clock_ms();
  rc=put_fragments_parallel_run(&ticket,fr,&quota,&full,seq,epoch,pos,&unreachable,NULL);
  uint64_t took=report_clock_ms()-from;printf("  rc=%d releases=%d blocked_ms=%llu took_ms=%llu\n",rc,nev,(unsigned long long)blocked_ms,(unsigned long long)took);
  CHECK(rc==EFS_ERR_NO_QUORUM&&nev==12&&!fails&&!unreachable);CHECK(blocked_ms>=1190&&took>=1890&&took<2700);}done();
 /* all three full, one drains at 150 ms: it is sent to then */
 cell="full then one drains";puts(cell);setup();fill(0);fill(1);fill(2);drain_ms=150;{pthread_t th;int fd=peer[1];assert(!pthread_create(&th,NULL,drain_later,&fd));run(5000);pthread_join(th,NULL);}
 CHECK(at('S',1)==0&&ev[0].waited>=140&&!failed[1]&&failed[0]==2&&failed[2]==2&&blocked_ms>=290&&blocked_ms<360);done();
 /* a partly written frame: the connection is dropped, never returned, and the member is counted failed */
 cell="partly written";puts(cell);setup();part=0;run(5000);part=-1;
 CHECK(at('D',0)==0&&at('R',0)<0&&at('S',1)==1&&at('S',2)==2&&failed[0]==1&&fails==1&&rc==EFS_OK);done();
 printf("%s\n",bad?"FAIL":"PASS K595: a full socket delays no other send; 100 ms for each member not writable");
 return bad?1:0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k595-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE'] + cflags() + ['-Wall', '-Wextra', '-Werror',
                   '-Wno-unused-function', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), '-o', str(p.with_suffix(''))], check=True)
    sys.exit(subprocess.run(wrap() + [str(p.with_suffix(''))], timeout=90).returncode)
