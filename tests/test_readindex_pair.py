#!/usr/bin/env python3
"""Two fresh admissions precede either send; older rounds cannot cover them."""
from sanitize_env import asan_runtime_available
from pathlib import Path
import os,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('read_proof');hs=csrc.module('raft_host')
a=s.index('int read_proof_read_pair(struct read_proof *rp,uint8_t first,');b=s.index('\n}',a)+2
code=r'''
#include "efs/common.h"
#include "efs/network.h"
#include <stdint.h>
#include <pthread.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <errno.h>
#include <signal.h>
#include <unistd.h>
#define EFS_RAFT_LEADER 2
struct efs_raft {int role,pending,fail,quorum;uint64_t round,term,commit,read_index;};
#define READ_PROOF_NGROUPS 2
struct group_views {int unused;};
struct efs_raft_host;
struct efs_telemetry;
'''+csrc.hblock('read_proof','struct read_proof_slot {','\n};\n')+csrc.hblock('read_proof','struct read_proof {','\n};\n')+csrc.hblock('read_proof','static inline struct read_proof_slot *read_proof_slot_of(','\n}\n')+r'''
/* the host fixture; its read_proof's group-view pointer points back at the host so a stub can find it */
struct efs_raft_host {struct read_proof rp;pthread_mutex_t mu;struct efs_raft core[3];int absent;};
struct host_read_admission {uint64_t want,round,term;};
struct host_view {int has,role;uint64_t commit,term,read_round;};
static int begun,waits,scalar,kicks,wait_error;
static uint64_t expected[3],expected_want[3];
static int late_commit,regressed,view_mode;
static __thread uint64_t deadline;
static pthread_mutex_t overlap_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t overlap_cv=PTHREAD_COND_INITIALIZER;
static int overlap,remote_entered;
static void wait_for_remote(void){
 struct timespec end;clock_gettime(CLOCK_REALTIME,&end);end.tv_sec+=2;
 pthread_mutex_lock(&overlap_mu);
 while(!remote_entered)assert(pthread_cond_timedwait(&overlap_cv,&overlap_mu,&end)!=ETIMEDOUT);
 pthread_mutex_unlock(&overlap_mu);
}
uint64_t efs_net_deadline_ms(void){return deadline;}
void efs_net_set_deadline_ms(uint64_t value){deadline=value;}
static uint64_t efs_raft_read_round(struct efs_raft*r){return r->round;}
static int efs_raft_read_begin(struct efs_raft*r){begun++;if(r->fail)return r->fail;r->read_index=r->commit;r->round++;r->pending=1;r->quorum=0;return 0;}
int read_proof_begin(struct read_proof *rp,uint8_t group,struct efs_raft *r);
static void host_view_get(struct group_views *gv,uint8_t g,struct host_view *v){
 struct efs_raft_host *h=(struct efs_raft_host *)gv;
 v->has=h->absent!=g+1;v->role=h->core[g].role;v->term=h->core[g].term;v->commit=h->core[g].commit;v->read_round=h->core[g].round;
 if(g==2 && late_commit){
  assert(!read_proof_begin(&h->rp,0,&h->core[0]));assert(!read_proof_begin(&h->rp,2,&h->core[2]));
  if(late_commit==2)h->core[0].quorum=h->core[2].quorum=1;
  h->core[0].commit+=10;h->core[2].commit+=10;late_commit=0;
 }
 if(view_mode==1)v->has=0;
 if(view_mode==2)v->role=0;
 if(view_mode==3)v->term--;
 if(g==2 && regressed){h->core[2].commit--;regressed=0;}
}
static void read_proof_host_kick(struct efs_raft_host*h){(void)h;kicks++;}
static void __attribute__((unused)) read_proof_host_start(struct efs_raft_host*h){(void)h;}
int read_proof_read(struct read_proof*rp,uint8_t g,int*hint){(void)hint;
 if(overlap){
  assert(g==2 && deadline==777 && rp->rp_slot[0].ri_request==8 && kicks==1);
  pthread_mutex_lock(&overlap_mu);remote_entered=1;pthread_cond_broadcast(&overlap_cv);pthread_mutex_unlock(&overlap_mu);
 }
 __atomic_add_fetch(&scalar,1,__ATOMIC_RELAXED);return wait_error;
}
static int host_read_index_admitted(struct read_proof*rp,uint8_t g,int*hint,const struct host_read_admission*a,uint64_t *proof,int proof_only){assert(!proof && !proof_only);struct efs_raft_host *h=(struct efs_raft_host*)rp->rp_gv;
 (void)hint;assert(a->round==expected[g]+1 && a->term==h->core[g].term && a->want==expected_want[g]);
 /* Both rounds must already be requested from
  * the pump before the first wait. */
 assert(read_proof_slot_of(&h->rp,g)->ri_request>=a->round);
 if(h->core[0].role==2 && h->core[2].role==2)
  assert(h->rp.rp_slot[0].ri_request && h->rp.rp_slot[1].ri_request);
 if(overlap)wait_for_remote();
 waits++;return wait_error;
}
''' + s[s.index('/* h->mu held. Raise ri_begun'):s.index('/* h->mu held, cores[i] the core')] + (root/'src/server/read_index_pair_remote.h').read_text() + s[a:b]+r'''
static int host_read_index_pair(struct efs_raft_host*h,uint8_t a,uint8_t b,int*hint){return read_proof_read_pair(&h->rp,a,b,hint);}
static void host_need_both(uint8_t groups[2]){groups[0]=0;groups[1]=2;}
static int host_hosts(struct efs_raft_host*h,uint8_t g){return h->absent!=g+1;}
static int host_pick_peer(struct efs_raft_host*h,const uint8_t*g,unsigned n,int avoid){(void)h;assert(g[0]==0 && g[1]==2 && n==2 && avoid==-1);return 7;}
static int host_hint_peer(struct efs_raft_host*h,const uint8_t*g,int n){return host_pick_peer(h,g,(unsigned)n,-1);}
''' + hs[hs.index('static int host_append_authority('):hs.index('\n}',hs.index('static int host_append_authority('))+2]+r'''
static void reset(struct efs_raft_host*h){
 h->absent=0;h->core[0]=(struct efs_raft){.role=2,.round=7,.term=11,.commit=40,.read_index=40};
 h->core[2]=(struct efs_raft){.role=2,.round=17,.term=21,.commit=90,.read_index=90};
 expected[0]=7;expected[2]=17;expected_want[0]=40;expected_want[2]=90;late_commit=regressed=view_mode=0;begun=waits=scalar=kicks=wait_error=0;
 h->rp.rp_slot[0]=(struct read_proof_slot){.rp_group=0};h->rp.rp_slot[1]=(struct read_proof_slot){.rp_group=2};
}
int main(void){struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER};int hint=-1;h.rp.rp_gv=(struct group_views*)&h;h.rp.rp_host=&h;
 /* Lock-free admission from the view and ri_begun; the pump
  * starts the requested rounds, so this RPC begins nothing itself. */
 reset(&h);
 assert(!host_read_index_pair(&h,0,2,&hint) && waits==2 && !begun && kicks==2);
 assert(h.rp.rp_slot[0].ri_request==8 && h.rp.rp_slot[1].ri_request==18);
 assert(!pthread_mutex_trylock(&h.mu));pthread_mutex_unlock(&h.mu);
 /* Rounds begun after the first view but before admission cannot cover
  * this RPC; its floor is the commit seen before them. */
 reset(&h);late_commit=1;expected[0]=8;expected[2]=18;
 assert(!host_read_index_pair(&h,0,2,&hint) && waits==2 && begun==2);
 assert(h.core[0].commit==50 && h.core[2].commit==100 && h.rp.rp_slot[0].ri_request==9 && h.rp.rp_slot[1].ri_request==19);
 /* Split leadership: request the local round, prove the remote group,
  * then wait for the local proof. */
 reset(&h);h.core[2].role=0;overlap=1;remote_entered=0;deadline=777;
 assert(!host_read_index_pair(&h,0,2,&hint) && scalar==1 && waits==1 && !begun && h.rp.rp_slot[0].ri_request==8 && !h.rp.rp_slot[1].ri_request);
 overlap=0;assert(remote_entered && deadline==777);
 reset(&h);h.core[0].role=0;wait_error=EFS_ERR_NOT_PRIMARY;
 assert(host_read_index_pair(&h,0,2,&hint)==EFS_ERR_NOT_PRIMARY && scalar==1 && !waits && h.rp.rp_slot[1].ri_request==18);
 reset(&h);h.absent=3;assert(!host_read_index_pair(&h,0,2,&hint) && scalar==2 && !waits && !h.rp.rp_slot[0].ri_request);
 reset(&h);view_mode=1;assert(!host_read_index_pair(&h,0,2,&hint) && scalar==2 && !waits);
 reset(&h);h.rp.rp_slot[1].ri_begun=UINT64_MAX-1;
 assert(host_read_index_pair(&h,0,2,&hint)==EFS_ERR_BUSY && !waits && !h.rp.rp_slot[0].ri_request);
 reset(&h);wait_error=EFS_ERR_NOT_PRIMARY;
 assert(host_read_index_pair(&h,0,2,&hint)==EFS_ERR_NOT_PRIMARY && waits==1);
 /* host_append_authority: an absent group refuses with the peer hint and requests nothing; both led: both rounds requested, none begun. */
 reset(&h);h.absent=3;
 assert(host_append_authority(&h,&hint)==EFS_ERR_NOT_PRIMARY && hint==7 && !begun && !scalar);
 reset(&h);assert(!host_append_authority(&h,&hint) && !begun && waits==2);
 /* A second RPC after the pump began both rounds needs the newer rounds. */
 reset(&h);assert(!host_read_index_pair(&h,0,2,&hint) && waits==2 && !begun);
 assert(!read_proof_begin(&h.rp,0,&h.core[0]) && !read_proof_begin(&h.rp,2,&h.core[2]));
 expected[0]=8;expected[2]=18;
 assert(!host_read_index_pair(&h,0,2,&hint) && waits==4 && h.rp.rp_slot[0].ri_request==9 && h.rp.rp_slot[1].ri_request==19);
 /* Pending rounds and completed quorums: the RPC begins nothing, it waits for the rounds after ri_begun. */
 reset(&h);h.core[0].pending=h.core[2].pending=1;
 assert(!host_read_index_pair(&h,0,2,&hint) && !begun && waits==2 && h.rp.rp_slot[0].ri_request==8);
 reset(&h);h.core[0].pending=h.core[2].pending=1;h.core[0].quorum=h.core[2].quorum=1;
 assert(!host_read_index_pair(&h,0,2,&hint) && !begun && waits==2 && h.rp.rp_slot[1].ri_request==18 && h.core[0].quorum);
 /* The same group twice is one scalar read; a mixed pair with a pending local round still begins nothing. */
 reset(&h);assert(!host_read_index_pair(&h,2,2,&hint));assert(scalar==1 && !begun && !waits);
 reset(&h);h.core[2].role=0;h.core[0].pending=1;
 assert(!host_read_index_pair(&h,0,2,&hint) && !begun && scalar==1 && waits==1);
 assert(host_read_pair_count==8); /* same existing bounded helper pool */
 /* Saturation must consume the saved admission in the old loop, no new scalar
  * first-group admission and no helper borrow. */
 for(unsigned i=0;i<host_read_pair_count;i++)host_read_pair_workers[i].busy=1;
 reset(&h);h.core[2].role=0;assert(!host_read_index_pair(&h,0,2,&hint) && waits==1 && scalar==1);
 reset(&h);h.core[2].role=0;wait_error=EFS_ERR_NOT_PRIMARY;
 assert(host_read_index_pair(&h,0,2,&hint)==EFS_ERR_NOT_PRIMARY && waits==1 && !scalar);
 for(unsigned i=0;i<host_read_pair_count;i++)host_read_pair_workers[i].busy=0;
 /* Mixed leadership with a saturated led group refuses BUSY: nothing requested, no scalar read. */
 reset(&h);h.core[2].role=0;h.core[0].round=UINT64_MAX;
 assert(host_read_index_pair(&h,0,2,&hint)==EFS_ERR_BUSY && !begun && !scalar && !waits && !h.rp.rp_slot[0].ri_request);
 /* Group 0 follower, group 2 led: group 0 reads scalar, group 2 waits on its requested round. */
 reset(&h);h.core[0].role=0;
 assert(!host_read_index_pair(&h,0,2,&hint) && scalar==1 && waits==1 && !begun && h.rp.rp_slot[1].ri_request==18 && !h.rp.rp_slot[0].ri_request);
 /* An absent group with a scalar read error returns that error after one scalar read. */
 reset(&h);h.absent=3;wait_error=EFS_ERR_NOT_PRIMARY;
 assert(host_read_index_pair(&h,0,2,&hint)==EFS_ERR_NOT_PRIMARY && scalar==1 && !begun && !waits);
 /* Neither group led here: overlapped remote proofs. */
 reset(&h);h.core[0].role=h.core[2].role=0;
 assert(!host_read_index_pair(&h,0,2,&hint) && scalar==2 && !begun && !waits);
 reset(&h);view_mode=2;assert(!host_read_index_pair(&h,0,2,&hint) && scalar==2 && !waits);
 assert(!pthread_mutex_trylock(&h.mu));pthread_mutex_unlock(&h.mu);pthread_mutex_destroy(&h.mu);
 puts("ReadIndex pair: view-based admissions, pending rounds, independent requests, routing, overflow and failures PASS");
}
'''
# The actual waiter consumes the captured admission rather than admitting
# after a concurrently sent probe; it retains term/quorum/apply predicates.
a=s.index('static int host_read_index_admitted(');b=s.index('\n}',a)
body=s[a:b]
assert 'round=admission->round;admitted_term=admission->term' in body
assert 'if (v.term != admitted_term)' in body
assert 'host_view_covers(&v, want, round, admitted_term)' in body
# A control must abort. Its core goes to the host's crash handler (apport takes 1 s alone, one at a time),
# which outlived the 5 s bound when several controls aborted together: leave through the handler instead.
def no_core(text):
 assert text.count('int main(void){')==1
 return text.replace('int main(void){','static void no_core(int sig){(void)sig;_exit(134);}\nint main(void){signal(SIGABRT,no_core);')
with tempfile.TemporaryDirectory(prefix='efs-read-pair-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 # make leak-check sets EFS_LEAK_WRAP (memcheck) and skips the ASan build.
 wrap=shlex.split(os.environ.get('EFS_LEAK_WRAP',''))
 subprocess.run([*wrap,str(p.with_suffix(''))],check=True)
 if not wrap and asan_runtime_available():
  sanitized=Path(d)/'sanitized'
  subprocess.run(['cc','-std=gnu11','-pthread','-fsanitize=address,undefined','-fno-omit-frame-pointer','-I'+str(root/'include'),str(p),'-o',str(sanitized)],check=True)
  subprocess.run([str(sanitized)],check=True)
  print("ASan/UBSan execution PASS")
 # Remove only the new mixed dispatch from the actual compiled interface.
 # The old serialized path must fail the follower-progress barrier, bounded.
 mixed=code.index('    /* The first leader\'s exact admission/request already exists.')
 end=code.index('    for(unsigned i=0;i<2;i++){\n        rc=lead[i]?host_read_index_admitted',mixed)
 old_pair=Path(d)/'serialized-mixed.c';old_pair.write_text(no_core(code[:mixed]+code[end:]))
 subprocess.run(['cc','-std=gnu11','-pthread','-I'+str(root/'include'),str(old_pair),'-o',str(old_pair.with_suffix(''))],check=True)
 old_result=subprocess.run([str(old_pair.with_suffix(''))],capture_output=True,timeout=5)
 assert old_result.returncode!=0 and b'ETIMEDOUT' in old_result.stderr, 'serialized mixed path did not fail the concurrency oracle'
 print('Original serialized mixed path: bounded follower-progress assertion FAIL as expected')
 negative=Path(d)/'late-round.c'
 old='uint64_t begun=__atomic_load_n(&g->ri_begun,__ATOMIC_SEQ_CST);'
 assert old in code
 negative.write_text(no_core(code.replace(old,'uint64_t begun=v->read_round;')))
 subprocess.run(['cc','-std=gnu11','-pthread','-I'+str(root/'include'),str(negative),'-o',str(negative.with_suffix(''))],check=True)
 result=subprocess.run([str(negative.with_suffix(''))],capture_output=True)
 assert result.returncode != 0, 'unpublished-begin negative unexpectedly passed'
 print('ReadIndex paired floor: lock-free server admission, unknown/follower fallback and unpublished-begin negative PASS')
