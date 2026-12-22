#!/usr/bin/env python3
"""Exercise the actual management cleanup loop with definite/ambiguous results."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=Path(os.environ.get('EFS_CLEANUP_CLIENT_SOURCE',root/'src/common/session_revoke.c')).read_text()
a=s.index('int efs_session_cleanup_bounded(')
f=s[a:s.index('\n}',a)+2]
new_reason_api='uint64_t *last_wait_reason' in f
f=f.replace('int efs_session_cleanup_bounded(', 'int cleanup_under_test(', 1)
server=csrc.module('raft_host','EFS_CLEANUP_SERVER_SOURCE')
start=server.index('    if (clen>=2 && cmd[0]==EFS_MD_CMD_SESSION && cmd[1]==EFS_MD_SESS_LEASE_LOCK_NEXT) {')
end=server.index('    } else if (clen>=2 && cmd[0]==EFS_MD_CMD_SESSION && cmd[1]==EFS_MD_SESS_LEASE_LOCK_BATCH)',start)
route=server[start:end]+'    }\n'
c=r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/session.h"
#include "efs/session_revoke.h"
#include <assert.h>
#include <string.h>
#include <time.h>
#include <stdio.h>
#include <stdarg.h>
void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
static unsigned calls, mode, append_mode;
static int tick;
static uint64_t deadline;
static unsigned waits;
static int once;
static uint64_t efs_net_deadline_ms(void){return deadline;}
static void efs_net_set_deadline_ms(uint64_t value){deadline=value;}
static int efs_net_remaining_ms(int cap){int remaining=(int)deadline-tick*1000;return remaining<cap?remaining:cap;}
static int usleep(unsigned n){assert(n==50000);waits++;tick++;return 0;}
static int fake_clock(clockid_t id,struct timespec *t)
{assert(id==CLOCK_MONOTONIC);t->tv_sec=tick;t->tv_nsec=0;return 0;}
#define clock_gettime fake_clock
static unsigned efs_raft_shard_group(unsigned s){assert(s==7);return 2;}
static void wr32be_sess(uint8_t *p,uint32_t n){for(unsigned i=0;i<4;i++)p[i]=n>>(24-8*i);}
static void sess_pack_hdr(uint8_t *p,uint8_t g,uint8_t sub,const uint8_t *uuid)
{p[0]=g;p[1]=EFS_MD_CMD_SESSION;p[2]=sub;memcpy(p+3,uuid,16);}
static int owned;
static int sess_rpc(const struct efs_session_rpc *rpc,const uint8_t *p,uint32_t n,
                    struct efs_msg_raft_mkfs_reply *r)
{
 assert(rpc->ctx==&owned && n==(append_mode?26:27));
 if(append_mode) {
   assert(p[0]==2 && p[1]==EFS_MD_REQ_SESSION_APPEND_NEXT && p[18]==0 && p[21]==1 && p[22]==0 && p[25]==7);
   for(unsigned i=2;i<18;i++)assert(p[i]==42);
 } else {
 assert(p[0]==2 && p[1]==EFS_MD_CMD_SESSION && p[2]==EFS_MD_SESS_LEASE_LOCK_NEXT);
 assert(p[19]==0 && p[22]==1 && p[23]==0 && p[26]==7);
 for(unsigned i=3;i<19;i++)assert(p[i]==42);
 }
 assert(deadline && deadline<=EFS_SESSION_CLEANUP_BUDGET_MS && EFS_SESSION_CLEANUP_BUDGET_MS==20000);calls++;memset(r,0,sizeof(*r));
 if(mode>=27 && mode<=32) {
   if(calls==1 && mode!=29) {r->salt=EFS_MD_SESSION_APPEND_WAIT_OPEN;return r->rc=EFS_ERR_BUSY;}
   if(mode==31 && calls==2) {r->salt=0;return r->rc=EFS_OK;}
   tick=mode==28?2:20;
   return r->rc=mode==30?EFS_ERR_IO:mode==32?EFS_ERR_PROTO:EFS_ERR_NET;
 }
 if(mode==6 && calls<13)return r->rc=EFS_ERR_NOT_PRIMARY;
 if(mode==7)return r->rc=EFS_ERR_NOT_PRIMARY;
 if(mode==8)return r->rc=EFS_ERR_STALE;
 if(mode==9)return r->rc=EFS_ERR_INVAL;
 if(mode>=10 && mode<=13 && calls<13) {
   r->salt=EFS_MD_SESSION_CLEANUP_RETRY_SALT;
   if(mode==11)r->index=99;
   if(mode==12)r->term=7;
   if(mode==13)r->salt=0;
   return r->rc=EFS_ERR_BUSY;
 }
 if(mode>=14 && mode<=18 && (calls<13 || mode==18)) {
   r->salt=EFS_MD_SESSION_APPEND_RETRY_SALT;
   if(mode==15)r->index=99;
   if(mode==16)r->term=7;
   if(mode==17)r->salt=EFS_MD_SESSION_CLEANUP_RETRY_SALT;
   return r->rc=EFS_ERR_BUSY;
 }
 /* K42: append waits (OPEN, frontier, aborted PREPARE, REAP), then empty. */
 if(mode>=20 && mode<=23 && calls<13) {r->salt=EFS_MD_SESSION_APPEND_WAIT_OPEN+(mode-20);return r->rc=EFS_ERR_BUSY;}
 if(mode==24) {r->salt=EFS_MD_SESSION_APPEND_WAIT_OPEN;return r->rc=EFS_ERR_BUSY;}
 if(mode==25 && calls<13) {r->salt=EFS_MD_SESSION_APPEND_WAIT_OPEN;r->index=5;return r->rc=EFS_ERR_BUSY;}
 if(mode==26 && calls<13) {r->salt=EFS_MD_SESSION_CLEANUP_WAIT_LOCKED;return r->rc=EFS_ERR_BUSY;}
 if(mode==1)return r->rc=EFS_ERR_IO; /* ambiguous submission: do not reselect */
 if(mode==2)return r->rc=EFS_ERR_BUSY; /* active or incomplete global barrier */
 /* Reply fields efs_session_cleanup_retry_ok reads (include/efs/session_revoke.h:57-62): rc, index, term, salt.
    index and term are zero (memset above) in every certified or uncertified BUSY here. */
 if(mode==33){r->salt=EFS_MD_SESSION_CLEANUP_RETRY_SALT;return r->rc=EFS_ERR_BUSY;} /* certified lease wait, forever */
 if(mode==34){ /* certified lease wait once, then a transport error with the budget spent */
   if(calls==1){r->salt=EFS_MD_SESSION_CLEANUP_RETRY_SALT;return r->rc=EFS_ERR_BUSY;}
   tick=20;return r->rc=EFS_ERR_NET;
 }
 r->salt=mode==19?EFS_MD_SESSION_APPEND_RETRY_SALT:mode==3?2:mode==4?0:((mode==6 || mode==10 || mode==14 || (mode>=20 && mode<=23) || mode==26)?calls==16:calls==4)?1:0;
 if(mode==5)tick=30;
 return r->rc=EFS_OK;
}
'''+f+('\n#define CLEANUP(rpc,id,epoch,shard,app,r,reason) cleanup_under_test(rpc,id,epoch,shard,app,once,r,reason)\n' if new_reason_api else '\n#define CLEANUP(rpc,id,epoch,shard,app,r,reason) ((void)(reason),cleanup_under_test(rpc,id,epoch,shard,app,r))\n')+r'''
int main(void) {
 uint8_t uuid[16];memset(uuid,42,16);struct efs_msg_raft_mkfs_reply r;
 const struct efs_session_rpc rpc={&owned,NULL,0,NULL};
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_OK && calls==4);
 for(mode=1;mode<=3;mode++) {
   calls=0;assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==
      (mode==1?EFS_ERR_IO:mode==2?EFS_ERR_BUSY:EFS_ERR_PROTO) && calls==1);
 }
 mode=4;calls=0;assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==4096);
 mode=5;calls=0;assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==1);
 append_mode=1;mode=0;calls=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_OK && calls==4);
 assert(!deadline);
 for(append_mode=0;append_mode<2;append_mode++) {
   mode=6;calls=waits=0;tick=0;
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_OK && calls==16 && waits==12 && !deadline);
   mode=7;calls=waits=0;tick=0;
   /* K163: a budget that ends on NOT_PRIMARY says so, not an uncertified BUSY. */
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_NOT_PRIMARY && calls==20 && waits==20 && !deadline);
   for(mode=8;mode<=9;mode++) {
     calls=waits=0;tick=0;
     assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==(mode==8?EFS_ERR_STALE:EFS_ERR_INVAL) && calls==1 && !waits && !deadline);
   }
   mode=7;calls=waits=0;tick=0;deadline=3000;
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_NOT_PRIMARY && calls==3 && waits==3 && deadline==3000);
   deadline=0;
 }
 append_mode=0;mode=10;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_OK && calls==16 && waits==12 && !deadline);
 for(mode=11;mode<=13;mode++) {
   calls=waits=0;tick=0;
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==1 && !waits && !deadline);
 }
 append_mode=1;mode=10;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==1 && !waits && !deadline);
 mode=14;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_OK && calls==16 && waits==12 && !deadline);
 for(mode=15;mode<=17;mode++) {
   calls=waits=0;tick=0;
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==1 && !waits && !deadline);
 }
 append_mode=0;mode=14;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==1 && !waits && !deadline);
 append_mode=1;mode=18;calls=waits=0;tick=0;deadline=3000;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==3 && waits==3 && deadline==3000);
 deadline=0;mode=19;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_PROTO && calls==1 && !waits && !deadline);
 for(mode=20;mode<=23;mode++) {
   append_mode=1;calls=waits=0;tick=0;
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_OK && calls==16 && waits==12 && !deadline);
   append_mode=0;calls=waits=0;tick=0;
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==1 && !waits && !deadline);
   assert(!strcmp(efs_session_cleanup_reason(r.salt,EFS_ERR_BUSY),
       mode==20?"append-open-by-other-session":mode==21?"append-frontier":
       mode==22?"append-prepare-aborted":"append-reap-owed"));
 }
 /* A wait that outlasts the budget fails closed and keeps its reason. */
 append_mode=1;mode=24;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==20 && waits==20 && !deadline);
 assert(r.salt==EFS_MD_SESSION_APPEND_WAIT_OPEN && !strcmp(efs_session_cleanup_reason(r.salt,EFS_ERR_BUSY),"append-open-by-other-session"));
 /* A wait salt on a submitted (indexed) reply is not a certificate. */
 mode=25;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==1 && !waits);
 /* K42: a lease batch applied as a no-op BUSY is retried in the lease phase only. */
 mode=26;append_mode=0;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_OK && calls==16 && waits==12 && !deadline);
 append_mode=1;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_BUSY && calls==1 && !waits);
 assert(!strcmp(efs_session_cleanup_reason(EFS_MD_SESSION_CLEANUP_WAIT_LOCKED,EFS_ERR_BUSY),"lease-key-locked"));
 assert(!strcmp(efs_session_cleanup_reason(0,EFS_ERR_NOT_PRIMARY),"no-member-admitted"));
 assert(!strcmp(efs_session_cleanup_reason(0,EFS_ERR_BUSY),"uncertified-busy") && !*efs_session_cleanup_reason(4,EFS_OK));
 /* The deadline may expire inside the last receive. The invocation is
  * exhausted, but the actual transport reply remains uncertain/nonretryable.
  * Its last certified wait is diagnostic metadata, never a wire certificate. */
 uint64_t reason=0;
 append_mode=1;mode=27;calls=waits=0;tick=0;deadline=0;
 puts("late transport deadline regression");fflush(stdout);
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,&reason)==EFS_ERR_BUSY && calls==2 && waits==1 && !deadline);
 assert(r.rc==EFS_ERR_NET && !r.salt && !r.index && !r.term &&
        !efs_session_cleanup_retry_ok(&r,1) && reason==EFS_MD_SESSION_APPEND_WAIT_OPEN);
 for(mode=28;mode<=32;mode++) {
   calls=waits=0;tick=0;deadline=0;reason=99;
   int rc=CLEANUP(&rpc,uuid,1,7,append_mode,&r,&reason);
   assert(rc==(mode==30?EFS_ERR_IO:mode==32?EFS_ERR_PROTO:EFS_ERR_NET));
   assert(calls==(mode==29?1:mode==31?3:2) && !reason && !deadline && !efs_session_cleanup_retry_ok(&r,1));
 }
 /* Case 1: an uncertified BUSY is the step's answer after one call, with no wait reason, even when the
 * caller's reason holds a stale value (both phases). */
for(append_mode=0;append_mode<2;append_mode++) for(mode=11;mode<=13;mode++) {
   calls=waits=0;tick=0;deadline=0;reason=99;
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,&reason)==EFS_ERR_BUSY && calls==1 && !waits && !deadline && !reason);
}
/* Case 2: a certified BUSY that never clears is retried until the budget (calls grow to 20 at 1 s each) and
 * returns BUSY with its reason, in the append phase (mode 24) and the lease phase (mode 33). */
append_mode=1;mode=24;calls=waits=0;tick=0;deadline=0;reason=0;
assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,&reason)==EFS_ERR_BUSY && calls==20 && waits==20 && !deadline && reason==EFS_MD_SESSION_APPEND_WAIT_OPEN);
append_mode=0;mode=33;calls=waits=0;tick=0;deadline=0;reason=0;
assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,&reason)==EFS_ERR_BUSY && calls==20 && waits==20 && !deadline && reason==EFS_MD_SESSION_CLEANUP_RETRY_SALT);
/* Case 3: a certified BUSY, then EFS_ERR_NET with the budget spent: BUSY (never OK), reason kept, rc NET in reply. */
append_mode=0;mode=34;calls=waits=0;tick=0;deadline=0;reason=0;
assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,&reason)==EFS_ERR_BUSY && calls==2 && waits==1 && !deadline && reason==EFS_MD_SESSION_CLEANUP_RETRY_SALT && r.rc==EFS_ERR_NET);
/* K205: with once a certified refusal is the answer and keeps its reason; NOT_PRIMARY still repeats. */
 once=1;
 for(mode=20;mode<=24;mode+=4) {
   calls=waits=0;tick=0;deadline=0;reason=0;append_mode=1;
   assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,&reason)==EFS_ERR_BUSY && calls==1 && !waits && !deadline);
   assert(reason==EFS_MD_SESSION_APPEND_WAIT_OPEN && r.salt==reason);
 }
 mode=7;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_ERR_NOT_PRIMARY && calls==20 && waits==20);
 mode=0;calls=waits=0;tick=0;
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,NULL)==EFS_OK && calls==4);
 mode=11;append_mode=0;calls=waits=0;tick=0;reason=9; /* a submitted batch is no certificate */
 assert(CLEANUP(&rpc,uuid,1,7,append_mode,&r,&reason)==EFS_ERR_BUSY && calls==1 && !reason);
 once=0;
 puts("session CLI: K42 append waits retried within the budget, fail closed with reason");
 puts("session CLI: bounded batches, explicit empty proof, ambiguity stops, deadline and work budget PASS");
}
'''
server_c=r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
#define HOST_SESS_REG_LEN 26
struct host_view {uint64_t applied;};
struct efs_arc_view {uint64_t idx,term;int rc;};
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static int verdict, nonempty, selections, proposals, applied, ring_hit=1, ring_term=1;
static int empty_on_recheck,recheck_error;
static uint8_t proposed[128]; /* a copy: the route builds the entry in a local that is gone when it returns */
/* the owner is stubbed: the host is an empty object here and only its view member's address is taken */
struct group_views {int unused;};
struct efs_raft_host {struct group_views gv;};
static struct efs_raft_host host_obj; /* a real object: the route takes the address of its view member */
static int host_pack_session_cleanup(void *h,const uint8_t *cmd,uint32_t len,
 uint8_t group,int *hint,uint8_t *packed,uint32_t *size)
{assert(h==&host_obj && cmd[0]==EFS_MD_CMD_SESSION && cmd[1]==EFS_MD_SESS_LEASE_LOCK_NEXT && len==26 && group==0);selections++;*hint=2;*size=nonempty && !(empty_on_recheck&&selections>1)?26:0;memcpy(packed,cmd,26);packed[1]=EFS_MD_SESS_LEASE_LOCK_BATCH;return selections>1&&recheck_error?recheck_error:verdict;}
static void host_view_get(struct group_views *gv,uint8_t group,struct host_view *v)
{assert(gv==&host_obj.gv && !group);v->applied=17;}
static int host_propose_mode(void *h,uint8_t group,const uint8_t *cmd,uint32_t len,
 uint64_t *idx,uint64_t *term,int *hint,int local)
{assert(h==&host_obj && !group && len==26 && cmd[1]==EFS_MD_SESS_LEASE_LOCK_BATCH && hint && local==1);proposals++;memcpy(proposed,cmd,len);*idx=40;*term=3;return EFS_OK;}
static int host_wait_verdict(void *h,uint8_t group,uint64_t idx,uint64_t term,int *hint)
{assert(h==&host_obj && !group && idx==40 && term==3 && hint);return applied;}
static int host_arc_read(void *h,uint8_t group,uint64_t idx,struct efs_arc_view *v)
{assert(h==&host_obj && !group && idx==40);v->idx=ring_hit?40:41;v->term=ring_term?3:4;v->rc=applied;return 1;}
static void dispatch(const uint8_t *cmd,uint32_t clen,struct efs_msg_raft_mkfs_reply *out)
{struct efs_raft_host *h=&host_obj;uint8_t group=0,cleanup_cmd[128];int hint=-1,rc;memset(out,0,sizeof(*out));
'''+route+r'''
 assert(0 && "the cleanup route answers every LEASE_LOCK_NEXT");(void)cleanup_cmd;(void)clen;(void)cmd;
}
int main(void) {
 uint8_t cmd[26]={EFS_MD_CMD_SESSION,EFS_MD_SESS_LEASE_LOCK_NEXT};struct efs_msg_raft_mkfs_reply out;
 int errors[]={EFS_ERR_BUSY,EFS_ERR_NOT_PRIMARY,EFS_ERR_IO,EFS_ERR_STALE,EFS_ERR_INVAL};
 for(unsigned i=0;i<sizeof(errors)/sizeof(errors[0]);i++) {
   verdict=errors[i];selections=proposals=0;nonempty=1;dispatch(cmd,26,&out);
   assert(selections==1 && !proposals && out.rc==verdict && !out.index && !out.term && out.leader_hint==2);
   assert(out.salt==(verdict==EFS_ERR_BUSY?EFS_MD_SESSION_CLEANUP_RETRY_SALT:0));
 }
 verdict=EFS_OK;nonempty=0;selections=proposals=0;dispatch(cmd,26,&out);
 assert(selections==1 && !proposals && out.rc==EFS_OK && out.salt==1 && out.index==17);
 nonempty=1;applied=EFS_OK;selections=proposals=0;dispatch(cmd,26,&out);
 assert(selections==1 && proposals==1 && proposed[1]==EFS_MD_SESS_LEASE_LOCK_BATCH);
 assert(out.rc==EFS_OK && !out.salt && out.index==40 && !out.term);
 /* K42: an applied BUSY verdict of this exact entry changed nothing. */
 applied=EFS_ERR_BUSY;selections=proposals=0;dispatch(cmd,26,&out);
 assert(proposals==1 && out.rc==EFS_ERR_BUSY && out.salt==EFS_MD_SESSION_CLEANUP_WAIT_LOCKED && !out.index && !out.term);
 /* A ring miss or another term's entry is no proof: index kept, no certificate. */
 for(int c=0;c<2;c++) {
   ring_hit=c;ring_term=!c;selections=proposals=0;dispatch(cmd,26,&out);
   assert(out.rc==EFS_ERR_BUSY && !out.salt && out.index==40);
 }
 ring_hit=ring_term=1;
 /* A missing verdict is never success by itself. A fresh owner-floor /
  * ReadIndex selection may independently prove the entire phase empty.
  * This does not resubmit or claim the original entry committed. */
 ring_hit=0;empty_on_recheck=1;selections=proposals=0;dispatch(cmd,26,&out);
 assert(selections==2 && proposals==1 && out.rc==EFS_OK && out.salt==1 && out.index==17);
 for(int c=0;c<2;c++) {
   empty_on_recheck=c;recheck_error=c?EFS_ERR_IO:0;selections=proposals=0;dispatch(cmd,26,&out);
   assert(selections==2 && proposals==1 && out.rc==EFS_ERR_BUSY && !out.salt && out.index==40);
 }
 empty_on_recheck=1;recheck_error=0;applied=EFS_ERR_IO;selections=proposals=0;dispatch(cmd,26,&out);
 assert(selections==1 && out.rc==EFS_ERR_IO && out.index==40 && !out.salt);
 empty_on_recheck=0;ring_hit=ring_term=1;
 int other[]={EFS_ERR_STALE,EFS_ERR_IO,EFS_ERR_NOT_PRIMARY,EFS_ERR_INVAL};
 for(unsigned i=0;i<sizeof(other)/sizeof(other[0]);i++) {
   applied=other[i];selections=proposals=0;dispatch(cmd,26,&out);
   assert(out.rc==other[i] && !out.salt && out.index==40);
 }
 puts("session server: admission certificate; an applied no-op BUSY batch certified (K42); no other submitted-batch certificate PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-cleanup-cli-') as tmp:
    p=Path(tmp);(p/'server.c').write_text(server_c)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p/'server.c'),'-o',str(p/'server')],check=True)
    subprocess.run([str(p/'server')],check=True)
    (p/'test.c').write_text(c)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p/'test.c'),'-o',str(p/'test')],check=True)
    subprocess.run([str(p/'test')],check=True)
