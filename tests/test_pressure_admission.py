#!/usr/bin/env python3
"""Production admission preserves credits and fallback when background is unavailable."""
from pathlib import Path
import os,shlex,subprocess,tempfile
import csrc
s=csrc.module('efs_fuse','PRESSURE_ADMISSION_SOURCE')
a=s.index('static int fuse_write_admit_run(size_t size, struct efs_buf_pressure_waiter *waiter)');b=s.index('\n}',a)+2
c=s.index('static int fuse_write_admit(size_t size, uint64_t refused)\n');d=s.index('\n}',c)+2
h=s.index('static int fuse_write_full(uint64_t refused)\n');full_fn=s[h:s.index('\n}',h)+2]
def caller(name,run):
 body=s[c:d]
 for old,new in (('fuse_write_admit_run(size, &waiter)',run),('fuse_write_admit(size_t size, uint64_t refused)',name+'(size_t size, uint64_t refused)')):
  assert body.count(old)==1,old;body=body.replace(old,new)
 return body
code=r'''
#include <stdint.h>
#include <stddef.h>
#include <errno.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#define EFS_ERR_DRAIN_BUDGET -1000
#define EFS_OK 0
#define FUSE_PRESSURE_CONTENDED 1
#define EFS_ERR_BUSY -13
#define EFS_ERR_NOMEM -4
#define EFS_ERR_QUOTA -5
#define EFS_ERR_NET -6
#define EFS_ERR_IO -1
#define EFS_CHUNK_SIZE 131072
#define EFS_DCACHE_ENTRY_BUDGET 1024
typedef uint64_t efs_ino_t;
static int expired,available=1,credit,kicks,worker=1,high=1,drains,drain_rc,unreserves,cohorts_to_free=1,whole_drains;
static uint64_t now=1,deadline;static int no_dirty,expire_drain,waits;
/* K176: a standing full verdict; `due` is the one ask of the resend interval. */
static int standing,due,claims,releases;
static int efs_client_put_full_ask(int claim){if(!standing)return 0;if(!due)return 1;if(claim){due=0;claims++;}return 0;}
static void efs_client_put_full_asked(void){releases++;}
static int fenced;
static int efs_client_session_fenced(void){return fenced;}
static int efs_client_rpc_past_deadline(void){return expired||(deadline&&now>=deadline);}
static uint64_t fuse_chunk_size(void){return EFS_CHUNK_SIZE;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static uint64_t stats_now_ms(void){return now;}
struct efs_buf_pressure_waiter;
#define waiter ((struct efs_buf_pressure_waiter *)0)
static void efs_buf_pressure_begin(struct efs_buf_pressure_waiter *w){(void)w;}
static void *efs_wait_current(void){return NULL;}
static void efs_buf_pressure_need(uint64_t b,uint64_t m){(void)b;(void)m;}
static void efs_buf_pressure_scratch(int published){(void)published;}
static void efs_buf_pressure_scratch_arm(void){}
static uint64_t efs_dcache_puts_done(void){return 0;}
static void efs_buf_pressure_reset(void){}
static int overdue_after;static int __attribute__((unused)) efs_buf_pressure_overdue(void){return overdue_after&&drains>=overdue_after;}
static int starved;static int efs_buf_pressure_wait(uint64_t end){waits++;now=end-now<100?end:now+100;available=!starved;return now==end?EFS_ERR_BUSY:EFS_OK;}
static int efs_buf_reserve_request(uint64_t b,uint64_t m){assert(b&&m&&!credit);if(!available)return EFS_ERR_BUSY;credit=1;return 0;}
static void efs_buf_unreserve(void){assert(credit);credit=0;unreserves++;}
static int efs_buf_should_drain(void){return high;}
static int fuse_pressure_kick(void){kicks++;return worker;}
static void efs_buf_budget_stats(uint64_t*a,uint64_t*b,uint64_t*c,uint64_t*d){*a=*b=*c=*d=0;}
static void efs_buf_metadata_stats(uint64_t*a,uint64_t*b,uint64_t*c){*a=*b=*c=0;}
static int trims;
static int trim_takes;static void efs_rdcache_trim(void){trims++;if(trim_takes)available=0;}
static void efs_dcache_trim_metadata(void){}
/* Candidates first_ino..last_ino; those below lost_below end every drain EFS_ERR_IO. */
static efs_ino_t first_ino=42,last_ino=42,lost_below;static unsigned sent[256];
static efs_ino_t efs_dcache_pressure_ino(efs_ino_t after){efs_ino_t n=after<first_ino?first_ino:after+1;return no_dirty||n>last_ino?0:n;}
efs_ino_t efs_dcache_pressure_scan(efs_ino_t after, int any)
{ (void)any; return efs_dcache_pressure_ino(after); }
static void efs_buf_drain_enter(void){}
static void efs_buf_drain_leave(void){}
static int __attribute__((unused)) efs_append_flush_report(const char*c,efs_ino_t ino){(void)c;assert(ino==42);whole_drains++;return EFS_ERR_BUSY;}
static int unknown_first; /* the first file's drain is lost, then another publishes it */
static unsigned lose;static int room_on_loss; /* bit k: the k-th drain from now ends EFS_ERR_IO; the last lost one may free room */
static int then_rc; /* once, after those: the drain ends so */
static int __attribute__((unused)) fuse_pressure_flush(efs_ino_t ino){assert(ino>=first_ino&&ino<=last_ino);drains++;sent[ino]++;if(unknown_first){unknown_first=0;first_ino++;return EFS_ERR_IO;}if(lose){int l=lose&1;lose>>=1;if(l){if(!lose&&room_on_loss)available=1;return EFS_ERR_IO;}}else if(then_rc){int r=then_rc;then_rc=0;return r;}if(ino<lost_below)return EFS_ERR_IO;if(expire_drain)now=deadline;if(!drain_rc&&!--cohorts_to_free){available=1;high=0;}return drain_rc;}
'''+s[a:b].replace('fuse_write_admit_run(size_t size, struct efs_buf_pressure_waiter *waiter)', 'fuse_write_admit(size_t size)')+r'''
/* The caller of that run, over a stubbed one: how a refusal on a full cluster is told. */
#undef waiter
struct efs_buf_pressure_waiter { int unused; };
static void efs_buf_pressure_end(void *w){(void)w;}
static int run_rc,full;
static int run_stub(size_t size,struct efs_buf_pressure_waiter *w){(void)size;(void)w;return run_rc;}
static int efs_client_put_cluster_full(void){return full;}
/* The call's mark, then another value: a second take is not the call's. */
static int since,takes;static uint64_t efs_client_put_refused(void){return takes++?9:7;}
static int efs_client_put_full_since(uint64_t mark){assert(mark==7);return since;}
'''+full_fn+'\n'+caller('admit_caller','run_stub(size, &waiter)')+r'''
#define fuse_write_admit_real(s, w) fuse_write_admit(s)
'''+caller('admit_real','fuse_write_admit_real(size, &waiter)')+r'''
int main(void){
assert(!fuse_write_admit(1048576)&&credit&&kicks==1&&!drains&&!unreserves);
efs_buf_unreserve();worker=0;
assert(!fuse_write_admit(1048576)&&credit&&drains==1);efs_buf_unreserve();
available=0;high=1;worker=1;drain_rc=EFS_ERR_QUOTA;
assert(fuse_write_admit(1048576)==-ENOSPC&&!credit&&drains==2);
drain_rc=EFS_ERR_BUSY;assert(fuse_write_admit(1048576)==-EAGAIN&&!credit);
drain_rc=-99;assert(fuse_write_admit(1048576)==-EIO&&!credit);
/* K171: a drain with no known outcome is not this write()'s error: it waits and is admitted when room appears */
drain_rc=EFS_ERR_IO;waits=0;assert(!fuse_write_admit(1048576)&&credit&&waits==1);efs_buf_unreserve();
/* K171: a writer whose own wait is over gets no further drain, whatever the pass would still offer */
{int before=drains;drain_rc=0;cohorts_to_free=100;available=0;waits=0;overdue_after=drains+1;
 assert(fuse_write_admit(1048576)==-EAGAIN&&!credit&&drains==before+1&&!waits);overdue_after=0;cohorts_to_free=1;drain_rc=EFS_ERR_IO;}
/* and the write() fails with EIO when it ends without room: two drains of that file, however often it wakes */
int lost_before=drains;
available=0;starved=1;deadline=1000;now=1;waits=0;assert(fuse_write_admit(1048576)==-EIO&&!credit&&now==deadline);
assert(drains==lost_before+2&&waits>1);
/* one lost drain and nothing else to free: that file again at once, and the count without a wait */
drain_rc=0;cohorts_to_free=1;lose=1;available=0;now=1;waits=0;lost_before=drains;
assert(!fuse_write_admit(1048576)&&credit&&drains==lost_before+2&&!waits&&now==1);efs_buf_unreserve();
/* lost twice: no third drain, though it would work */
cohorts_to_free=1;lose=3;available=0;now=1;waits=0;lost_before=drains;
assert(fuse_write_admit(1048576)==-EIO&&!credit&&drains==lost_before+2&&waits>1&&cohorts_to_free==1);
/* the second drain frees room and its outcome is lost too: admitted without a wait */
lose=3;room_on_loss=1;available=0;now=1;waits=0;lost_before=drains;
assert(!fuse_write_admit(1048576)&&credit&&drains==lost_before+2&&!waits);efs_buf_unreserve();room_on_loss=0;
/* a second drain that works makes the file an ordinary one again: drained until there is room */
cohorts_to_free=2;lose=1;available=0;now=1;waits=0;lost_before=drains;
assert(!fuse_write_admit(1048576)&&credit&&drains==lost_before+3&&!waits);efs_buf_unreserve();
/* lost, worked, lost: the second lost one ends it, though the next would work */
cohorts_to_free=2;lose=5;available=0;now=1;waits=0;lost_before=drains;
assert(fuse_write_admit(1048576)==-EIO&&!credit&&drains==lost_before+3&&waits>1&&cohorts_to_free==1);
/* the same, and that second lost one frees room: admitted without a wait */
cohorts_to_free=2;lose=5;room_on_loss=1;available=0;now=1;waits=0;lost_before=drains;
assert(!fuse_write_admit(1048576)&&credit&&drains==lost_before+3&&!waits);efs_buf_unreserve();room_on_loss=0;
/* a second drain without a verdict (the file held, or no drain scratch) is not used up: a later pass drains again */
for(int k=0;k<2;k++){
 cohorts_to_free=1;lose=1;then_rc=k?EFS_ERR_DRAIN_BUDGET:FUSE_PRESSURE_CONTENDED;available=0;now=1;waits=0;lost_before=drains;
 assert(!fuse_write_admit(1048576)&&credit&&drains==lost_before+3&&waits==1&&!then_rc);efs_buf_unreserve();
}
/* two lost files; the first one's second drain works: the other does not go again while that one frees room */
drain_rc=0;cohorts_to_free=3;last_ino=43;lose=3;memset(sent,0,sizeof(sent));available=0;now=1;waits=0;
assert(!fuse_write_admit(1048576)&&credit&&sent[42]==4&&sent[43]==1&&!waits);efs_buf_unreserve();
/* two lost files and nothing else: two drains of each */
drain_rc=EFS_ERR_IO;last_ino=43;lost_below=44;memset(sent,0,sizeof(sent));available=0;now=1;lost_before=drains;
assert(fuse_write_admit(1048576)==-EIO&&!credit&&sent[42]==2&&sent[43]==2&&drains==lost_before+4);
/* beside a file another writer holds, there is one to free: no second drain */
drain_rc=FUSE_PRESSURE_CONTENDED;lost_below=43;memset(sent,0,sizeof(sent));available=0;now=1;
assert(fuse_write_admit(1048576)==-EIO&&!credit&&sent[42]==1&&sent[43]>1);
drain_rc=EFS_ERR_IO;last_ino=42;lost_below=0;
/* also when that drain used up the call's time: nothing meets the file again */
available=0;expire_drain=1;deadline=200;now=101;lost_before=drains;assert(fuse_write_admit(1048576)==-EIO&&!credit&&now==deadline&&drains==lost_before+1);expire_drain=0;
/* two such files and one that drains without making room: one drain of each lost one, also after a working
 * drain ends the cycle mark, and the errno stays EIO while they are in the way */
drain_rc=0;cohorts_to_free=1000000;last_ino=44;lost_below=44;memset(sent,0,sizeof(sent));now=1;
assert(fuse_write_admit(1048576)==-EIO&&!credit&&now==deadline);
assert(sent[42]==1&&sent[43]==1&&sent[44]>1);
/* the lost file is published by another call and a later drain works: out of time or room is EAGAIN again */
last_ino=43;lost_below=0;unknown_first=1;now=1;assert(fuse_write_admit(1048576)==-EAGAIN&&!credit&&!unknown_first&&first_ino==43&&now==deadline);
/* more lost files than the call remembers (64): no further file is drained. More candidates than a pass has
 * steps, so no pass sees them all and none gets a second drain. */
first_ino=1;last_ino=100;lost_below=101;memset(sent,0,sizeof(sent));lost_before=drains;deadline=3000;now=1;
assert(fuse_write_admit(1048576)==-EIO&&!credit&&now==deadline&&drains==lost_before+64);
for(int i=1;i<=100;i++)assert(sent[i]==(i<=64));
first_ino=last_ino=42;lost_below=0;
starved=0;deadline=0;now=1;
drain_rc=0;cohorts_to_free=1;assert(!fuse_write_admit(1048576)&&credit);efs_buf_unreserve();
available=0;cohorts_to_free=3;int before=drains;
assert(!fuse_write_admit(1048576)&&credit&&drains==before+3&&!whole_drains);efs_buf_unreserve();
expired=1;assert(fuse_write_admit(1)==-EAGAIN&&!credit);
expired=0;available=0;no_dirty=1;deadline=100;now=1;waits=0;
assert(fuse_write_admit(1)==-EAGAIN&&!credit&&waits==1&&now==deadline);
available=0;no_dirty=0;deadline=200;now=101;expire_drain=1;cohorts_to_free=1;
assert(fuse_write_admit(1)==-EAGAIN&&!credit&&now==deadline);
expire_drain=0;available=0;no_dirty=1;deadline=1000;now=1;waits=0;
assert(!fuse_write_admit(1)&&credit&&waits==1&&now<deadline);efs_buf_unreserve();
/* K176, full for good: a write the buffer takes is accepted as before and asks nothing. */
standing=1;available=1;high=1;worker=1;deadline=0;now=1;no_dirty=0;drain_rc=EFS_ERR_QUOTA;before=drains;waits=0;
assert(!fuse_write_admit(1048576)&&credit&&!claims&&drains==before);efs_buf_unreserve();
/* verdict standing, no interval elapsed: ENOSPC before any cache work, nothing sent or waited for */
available=0;due=0;trims=0;
assert(fuse_write_admit(1048576)==-ENOSPC&&!credit&&drains==before&&!claims&&!waits&&!trims);
/* a fenced session is told EIO, not the remembered verdict: with no room, and with room that is gone again */
fenced=1;assert(fuse_write_admit(1048576)==-EIO&&!credit&&drains==before&&!trims);
worker=0;available=1;trim_takes=1;assert(fuse_write_admit(1048576)==-EIO&&!credit&&drains==before);
fenced=0;available=1;assert(fuse_write_admit(1048576)==-ENOSPC&&!credit&&drains==before);worker=1;trim_takes=0;trims=0;
/* interval elapsed: one write drains (asks), the next is answered from memory */
due=1;
assert(fuse_write_admit(1048576)==-ENOSPC&&drains==before+1&&claims==1);
trims=0;
assert(fuse_write_admit(1048576)==-ENOSPC&&drains==before+1&&claims==1&&!waits&&!trims);
/* room returned (the verdict is cleared): writes drain and proceed again */
standing=0;drain_rc=0;cohorts_to_free=1;
assert(!fuse_write_admit(1048576)&&credit&&drains==before+2&&claims==1);efs_buf_unreserve();
/* the asker gives the ask up before it waits */
standing=1;due=1;available=0;high=1;no_dirty=1;releases=0;waits=0;deadline=1000;now=1;
assert(!fuse_write_admit(1)&&credit&&claims==2&&waits==1&&releases==1);efs_buf_unreserve();
const uint64_t mark=efs_client_put_refused();assert(mark==7);
full=1;expired=0;deadline=0;
run_rc=-EAGAIN;assert(admit_caller(1,mark)==-ENOSPC);
run_rc=-EIO;assert(admit_caller(1,mark)==-EIO); /* an I/O error inside the call's time stays one */
expired=1;assert(admit_caller(1,mark)==-EIO); /* final verdict: an EIO of another cause stays one at the deadline too */
run_rc=-ENOMEM;assert(admit_caller(1,mark)==-ENOMEM);
run_rc=-ETIMEDOUT;assert(admit_caller(1,mark)==-ENOSPC);fenced=1;assert(admit_caller(1,mark)==-EIO);fenced=0;
full=0;run_rc=-EIO;assert(admit_caller(1,mark)==-EIO);run_rc=-EAGAIN;assert(admit_caller(1,mark)==-EAGAIN);
/* refused during the call, no final verdict: only the call that ran out of time or room; an EIO that is
 * not a cut exchange stays, also past the deadline */
since=1;run_rc=-EAGAIN;assert(admit_caller(1,mark)==-ENOSPC);
run_rc=-EIO;assert(admit_caller(1,mark)==-EIO);expired=0;assert(admit_caller(1,mark)==-EIO);
fenced=1;run_rc=-EAGAIN;assert(admit_caller(1,mark)==-EAGAIN);fenced=0;since=0;
/* a writer that only waited: every drain finds its file held by another writer */
standing=0;starved=1;available=0;high=1;no_dirty=0;drain_rc=FUSE_PRESSURE_CONTENDED;expired=0;deadline=30000;now=1;
before=drains;assert(fuse_write_admit(1)==-EAGAIN&&drains>before&&!credit&&now==deadline);
run_rc=-EAGAIN;since=1;assert(admit_caller(1,mark)==-ENOSPC);since=0;
/* A cut exchange as the run marks it, under the real caller. */
since=1;expired=1;run_rc=-ETIMEDOUT;assert(admit_caller(1,mark)==-ENOSPC);
fenced=1;assert(admit_caller(1,mark)==-EIO);fenced=0;
since=0;assert(admit_caller(1,mark)==-EIO); /* nothing refused: the mark never leaves */
full=1;assert(admit_caller(1,mark)==-ENOSPC);full=0;
/* Run and caller together. Refused during the call, nothing stored, and the drain's exchange is cut by the
 * call's deadline: ENOSPC. The same exchange lost 1 s before it, or another error as late: EIO. */
since=1;expired=0;starved=0;high=1;no_dirty=0;
#define CUT(drain, at_end, start) (drain_rc=(drain),expire_drain=(at_end),available=0,cohorts_to_free=1,deadline=30000,now=(start))
CUT(EFS_ERR_NET,1,1);assert(admit_real(1,mark)==-ENOSPC&&now==deadline&&!credit);
CUT(EFS_ERR_NET,0,29000);assert(admit_real(1,mark)==-EIO&&now<deadline);
CUT(EFS_ERR_NET,0,29000);assert(fuse_write_admit(1)==-EIO); /* the run marks nothing inside the time */
CUT(-99,1,1);assert(admit_real(1,mark)==-EIO&&now==deadline);
full=1;CUT(-99,1,1);assert(admit_real(1,mark)==-EIO&&now==deadline); /* final verdict, another error at the deadline */
CUT(EFS_ERR_NET,1,1);assert(admit_real(1,mark)==-ENOSPC&&now==deadline);
CUT(EFS_ERR_NET,0,29000);assert(admit_real(1,mark)==-EIO&&now<deadline);full=0;
since=0;CUT(EFS_ERR_NET,1,1);assert(admit_real(1,mark)==-EIO);
/* K172: refused earlier in the call, no final verdict, and this pass starts after the call's end. */
full=0;fenced=0;expired=1;since=1;assert(admit_real(1,mark)==-ENOSPC&&!credit);
since=0;assert(admit_real(1,mark)==-EAGAIN); /* nothing refused since the call began */
since=1;fenced=1;assert(admit_real(1,mark)==-EAGAIN&&!credit);fenced=0;
puts("pressure admission: reserved success, worker failure fallback, real budget refusal, error propagation, deadline, full verdict from memory PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pressure-admission-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=15)
