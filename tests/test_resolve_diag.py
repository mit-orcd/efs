#!/usr/bin/env python3
"""Actual resolver/tag54 chain, with modeled clock/TID/telemetry boundaries.
Darwin controls are not Linux syscall or daemon ABI qualification.
"""
import ast
from pathlib import Path
import subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tests'))
f=root/'tests/test_append_single_host.py';t=ast.parse(f.read_text())
t.body=t.body[:next(i for i,n in enumerate(t.body) if isinstance(n,ast.With))]
ns={'__file__':str(f)};exec(compile(t,str(f),'exec'),ns)
s=(root/'src/server/raft_host.c').read_text()
assert ns['s']==s, 'foreign EFS_RAFT_HOST_SOURCE cannot mix with current diagnostic core'
h=s.split('/* RESOLVE_DIAG_BEGIN:',1)[1].split('\n',1)[1].split('/* RESOLVE_DIAG_END */',1)[0]
c=ns['code'].replace('struct efs_raft_host {void *kv;pthread_mutex_t mu;};','struct efs_raft_host {void *kv;pthread_mutex_t mu;void *telemetry;int raft_id;};')
pre=r'''
#include <errno.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <limits.h>
#include <stdarg.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
static unsigned emits,clocks,fail_clock,reverse_clock;
static char line[2048];static pthread_mutex_t output_mu=PTHREAD_MUTEX_INITIALIZER;
static int diag_clock(int id,struct timespec*t){assert(id==CLOCK_MONOTONIC);unsigned tick=__atomic_add_fetch(&clocks,1,__ATOMIC_RELAXED);errno=ERANGE;if(fail_clock)return -1;t->tv_sec=1;t->tv_nsec=reverse_clock?1000000-tick:tick;return 0;}
static void efs_telemetry_printf(void*p,const char*fmt,...){assert(p);assert(!pthread_mutex_lock(&output_mu));va_list ap;va_start(ap,fmt);int n=vsnprintf(line,sizeof(line),fmt,ap);va_end(ap);assert(n>0&&(size_t)n<sizeof(line));emits++;assert(!pthread_mutex_unlock(&output_mu));errno=E2BIG;}
#ifndef SYS_gettid
#define SYS_gettid 99999
#endif
static long diag_syscall(long n){assert(n==SYS_gettid);errno=EDOM;return 123;}
#define syscall diag_syscall
#define clock_gettime diag_clock
'''
a='struct efs_opid {uint8_t client_uuid[16];uint32_t session_epoch;};'
assert c.count(a)==1
c=c.replace(a,a+'\n'+pre+h+'\n#undef syscall\n#undef clock_gettime\n')
c=c.replace('int main(void){','static int regression_main(void){',1)
p=c.rfind('\n}');c=c[:p]+'\n return 0;'+c[p:]
c=c.replace('struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER};','struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER,.telemetry=(void*)1,.raft_id=1};')
# Execute the actual parent call-site blocks, not copied substitutes. All
# non-diagnostic parent code is checked byte-identical after preprocessing.
parent=s[s.index('static void host_report_once('):]
parent=parent[:parent.index('\n}')+2]
entry=parent[parent.index('#if EFS_RESOLVE_DIAG'):parent.index('    uint64_t report_begin_us')]
admit_end=parent.index('    uint64_t report_admitted_us')
admit=parent[parent.rfind('#if EFS_RESOLVE_DIAG',0,admit_end):admit_end]
resolve_end=parent.index('        if (!no_resolve && (rc == EFS_OK || rc == EFS_ERR_STALE))\n')
resolve=parent[parent.rfind('#if EFS_RESOLVE_DIAG',0,resolve_end):resolve_end]
leave=parent[parent.rfind('#if EFS_RESOLVE_DIAG'):parent.rfind('\n}')]
c+=r'''
struct efs_chunk_rec {uint64_t ino;};
static int scoped_chain(struct efs_raft_host *h,const struct efs_chunk_rec *recs,
                         uint32_t count,const struct efs_ino_size_rec *irecs,
                         uint32_t ino_count,const struct efs_opid *session,int no_resolve)
{
 int rc=0,hint=0;
''' +entry+admit+resolve+r'''
 if(!no_resolve)rc=host_resolve_caught_up(h,irecs,session,&hint,0);
''' +leave+r'''
 return rc;
}
'''
c+=r'''
static void fresh_diag(void){rd_cached=-1;rd_reserved=rd_cap=rd_report_reserved=0;rd_current=NULL;rd_report_current=NULL;rd_suppressed=0;emits=clocks=fail_clock=reverse_clock=0;line[0]=0;}
static void *cap_thread(void *v){struct efs_raft_host*h=v;struct resolve_diag d;rd_init();rd_begin(&d,h,11,NULL,1,1);uint64_t seq=d.seq;rd_finish(&d,0,1);return (void*)(uintptr_t)seq;}
static void *report_cap_thread(void *v){struct efs_raft_host*h=v;struct resolve_report_diag r;struct efs_opid id={.client_uuid={42},.session_epoch=3};rd_report_begin(&r,h,11,&id);unsigned accepted=r.eligible;rd_report_stamp(&r,1);rd_report_stamp(&r,2);rd_report_end(&r);assert(!rd_report_current);return (void*)(uintptr_t)accepted;}
int main(void){
 const char*off[]={"","0","true","01"," 1"};
 for(unsigned i=0;i<sizeof(off)/sizeof(*off);i++){fresh_diag();setenv("EFS_RESOLVE_DIAG",off[i],1);errno=EINTR;rd_init();assert(!rd_on()&&errno==EINTR);setenv("EFS_RESOLVE_DIAG","1",1);rd_init();assert(!rd_on());}
 fresh_diag();unsetenv("EFS_RESOLVE_DIAG");rd_init();assert(!rd_on());
 struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER,.telemetry=(void*)1,.raft_id=1};
 struct efs_opid id={.client_uuid={42},.session_epoch=3};struct efs_ino_size_rec claim={11,100,108,9};int hint;
 reset();assert(!host_resolve_caught_up(&h,&claim,&id,&hint,0));assert(!clocks&&!emits&&!rd_reserved&&!rd_current);
 fresh_diag();setenv("EFS_RESOLVE_DIAG","1",1);errno=EINTR;rd_init();assert(rd_on()&&errno==EINTR);setenv("EFS_RESOLVE_DIAG","0",1);rd_init();assert(rd_on());
 assert(!regression_main());assert(emits>0&&!rd_current&&!rd_suppressed);
 fresh_diag();setenv("EFS_RESOLVE_DIAG","1",1);rd_init();reset();errno=EINTR;
 assert(!host_resolve_caught_up(&h,&claim,&id,&hint,0)&&errno==EINTR);
 assert(emits==1&&strstr(line," fx=8 ")&&strstr(line," pc=1 q=1 ")&&strstr(line," cov=0 ")&&strstr(line," fs=14 bs=0"));
 assert(!strstr(line," w0=0 ")&&!rd_current);
 /* Actual REPORT entry/admit/pre-resolve/leave hooks, matching source tuple.
  * The product resolver still runs once and returns its original result. */
 struct efs_chunk_rec rec={.ino=11};unsigned rbefore=rd_report_reserved;
 reset();errno=EINTR;assert(!scoped_chain(&h,&rec,1,&claim,1,&id,0)&&errno==EINTR);
 assert(rd_report_reserved==rbefore+1&&!rd_report_current&&!rd_current);
 assert(!strstr(line," rb=0 ")&&!strstr(line," ra=0 ")&&!strstr(line," rr=0 ")&&strstr(line," cov=0 "));
 reset();submit_rc=EFS_ERR_IO;assert(scoped_chain(&h,&rec,1,&claim,1,&id,0)==EFS_ERR_IO&&!pair_proofs&&!rd_report_current);
 for(unsigned mode=0;mode<4;mode++){
  reset();unsigned prior=rd_report_reserved;struct efs_chunk_rec wrong={.ino=12};
  assert(!scoped_chain(&h,mode==2?&wrong:&rec,mode==0?2:1,&claim,mode==1?2:1,&id,mode==3));
  assert(!rd_report_current);
  if(mode<3)assert(rd_report_reserved==prior&&strstr(line," rb=0 ra=0 rr=0 "));
 }
 struct resolve_report_diag rp,rnested;
 for(unsigned failed=0;failed<3;failed++){
  fail_clock=failed==0;rd_report_begin(&rp,&h,11,&id);fail_clock=failed==1;rd_report_stamp(&rp,1);
  fail_clock=failed==2;rd_report_stamp(&rp,2);fail_clock=0;
  reset();assert(!host_resolve_caught_up(&h,&claim,&id,&hint,0)&&strstr(line," cov=1 "));rd_report_end(&rp);assert(!rd_report_current);
 }
 rd_report_begin(&rp,&h,11,&id);rd_report_stamp(&rp,1);uint64_t kept=rp.stamp[1];rd_report_stamp(&rp,1);assert(rp.stamp[1]==kept&&(rp.cov&RD_DUP));rd_report_stamp(&rp,3);assert(rp.cov&RD_STAGE);rd_report_end(&rp);
 rd_report_begin(&rp,&h,11,&id);rd_report_stamp(&rp,1);rd_report_stamp(&rp,2);
 struct efs_opid wrong_id=id;wrong_id.client_uuid[15]++;
 reset();assert(!host_resolve_caught_up(&h,&claim,&wrong_id,&hint,0));assert(strstr(line," cov=32 ")&&strstr(line," rb=0 ra=0 rr=0 "));rd_report_end(&rp);
 rd_report_begin(&rp,&h,11,&id);rd_report_stamp(&rp,1);rd_report_stamp(&rp,2);rp.stamp[1]=rp.stamp[2]+100;
 reset();assert(!host_resolve_caught_up(&h,&claim,&id,&hint,0)&&strstr(line," cov=2 "));rd_report_end(&rp);
 rd_report_begin(&rp,&h,11,&id);rd_report_begin(&rnested,&h,11,&id);assert(rd_report_current==&rnested&&(rp.cov&RD_NESTED)&&!rnested.eligible);
 reset();assert(!host_resolve_caught_up(&h,&claim,&id,&hint,0)&&strstr(line," cov=4 "));rd_report_end(&rnested);assert(rd_report_current==&rp);rd_report_end(&rp);assert(!rd_report_current);
 rd_report_reserved=RD_LIMIT;unsigned report_clocks=clocks;rd_report_begin(&rp,&h,11,&id);rd_report_stamp(&rp,1);rd_report_stamp(&rp,2);rd_report_end(&rp);assert(clocks==report_clocks);
 rd_report_reserved=0;
 reset();submit_rc=EFS_ERR_IO;assert(host_resolve_caught_up(&h,&claim,&id,&hint,0)==EFS_ERR_IO&&!pair_proofs);assert(strstr(line," w0=0 w1=0 ")&&strstr(line," fh=1 "));
 reset();verdict_rc=EFS_ERR_STALE;assert(host_resolve_caught_up(&h,&claim,&id,&hint,0)==EFS_ERR_BUSY&&!pair_proofs);
 reset();fail_clock=1;errno=EINTR;assert(!host_resolve_caught_up(&h,&claim,&id,&hint,0)&&errno==EINTR);assert(strstr(line," b=0 e=0 ")&&strstr(line," cov=1 "));fail_clock=0;
 h.telemetry=NULL;unsigned before=clocks,slots=rd_reserved;reset();assert(!host_resolve_caught_up(&h,&claim,&id,&hint,0)&&clocks==before&&rd_reserved==slots);h.telemetry=(void*)1;
 struct resolve_diag d,nested;rd_begin(&d,&h,11,&id,1,1);assert(rd_current==&d);rd_begin(&nested,&h,11,&id,1,1);assert(rd_current==&d&&rd_suppressed==1&&(d.cov&RD_NESTED));rd_finish(&nested,0,1);assert(!rd_suppressed&&rd_current==&d);
 uint8_t cmd[101]={54};wr64be(cmd+1,11);wr64be(cmd+9,7);wr64be(cmd+17,100);memcpy(cmd+25,id.client_uuid,16);wr32be(cmd+41,3);wr64be(cmd+45,9);
 d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);rd_begin(&nested,&h,11,&id,1,1);rd_command_end(&h,cmd);assert(d.command_active&&rd_current==&d);rd_finish(&nested,0,1);assert(d.command_active&&!rd_suppressed&&rd_current==&d);assert(rd_enter(&h,0,cmd,101)==&d&&d.pc==1);rd_command_end(&h,cmd);
 uint8_t other[101];memcpy(other,cmd,101);other[17]=3;
 rd_command(&h,2,other,101,999,900,99);assert(d.pub==108&&d.off==100&&d.len==8&&d.g==0&&!memcmp(d.expected,cmd,101)&&(d.cov&RD_DUP));assert(!rd_enter(&h,2,other,101)&&(d.cov&RD_KEY));rd_command_end(&h,other);
 rd_command(&h,0,cmd,101,108,100,8);assert(!rd_enter(&h,0,cmd,101)&&d.pc==2);rd_command_end(&h,other);assert(d.command_active&&d.command==cmd);rd_command_end(&h,cmd);rd_finish(&d,0,1);assert(!rd_current);
 rd_begin(&d,&h,11,&id,1,1);d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);assert(!rd_enter(&h,0,other,101)&&(d.cov&RD_KEY));struct efs_raft_host foreign=h;assert(!rd_get(&foreign)&&(d.cov&RD_HOST));rd_command_end(&h,cmd);rd_finish(&d,0,1);
 rd_begin(&d,&h,11,&id,1,1);d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);reset();memcpy(cmd+53,reservation,48);memcpy(d.expected,cmd,101);hosted=0;assert(!host_propose_wait(&h,0,cmd,101,&hint));assert(d.q==2&&!(d.mask&RD_BIT(21))&&!verdicts);rd_command_end(&h,cmd);rd_finish(&d,0,1);
 rd_reserved=RD_LIMIT;rd_cap=0;before=clocks;unsigned emitted=emits;rd_begin(&d,&h,11,&id,1,1);rd_finish(&d,0,1);rd_begin(&d,&h,11,&id,1,1);rd_finish(&d,0,1);assert(rd_reserved==RD_LIMIT&&clocks==before&&emits==emitted+1&&!strcmp(line,"RESOLVE-DIAG v=2 CAP limit=16384\n"));

 /* Reversed endpoints are coverage failure, not a different operation result. */
 rd_reserved=0;reset();reverse_clock=1;assert(!host_resolve_caught_up(&h,&claim,&id,&hint,0));assert(strstr(line," cov=2 "));reverse_clock=0;
 rd_begin(&d,&h,11,&id,1,1);fail_clock=1;rd_stamp(&d,&d.p0,19);assert(!(d.mask&RD_BIT(19))&&(d.cov&RD_CLOCK));fail_clock=0;rd_finish(&d,0,1);
 /* Malformed/mismatched slots cannot be promoted, saturation cannot wrap. */
 rd_begin(&d,&h,11,&id,1,1);rd_command(&h,0,cmd,100,108,100,8);assert(!d.command_active&&(d.cov&RD_KEY));d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);d.pc=UINT32_MAX;assert(!rd_enter(&h,0,cmd,101)&&d.pc==UINT32_MAX&&(d.cov&RD_COUNT));rd_command_end(&h,cmd);rd_finish(&d,0,1);
 rd_begin(&d,&h,11,&id,1,1);d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);reset();hosted=0;refuse_forward=1;assert(host_propose_wait(&h,0,cmd,101,&hint)==EFS_ERR_NOT_PRIMARY&&d.q==3&&!(d.mask&RD_BIT(19))&&!(d.mask&RD_BIT(21)));rd_command_end(&h,cmd);rd_finish(&d,0,1);
 /* Real formatter at advertised integer-width extrema (not a real record). */
 rd_begin(&d,&h,11,&id,1,1);d.seq=d.ino=d.b=d.e=d.cw=d.fg=d.fe=d.fw=d.bg=d.be=d.bw=d.pf0=d.pf1=d.pa0=d.pa1=d.p0=d.p1=d.w0=d.w1=d.idx=d.term=d.off=d.len=d.pub=UINT64_MAX;
 d.rb=d.ra=d.rr=UINT64_MAX;d.pid=d.tid=INT_MAX;d.node=d.frc=d.prc=INT_MIN;d.sep=d.co=d.fo=d.bo=d.pc=UINT32_MAX;memset(d.sid,255,16);d.mask=(1u<<31)-1;d.cov=511;d.fx=9;d.fh=1;d.fb=15;d.q=3;d.g=d.tag=255;d.fs=d.bs=15;fail_clock=1;rd_finish(&d,INT_MIN,11);fail_clock=0;assert(strlen(line)<=961&&strlen(line)+25<=986);printf("formatter extreme body=%zu prefixed=%zu bytes\n",strlen(line),strlen(line)+25);

 rd_reserved=RD_LIMIT;rd_cap=0;rd_cached=-1;setenv("EFS_RESOLVE_DIAG","1",1);emitted=emits;before=clocks;pthread_t threads[8];for(unsigned i=0;i<8;i++)assert(!pthread_create(&threads[i],NULL,cap_thread,&h));for(unsigned i=0;i<8;i++)assert(!pthread_join(threads[i],NULL));assert(rd_cached==1&&rd_reserved==RD_LIMIT&&emits==emitted+1&&clocks==before);

 /* Actual concurrent reservations below the cap; bounded CAS may decline. */
 rd_reserved=RD_LIMIT-4;rd_cap=0;before=clocks;emitted=emits;
 for(unsigned i=0;i<8;i++)assert(!pthread_create(&threads[i],NULL,cap_thread,&h));
 unsigned accepted=0;uint64_t seqs[8]={0};
 for(unsigned i=0;i<8;i++){void*v;assert(!pthread_join(threads[i],&v));seqs[i]=(uintptr_t)v;if(seqs[i]){accepted++;assert(seqs[i]>RD_LIMIT-4&&seqs[i]<=RD_LIMIT);for(unsigned j=0;j<i;j++)assert(seqs[j]!=seqs[i]);}}
 assert(accepted>=1&&accepted<=4&&rd_reserved==RD_LIMIT-4+accepted&&clocks==before+2*accepted&&emits>=emitted+accepted&&emits<=emitted+accepted+1);
 rd_report_reserved=RD_LIMIT-4;before=clocks;accepted=0;
 for(unsigned i=0;i<8;i++)assert(!pthread_create(&threads[i],NULL,report_cap_thread,&h));
 for(unsigned i=0;i<8;i++){void*v;assert(!pthread_join(threads[i],&v));accepted+=(unsigned)(uintptr_t)v;}
 assert(accepted>=1&&accepted<=4&&rd_report_reserved==RD_LIMIT-4+accepted&&clocks==before+3*accepted);
 puts("resolve diagnostic actual-chain controls PASS (TID modeled; Linux ABI NOTRUN)");return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-resolve-diag-') as d:
 p=Path(d)/'control.c';p.write_text(c)
 subprocess.run(['cc','-D_POSIX_C_SOURCE=200809L','-DEFS_RESOLVE_DIAG=1','-std=c11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True,timeout=30)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
