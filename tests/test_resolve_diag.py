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
c+=r'''
static void fresh_diag(void){rd_cached=-1;rd_reserved=rd_cap=0;rd_current=NULL;rd_suppressed=0;emits=clocks=fail_clock=reverse_clock=0;line[0]=0;}
static void *cap_thread(void *v){struct efs_raft_host*h=v;struct resolve_diag d;rd_init();rd_begin(&d,h,11,NULL,1,1);uint64_t seq=d.seq;rd_finish(&d,0,1);return (void*)(uintptr_t)seq;}
int main(void){
 const char*off[]={"","0","true","01"," 1"};
 for(unsigned i=0;i<sizeof(off)/sizeof(*off);i++){fresh_diag();setenv("EFS_RESOLVE_DIAG",off[i],1);errno=EINTR;rd_init();assert(!rd_on()&&errno==EINTR);setenv("EFS_RESOLVE_DIAG","1",1);rd_init();assert(!rd_on());}
 fresh_diag();unsetenv("EFS_RESOLVE_DIAG");rd_init();assert(!rd_on());
 struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER,.telemetry=(void*)1,.raft_id=1};
 struct efs_opid id={.client_uuid={42},.session_epoch=3};struct efs_ino_size_rec claim={11,100,108,9};int hint;
 reset();assert(!host_resolve_caught_up(&h,&claim,&id,&hint));assert(!clocks&&!emits&&!rd_reserved&&!rd_current);
 fresh_diag();setenv("EFS_RESOLVE_DIAG","1",1);errno=EINTR;rd_init();assert(rd_on()&&errno==EINTR);setenv("EFS_RESOLVE_DIAG","0",1);rd_init();assert(rd_on());
 assert(!regression_main());assert(emits>0&&!rd_current&&!rd_suppressed);
 fresh_diag();setenv("EFS_RESOLVE_DIAG","1",1);rd_init();reset();errno=EINTR;
 assert(!host_resolve_caught_up(&h,&claim,&id,&hint)&&errno==EINTR);
 assert(emits==1&&strstr(line," fx=8 ")&&strstr(line," pc=1 q=1 ")&&strstr(line," cov=0 ")&&strstr(line," fs=14 bs=0"));
 assert(!strstr(line," w0=0 ")&&!rd_current);
 reset();submit_rc=EFS_ERR_IO;assert(host_resolve_caught_up(&h,&claim,&id,&hint)==EFS_ERR_IO&&!pair_proofs);assert(strstr(line," w0=0 w1=0 ")&&strstr(line," fh=1 "));
 reset();verdict_rc=EFS_ERR_STALE;assert(host_resolve_caught_up(&h,&claim,&id,&hint)==EFS_ERR_BUSY&&!pair_proofs);
 reset();fail_clock=1;errno=EINTR;assert(!host_resolve_caught_up(&h,&claim,&id,&hint)&&errno==EINTR);assert(strstr(line," b=0 e=0 ")&&strstr(line," cov=1 "));fail_clock=0;
 h.telemetry=NULL;unsigned before=clocks,slots=rd_reserved;reset();assert(!host_resolve_caught_up(&h,&claim,&id,&hint)&&clocks==before&&rd_reserved==slots);h.telemetry=(void*)1;
 struct resolve_diag d,nested;rd_begin(&d,&h,11,&id,1,1);assert(rd_current==&d);rd_begin(&nested,&h,11,&id,1,1);assert(rd_current==&d&&rd_suppressed==1&&(d.cov&RD_NESTED));rd_finish(&nested,0,1);assert(!rd_suppressed&&rd_current==&d);
 uint8_t cmd[101]={54};wr64be(cmd+1,11);wr64be(cmd+9,7);wr64be(cmd+17,100);memcpy(cmd+25,id.client_uuid,16);wr32be(cmd+41,3);wr64be(cmd+45,9);
 d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);rd_begin(&nested,&h,11,&id,1,1);rd_command_end(&h,cmd);assert(d.command_active&&rd_current==&d);rd_finish(&nested,0,1);assert(d.command_active&&!rd_suppressed&&rd_current==&d);assert(rd_enter(&h,0,cmd,101)==&d&&d.pc==1);rd_command_end(&h,cmd);
 uint8_t other[101];memcpy(other,cmd,101);other[17]=3;
 rd_command(&h,2,other,101,999,900,99);assert(d.pub==108&&d.off==100&&d.len==8&&d.g==0&&!memcmp(d.expected,cmd,101)&&(d.cov&RD_DUP));assert(!rd_enter(&h,2,other,101)&&(d.cov&RD_KEY));rd_command_end(&h,other);
 rd_command(&h,0,cmd,101,108,100,8);assert(!rd_enter(&h,0,cmd,101)&&d.pc==2);rd_command_end(&h,other);assert(d.command_active&&d.command==cmd);rd_command_end(&h,cmd);rd_finish(&d,0,1);assert(!rd_current);
 rd_begin(&d,&h,11,&id,1,1);d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);assert(!rd_enter(&h,0,other,101)&&(d.cov&RD_KEY));struct efs_raft_host foreign=h;assert(!rd_get(&foreign)&&(d.cov&RD_HOST));rd_command_end(&h,cmd);rd_finish(&d,0,1);
 rd_begin(&d,&h,11,&id,1,1);d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);reset();memcpy(cmd+53,reservation,48);memcpy(d.expected,cmd,101);hosted=0;assert(!host_propose_wait(&h,0,cmd,101,&hint));assert(d.q==2&&!(d.mask&RD_BIT(21))&&!verdicts);rd_command_end(&h,cmd);rd_finish(&d,0,1);
 rd_reserved=RD_LIMIT;rd_cap=0;before=clocks;unsigned emitted=emits;rd_begin(&d,&h,11,&id,1,1);rd_finish(&d,0,1);rd_begin(&d,&h,11,&id,1,1);rd_finish(&d,0,1);assert(rd_reserved==RD_LIMIT&&clocks==before&&emits==emitted+1&&!strcmp(line,"RESOLVE-DIAG v=1 CAP limit=16384\n"));

 /* Reversed endpoints are coverage failure, not a different operation result. */
 rd_reserved=0;reset();reverse_clock=1;assert(!host_resolve_caught_up(&h,&claim,&id,&hint));assert(strstr(line," cov=2 "));reverse_clock=0;
 rd_begin(&d,&h,11,&id,1,1);fail_clock=1;rd_stamp(&d,&d.p0,19);assert(!(d.mask&RD_BIT(19))&&(d.cov&RD_CLOCK));fail_clock=0;rd_finish(&d,0,1);
 /* Malformed/mismatched slots cannot be promoted, saturation cannot wrap. */
 rd_begin(&d,&h,11,&id,1,1);rd_command(&h,0,cmd,100,108,100,8);assert(!d.command_active&&(d.cov&RD_KEY));d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);d.pc=UINT32_MAX;assert(!rd_enter(&h,0,cmd,101)&&d.pc==UINT32_MAX&&(d.cov&RD_COUNT));rd_command_end(&h,cmd);rd_finish(&d,0,1);
 rd_begin(&d,&h,11,&id,1,1);d.selector=1;d.fg=7;d.fe=9;d.mask|=RD_BIT(8);rd_command(&h,0,cmd,101,108,100,8);reset();hosted=0;refuse_forward=1;assert(host_propose_wait(&h,0,cmd,101,&hint)==EFS_ERR_NOT_PRIMARY&&d.q==3&&!(d.mask&RD_BIT(19))&&!(d.mask&RD_BIT(21)));rd_command_end(&h,cmd);rd_finish(&d,0,1);
 /* Real formatter at advertised integer-width extrema (not a real record). */
 rd_begin(&d,&h,11,&id,1,1);d.seq=d.ino=d.b=d.e=d.cw=d.fg=d.fe=d.fw=d.bg=d.be=d.bw=d.pf0=d.pf1=d.pa0=d.pa1=d.p0=d.p1=d.w0=d.w1=d.idx=d.term=d.off=d.len=d.pub=UINT64_MAX;
 d.pid=d.tid=INT_MAX;d.node=d.frc=d.prc=INT_MIN;d.sep=d.co=d.fo=d.bo=d.pc=UINT32_MAX;memset(d.sid,255,16);d.mask=(1u<<28)-1;d.cov=511;d.fx=9;d.fh=1;d.fb=15;d.q=3;d.g=d.tag=255;d.fs=d.bs=15;fail_clock=1;rd_finish(&d,INT_MIN,11);fail_clock=0;assert(strlen(line)<=889&&strlen(line)+25<=914);printf("formatter extreme body=%zu prefixed=%zu bytes\n",strlen(line),strlen(line)+25);

 rd_reserved=RD_LIMIT;rd_cap=0;rd_cached=-1;setenv("EFS_RESOLVE_DIAG","1",1);emitted=emits;before=clocks;pthread_t threads[8];for(unsigned i=0;i<8;i++)assert(!pthread_create(&threads[i],NULL,cap_thread,&h));for(unsigned i=0;i<8;i++)assert(!pthread_join(threads[i],NULL));assert(rd_cached==1&&rd_reserved==RD_LIMIT&&emits==emitted+1&&clocks==before);

 /* Actual concurrent reservations below the cap; bounded CAS may decline. */
 rd_reserved=RD_LIMIT-4;rd_cap=0;before=clocks;emitted=emits;
 for(unsigned i=0;i<8;i++)assert(!pthread_create(&threads[i],NULL,cap_thread,&h));
 unsigned accepted=0;uint64_t seqs[8]={0};
 for(unsigned i=0;i<8;i++){void*v;assert(!pthread_join(threads[i],&v));seqs[i]=(uintptr_t)v;if(seqs[i]){accepted++;assert(seqs[i]>RD_LIMIT-4&&seqs[i]<=RD_LIMIT);for(unsigned j=0;j<i;j++)assert(seqs[j]!=seqs[i]);}}
 assert(accepted>=1&&accepted<=4&&rd_reserved==RD_LIMIT-4+accepted&&clocks==before+2*accepted&&emits>=emitted+accepted&&emits<=emitted+accepted+1);
 puts("resolve diagnostic actual-chain controls PASS (TID modeled; Linux ABI NOTRUN)");return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-resolve-diag-') as d:
 p=Path(d)/'control.c';p.write_text(c)
 subprocess.run(['cc','-D_POSIX_C_SOURCE=200809L','-DEFS_RESOLVE_DIAG=1','-std=c11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True,timeout=30)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
