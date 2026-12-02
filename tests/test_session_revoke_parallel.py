#!/usr/bin/env python3
"""A11 finding 1: the revoke coordinator runs per-shard steps in parallel.

Compiles src/common/session_revoke.c against a thread-safe fake owner with
1500 touched shards and checks, for parallel=16 and parallel=0 (caller only):
- every shard gets FENCE_LOC before its ACK, every ACK precedes FINISH and
  every cleanup follows FINISH, each step exactly once per shard; FENCE_LOC
  and ACK carry one bitmap word's shards of one Raft group (odd or even);
- parallel=16 really overlaps steps (more than one in flight) and is faster
  than serial when each step costs a commit latency; parallel=0 never
  leaves the calling thread;
- progress reaches done == total for both stages;
- cleanup asks one probe per word and group and cleans only the shards
  it does not prove empty; a failed probe cleans every shard;
- a failed FENCE_LOC stops the stage (no FINISH, phase participant-floor), a
  failed cleanup names its shard (phase cleanup), never a completed revoke;
  after either, and after an unknown outcome (also one that ends the budget
  after a certified wait), no further unit starts;
- K205: a cleanup shard the server keeps refusing (certified BUSY) does not
  stop the others: every other shard is cleaned, the first refused shard is
  named, all of them are reported, and only the first is waited for.
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import cflags, timeout, wrap  # noqa: E402
root = Path(__file__).resolve().parents[1]
code = r'''
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "efs/session.h"
#include "efs/session_revoke.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
static __thread uint64_t deadline;
static __thread int spent; /* the running cleanup call has used its budget */
void efs_net_set_deadline_ms(uint64_t d){deadline=d;spent=0;}
uint64_t efs_net_deadline_ms(void){return deadline;}
int efs_net_remaining_ms(int cap){(void)cap;return spent?0:1000;}
uint32_t efs_kv_session_shard(const uint8_t *u){(void)u;return 3;}
#define N 600
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_t caller;
static unsigned fenced[EFS_SESSION_BITS],acked[EFS_SESSION_BITS],cleaned[EFS_SESSION_BITS][2];
static unsigned probe_fail,probes,inflight,maxflight,finished,foreign,step_us=10,fail_fence,fail_clean,progress_fence,progress_clean;
static unsigned refuse_all,refused_calls[EFS_SESSION_BITS],failed_once,after_fail,uncertified;
static unsigned late; /* the second attempt, at the end of the budget: 1 gets no answer, 2 an uncertified BUSY */
static uint32_t refuse[2]={EFS_SESSION_BITS,EFS_SESSION_BITS};
static int refusing(uint32_t sh){return refuse_all||sh==refuse[0]||sh==refuse[1];}
static unsigned res_refused;
static unsigned cur_epoch=2,older_owed=EFS_SESSION_BITS,probe_epochs[8]; /* K233: epochs before the one the fence ends */
static uint32_t shard_of(unsigned i){return (i*7u)%EFS_SESSION_BITS;}
static int touched(uint32_t sh){for(unsigned i=0;i<N;i++)if(shard_of(i)==sh)return 1;return 0;}
static uint32_t rd32(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static void enter(void)
{
    pthread_mutex_lock(&mu);
    if(!pthread_equal(pthread_self(),caller))foreign++;
    if(++inflight>maxflight)maxflight=inflight;
    pthread_mutex_unlock(&mu);
    if(step_us)usleep(step_us);
}
static void leave(void){pthread_mutex_lock(&mu);inflight--;pthread_mutex_unlock(&mu);}
static int submit(void *ctx,const uint8_t *p,uint32_t n,struct efs_msg_raft_mkfs_reply *r)
{
    (void)ctx;memset(r,0,sizeof(*r));r->leader_hint=-1;
    if(p[1]==EFS_MD_REQ_SESSION_CLEANUP_PROBE) {
        /* Shards with sh%5==0 still owe cleanup; the rest are proven empty. */
        uint32_t word=rd32(p+22);uint64_t mask=(uint64_t)rd32(p+26)<<32|rd32(p+30);
        uint32_t pe=rd32(p+18);assert(n==1+EFS_MD_SESSION_CLEANUP_PROBE_LEN&&pe>=1&&pe<cur_epoch&&mask);
        enter();pthread_mutex_lock(&mu);assert(finished);probes++;probe_epochs[pe]++;pthread_mutex_unlock(&mu);leave();
        if(probe_fail)return r->rc=EFS_ERR_BUSY;
        for(unsigned b=0;b<64;b++)if(mask>>b&1&&(pe==cur_epoch-1?(word*64+b)%5==0:word*64+b==older_owed))r->salt|=1ull<<b;
        return r->rc=EFS_OK;
    }
    if(p[1]==EFS_MD_REQ_SESSION_APPEND_NEXT) {
        uint32_t sh=rd32(p+22);assert(rd32(p+18)>=1&&rd32(p+18)<cur_epoch);enter();pthread_mutex_lock(&mu);
        assert(finished&&touched(sh)&&cleaned[sh][0]==1&&!cleaned[sh][1]);
        after_fail+=failed_once;
        if(refusing(sh)) {
            /* Another session's OPEN append, certified a no-op; the budget ends on the second attempt. */
            if(++refused_calls[sh]>=2)spent=1;
            if(uncertified||(late==2&&refused_calls[sh]==2)){r->index=5;failed_once=1;}
            if(late==1&&refused_calls[sh]==2){failed_once=1;pthread_mutex_unlock(&mu);leave();return r->rc=EFS_ERR_NET;}
            pthread_mutex_unlock(&mu);leave();
            r->salt=EFS_MD_SESSION_APPEND_WAIT_OPEN; /* even an uncertified BUSY may carry a certified-looking salt */
            return r->rc=EFS_ERR_BUSY;
        }
        cleaned[sh][1]++;
        pthread_mutex_unlock(&mu);leave();r->salt=1;return r->rc=EFS_OK;
    }
    assert(p[1]==EFS_MD_CMD_SESSION);
    switch(p[2]) {
    case EFS_MD_SESS_BEGIN: return r->rc=EFS_OK;
    case 0: {
        uint32_t sh=rd32(p+19);
        if(sh==3){r->salt=(uint64_t)(finished?EFS_SESSION_ACTIVE:EFS_SESSION_FENCING)<<32|cur_epoch;return EFS_OK;}
        assert(sh>=EFS_SESSION_BITS);
        for(unsigned b=0;b<64;b++)if(touched((sh-EFS_SESSION_BITS)*64+b))r->salt|=1ull<<b;
        return EFS_OK;
    }
    case EFS_MD_SESS_STORAGE_FENCE: return r->rc=EFS_OK;
    case EFS_MD_SESS_FENCE_LOC: {
        uint32_t word=rd32(p+23);uint64_t mask=(uint64_t)rd32(p+27)<<32|rd32(p+31);
        assert(n==1+EFS_MD_SESS_FENCE_LOC_LEN&&rd32(p+19)==cur_epoch&&mask);
        /* One group per FENCE_LOC: only odd or only even shards. */
        assert(!(mask&0x5555555555555555ull)||!(mask&0xaaaaaaaaaaaaaaaaull));
        enter();pthread_mutex_lock(&mu);int fail=0;
        after_fail+=failed_once;
        for(unsigned b=0;b<64;b++)if(mask>>b&1){
            uint32_t sh=word*64+b;assert(touched(sh)&&!fenced[sh]&&!finished);fenced[sh]++;
            fail|=fail_fence&&sh==shard_of(N/2);
        }
        failed_once|=fail;
        pthread_mutex_unlock(&mu);leave();
        return r->rc=fail?EFS_ERR_IO:EFS_OK;
    }
    case EFS_MD_SESS_ACK: {
        uint32_t word=rd32(p+23);uint64_t mask=(uint64_t)rd32(p+27)<<32|rd32(p+31);
        assert(n==1+EFS_MD_SESS_ACK_LEN&&rd32(p+19)==cur_epoch&&mask);
        enter();pthread_mutex_lock(&mu);
        for(unsigned b=0;b<64;b++)if(mask>>b&1){
            uint32_t sh=word*64+b;assert(fenced[sh]==1&&!acked[sh]);acked[sh]++;
        }
        pthread_mutex_unlock(&mu);leave();
        return r->rc=EFS_OK;
    }
    case EFS_MD_SESS_FINISH:
        pthread_mutex_lock(&mu);
        for(unsigned i=0;i<N;i++)assert(acked[shard_of(i)]==1);
        assert(!inflight);finished=1;pthread_mutex_unlock(&mu);return r->rc=EFS_OK;
    case EFS_MD_SESS_LEASE_LOCK_NEXT: {
        uint32_t sh=rd32(p+23);assert(rd32(p+19)>=1&&rd32(p+19)<cur_epoch);enter();pthread_mutex_lock(&mu);
        assert(finished&&touched(sh)&&!cleaned[sh][0]);cleaned[sh][0]++;
        int fail=fail_clean&&sh==shard_of(N/3);after_fail+=failed_once;failed_once|=fail;
        pthread_mutex_unlock(&mu);leave();
        if(fail)return r->rc=EFS_ERR_NET;
        r->salt=1;return r->rc=EFS_OK;
    }
    }
    assert(!"unexpected request");return EFS_ERR_INVAL;
}
static void progress(void *ctx,const char *stage,uint32_t done,uint32_t total)
{
    (void)ctx;assert(total==N&&done>=1&&done<=N);
    pthread_mutex_lock(&mu);
    unsigned *top=strcmp(stage,"cleanup")?&progress_fence:&progress_clean;
    if(done>*top)*top=done;
    pthread_mutex_unlock(&mu);
}
static struct efs_session_revoke_result lr;
static int todo_has(uint32_t sh){return lr.todo[sh/64]>>(sh%64)&1;}
static const char *report_text(void)
{
    static char text[16384];uint8_t uuid[16]={9};
    FILE *f=tmpfile();assert(f);
    efs_session_revoke_report(f,"efs: ",uuid,&lr);
    fflush(f);rewind(f);size_t n=fread(text,1,sizeof(text)-1,f);text[n]=0;fclose(f);
    return text;
}
static double run(unsigned parallel,int expect,const char *phase,uint32_t shard)
{
    memset(fenced,0,sizeof(fenced));memset(acked,0,sizeof(acked));memset(cleaned,0,sizeof(cleaned));
    inflight=maxflight=finished=foreign=progress_fence=progress_clean=probes=0;memset(probe_epochs,0,sizeof(probe_epochs));caller=pthread_self();
    failed_once=after_fail=0;memset(refused_calls,0,sizeof(refused_calls));
    uint8_t uuid[16]={9};
    const struct efs_session_rpc rpc={NULL,submit,parallel,progress};
    struct efs_session_revoke_result res;
    struct timespec a,b;clock_gettime(CLOCK_MONOTONIC,&a);
    int rc=efs_session_revoke(&rpc,uuid,&res);
    clock_gettime(CLOCK_MONOTONIC,&b);
    if(rc!=expect)fprintf(stderr,"rc=%d phase=%s\n",rc,res.phase);
    assert(rc==expect&&res.ntouch==N);
    if(expect)assert(res.last.rc==(late==1?EFS_ERR_NET:expect)); /* later workers must not overwrite the failing reply */
    if(phase)assert(!strcmp(res.phase,phase)&&(shard==EFS_SESSION_BITS||res.shard==shard));
    if(parallel<=1)assert(!after_fail); /* a stop takes no further step */
    unsigned want_left=0,waited=0;
    for(unsigned i=0;i<N;i++) {
        uint32_t sh=shard_of(i);
        int left=!uncertified&&!late&&refusing(sh);
        assert((res.left[sh/64]>>(sh%64)&1)==(unsigned)left);
        if(!left)continue;
        want_left++;waited+=refused_calls[sh]==2;
        assert(cleaned[sh][0]==1&&!cleaned[sh][1]&&refused_calls[sh]>=1&&refused_calls[sh]<=2);
    }
    assert(res.refused==want_left);res_refused=res.refused;lr=res;
    /* K205: a shard the stopped stage left unfinished (never taken, or stopped at by another worker) is listed, never the stop's shard or a refused one. */
    unsigned nu=0;
    for(unsigned w=0;w<EFS_SESSION_BITS/64;w++)nu+=__builtin_popcountll(res.todo[w]);
    assert(res.unfinished==nu&&(!nu||!strcmp(res.phase,"cleanup")));
    for(unsigned i=0;i<N;i++)if(todo_has(shard_of(i)))assert(shard_of(i)!=res.shard&&!(res.left[shard_of(i)/64]>>(shard_of(i)%64)&1));
    if(expect&&!strcmp(res.phase,"cleanup")) {
        /* no answer after a certified wait says outcome-unknown and names the wait; an uncertified BUSY names itself */
        assert(late==1?!strcmp(res.reason,"outcome-unknown")&&!strcmp(res.waited,"append-open-by-other-session"):!*res.waited);
        if(late==2||uncertified)assert(!strcmp(res.reason,"uncertified-busy"));
    } else assert(!*res.waited&&!nu);
    if(want_left&&!fail_clean&&cur_epoch==2) { /* at epoch 3 the stop is in epoch 1: the shards owed at epoch 2 are not reached */
        /* Every other shard is clean; at one worker only the first refusal is waited for. */
        for(unsigned i=0;i<N;i++)if(!refusing(shard_of(i)))assert(cleaned[shard_of(i)][0]==1&&cleaned[shard_of(i)][1]==1);
        assert(!strcmp(res.reason,"append-open-by-other-session")&&progress_clean<N);
        assert(waited>=1&&waited<=(parallel<=1?1:parallel));
        if(parallel<=1)assert(refused_calls[res.shard]==2);
    }
    if(!expect) {
        assert(res.state==EFS_SESSION_ACTIVE&&progress_fence==N&&progress_clean==N);
        for(unsigned i=0;i<N;i++) {
            unsigned want=probe_fail||shard_of(i)%5==0||shard_of(i)==older_owed;
            assert(cleaned[shard_of(i)][0]==want&&cleaned[shard_of(i)][1]==want);
        }
        assert(probes>=N/64&&probes<=(cur_epoch-1)*2*(EFS_SESSION_BITS/64)); /* one per word and group, per epoch */
        for(unsigned e=1;e<cur_epoch;e++)assert(probe_epochs[e]>=N/64); /* K233: every earlier epoch is asked */
        unsigned owed=0;for(unsigned i=0;i<N;i++)owed+=probe_fail||shard_of(i)%5==0||shard_of(i)==older_owed;
        assert(res.cleaned==owed&&res.probe_failed==(probe_fail?probes:0));
    }
    if(parallel<=1)assert(!foreign&&maxflight==1);
    else assert(maxflight>1&&maxflight<=parallel);
    assert(deadline==0);
    return (b.tv_sec-a.tv_sec)+(b.tv_nsec-a.tv_nsec)/1e9;
}
int main(void)
{
    run(16,EFS_OK,NULL,0);
    run(0,EFS_OK,NULL,0);
    fail_fence=1;run(16,EFS_ERR_IO,"participant-floor",0);assert(!finished);
    run(0,EFS_ERR_IO,"participant-floor",0);assert(!finished);fail_fence=0;
    probe_fail=1;run(16,EFS_OK,NULL,0);run(0,EFS_OK,NULL,0);
    fail_clean=1;run(16,EFS_ERR_NET,"cleanup",shard_of(N/3));
    run(0,EFS_ERR_NET,"cleanup",shard_of(N/3));fail_clean=0;
    /* K205: shard 21 is the second of five in the first unit (word 0, odd); shard_of(N/3) is in a far later one. */
    assert(touched(7)&&touched(21)&&touched(35));
    refuse[0]=21;refuse[1]=shard_of(N/3);
    run(0,EFS_ERR_BUSY,"cleanup",21);assert(refused_calls[21]==2&&refused_calls[refuse[1]]==1&&!lr.unfinished);
    {   /* the stop line names the first refused shard: the lines name the uuid and the other shard once */
        const char *t=report_text();char want[192];
        assert(!strstr(t,"shard=21 (")&&!strstr(t,"unfinished"));
        snprintf(want,sizeof(want),"efs: session cleanup refused: uuid=09000000000000000000000000000000 epoch=%u shard=%u (",lr.old_epoch,refuse[1]);
        assert(strstr(t,want));
    }
    run(16,EFS_ERR_BUSY,"cleanup",EFS_SESSION_BITS);
    refuse_all=1;run(0,EFS_ERR_BUSY,"cleanup",7);run(16,EFS_ERR_BUSY,"cleanup",EFS_SESSION_BITS);refuse_all=0;
    /* A failure that stops the stage is what is reported, with the refused shard still listed. */
    refuse[1]=EFS_SESSION_BITS;
    fail_clean=1;run(0,EFS_ERR_NET,"cleanup",shard_of(N/3));assert(res_refused==1);fail_clean=0;
    /* A BUSY that is no certificate may have changed something: it stops the stage. */
    uncertified=1;
    run(0,EFS_ERR_BUSY,"cleanup",21);run(16,EFS_ERR_BUSY,"cleanup",21);
    uncertified=0;
    /* So does a budget that ends on either after a certified wait: the first of two such shards stops the stage. */
    refuse[1]=shard_of(N/3);
    for(late=1;late<=2;late++) {
        run(0,EFS_ERR_BUSY,"cleanup",21);assert(!res_refused&&refused_calls[21]==2&&!refused_calls[refuse[1]]);
        assert(todo_has(refuse[1])&&todo_has(35)&&!todo_has(21)&&lr.unfinished>1); /* one worker: the shards after 21 */
        {   char want[192];const char *t=report_text();
            snprintf(want,sizeof(want),"session cleanup unfinished: uuid=09000000000000000000000000000000 epoch=%u shards=%u list=",lr.old_epoch,lr.unfinished);
            assert(strstr(t,want)&&strstr(t,",35,")&&strstr(t,"; resume each with cleanup-leases and cleanup-appends"));
        }
        run(16,EFS_ERR_BUSY,"cleanup",EFS_SESSION_BITS);assert(!res_refused);
    }
    late=0;refuse[0]=refuse[1]=EFS_SESSION_BITS;probe_fail=0;
    /* K233: a session fenced twice: the rows of epoch 1 (left by a fence that stopped) are cleaned by the fence that ends
     * epoch 2, and the report names the oldest epoch that stops. */
    cur_epoch=3;older_owed=7;run(16,EFS_OK,NULL,0);run(0,EFS_OK,NULL,0);
    refuse[0]=7;run(0,EFS_ERR_BUSY,"cleanup",7);assert(lr.old_epoch==1&&cleaned[7][0]==1&&probe_epochs[2]==0);refuse[0]=EFS_SESSION_BITS;
    cur_epoch=2;older_owed=EFS_SESSION_BITS;
    /* One commit latency per step: 100 us x 4 steps x 600 shards. */
    step_us=100;
    probe_fail=1;double serial=run(1,EFS_OK,NULL,0),parallel=run(16,EFS_OK,NULL,0);probe_fail=0;
    printf("serial %.2f s, parallel(16) %.2f s\n",serial,parallel);
#ifndef EFS_INSTRUMENTED
    /* The speed ratio holds natively only: memcheck serialises threads and
     * the sanitizers slow each step unevenly. The overlap check in run()
     * (maxflight>1) is what the instrumented gates keep. */
    assert(parallel*4<serial);
#endif
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-revoke-parallel-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = p.with_suffix('')
    instrumented = ['-DEFS_INSTRUMENTED=1'] if wrap() or cflags() else []
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                   *cflags(), *instrumented, '-I' + str(root / 'include'), str(p), str(root / 'src/common/session_revoke.c'),
                   '-pthread', '-o', str(exe)], check=True)
    r = subprocess.run(wrap() + [str(exe)], capture_output=True, text=True, timeout=timeout(120))
    if r.returncode != 0:
        raise SystemExit('revoke harness rc=%d\n%s\n%s' % (r.returncode, r.stdout[-3000:], r.stderr[-3000:]))
    out = r.stdout
print(out.strip())
print('session revoke: parallel per-shard stages keep FENCE_LOC<ACK<FINISH<cleanup, '
      'stop on the first failure, go on past a refused cleanup shard and report progress PASS')
