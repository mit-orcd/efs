#!/usr/bin/env python3
"""Explicit stop drains unpublished partial bodies without reclaim's skip."""
from pathlib import Path
import re,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=(root/'src/client/write.c').read_text()
m=re.search(r'^int efs_dcache_drain_pending\(void\)\n\{',s,re.M)
function=s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include <assert.h>
#include <stdint.h>
#include <pthread.h>
#include <stdlib.h>
typedef uint64_t efs_ino_t;
#define DCACHE_SLOTS 4
#define EFS_OK 0
#define EFS_ERR_BUSY -1
#define EFS_ERR_IO -2
#define EFS_ERR_QUOTA -3
#define EFS_ERR_NOMEM -4
struct dcache_ent {efs_ino_t ino;int dirty;void *data;struct dcache_ent *next;};
static struct {struct dcache_ent e[DCACHE_SLOTS];} g_dcache;
static struct dcache_ent entries[75];static pthread_mutex_t mutex[DCACHE_SLOTS];
static unsigned calls,seen[100],expire_after;static efs_ino_t fail_ino;static int fail_rc;
static void dcache_ensure(void) {}
static pthread_mutex_t *dcache_mu(unsigned s) {return &mutex[s];}
static int efs_client_rpc_past_deadline(void) {return expire_after && calls>=expire_after;}
static int efs_dcache_flush_ino(efs_ino_t ino) {
 assert(ino<100);calls++;seen[ino]++;
 for(unsigned s=0;s<DCACHE_SLOTS;++s) {
  assert(!pthread_mutex_trylock(&mutex[s]));
  for(struct dcache_ent *e=&g_dcache.e[s];e;e=e->next)
   if(e->ino==ino && ino!=fail_ino)e->dirty=0;
  pthread_mutex_unlock(&mutex[s]);
 }
 return ino==fail_ino?fail_rc:EFS_OK;
}
static int cmp_ino(const void *a, const void *b) {
 efs_ino_t x=*(const efs_ino_t *)a,y=*(const efs_ino_t *)b;return x<y?-1:x>y;
}
'''+function+r'''
static void setup(void) {
 calls=0;fail_ino=0;fail_rc=EFS_ERR_IO;expire_after=0;
 for(unsigned i=0;i<100;++i)seen[i]=0;
 for(unsigned s=0;s<DCACHE_SLOTS;++s)g_dcache.e[s]=(struct dcache_ent){0};
 for(unsigned i=0;i<75;++i) {
  entries[i]=(struct dcache_ent){.ino=i+1,.dirty=1,.data=(void *)1};
  unsigned slot=i%DCACHE_SLOTS;
  entries[i].next=g_dcache.e[slot].next;g_dcache.e[slot].next=&entries[i];
 }
 /* Same inode in different slots must be flushed once per pass. The
  * records represent new partial chunks; no published base is available. */
 entries[74].ino=1;entries[73].ino=1;
 entries[72].data=NULL;entries[71].dirty=0;
}
int main(void) {
 for(unsigned s=0;s<DCACHE_SLOTS;++s)assert(!pthread_mutex_init(&mutex[s],NULL));
 setup();assert(efs_dcache_drain_pending()==EFS_OK && calls==71); /* one pass: every dirty inode */
 for(unsigned i=1;i<=71;++i)assert(seen[i]==1);
 assert(efs_dcache_drain_pending()==EFS_OK && calls==71);
 setup();fail_ino=1;
 assert(efs_dcache_drain_pending()==EFS_ERR_IO && calls==71 && entries[0].dirty);
 assert(seen[2]+seen[3]+seen[4]>0); /* other files still progress */
 setup();fail_ino=1;fail_rc=EFS_ERR_QUOTA; /* K90: a refusal decides the pass */
 assert(efs_dcache_drain_pending()==EFS_ERR_QUOTA && calls==1 && entries[0].dirty);
 setup();expire_after=3;
 assert(efs_dcache_drain_pending()==EFS_ERR_BUSY && calls==3);
 for(unsigned s=0;s<DCACHE_SLOTS;++s)assert(!pthread_mutex_destroy(&mutex[s]));
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-stop-dirty-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
print('stop dirty drain: partial bodies, whole pass, duplicate inodes, unlocked I/O, failures, quota and deadline PASS')

# Compile the real stop loop too: an empty pending queue is insufficient
# while a reporter still owns its detached in-flight page.
s=csrc.module('efs_fuse')
m=re.search(r'^(?:static )?int efs_control_drain\([^;]+?\)\n\{',s,re.M)
control=s[m.start():s.index('\n}',m.end())+2]
retry_start=s.index('int efs_open_retry_pass(')
retry=s[retry_start:s.index('static void *efs_open_retry_worker(',retry_start)]
code=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <pthread.h>
#define EFS_OK 0
#define EFS_ERR_BUSY -13
#define EFS_ERR_AGAIN -18
#define EFS_ERR_QUOTA -11
struct efs_report_pressure {uint64_t pending_records,inflight_records,reserved_records;};
static int efs_wb_pending(uint64_t ino) {(void)ino;return 0;}
static unsigned efs_open_retained(void) {return 0;}
static uint64_t now,deadline;static unsigned rounds,flight_rounds;static int body_pending,lease_pending;
static uint64_t stats_now_ms(void) {return now;}
static uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t value) {deadline=value;}
#define OPEN_DRAIN_PER_PASS 4096u
static int efs_client_rpc_past_deadline(void) {return deadline && now>=deadline;}
static void usleep(unsigned micros) {now+=(micros+999)/1000;}
static void efs_buf_drain_enter(void) {}
static void efs_buf_drain_leave(void) {}
static int drain_rc,report_rc;
static int efs_dcache_drain_pending(void) {rounds++;return drain_rc;}
static int efs_client_report_dirty(int sync) {assert(sync);return report_rc;}
static int create_pending;
static int efs_pending_create_drain(void){return create_pending?-13:EFS_OK;}
static int (*g_owed_hook)(void);
static int efs_open_drain_pending(void) {return lease_pending?-16:EFS_OK;}
unsigned efs_fuse_plock_owed_count(void) {return 0;}
static int owed; /* K191: an abandon is owed */
static int append_abandon_owed(unsigned long long ino) {(void)ino;return owed;}
static void append_abandon_pass(void) {}
static uint64_t efs_dcache_pending_records(const char *reason) {(void)reason;return body_pending;}
static void efs_client_report_pressure_stats(struct efs_report_pressure *p) {
 *p=(struct efs_report_pressure){.inflight_records=rounds<=flight_rounds};
}
'''+retry+control+r'''
int main(void) {
 deadline=777;flight_rounds=3;
 assert(!efs_control_drain(100,0) && rounds==4 && deadline==777);
 rounds=0;now=0;flight_rounds=100;
 assert(efs_control_drain(25,0)==-1 && rounds==3 && deadline==777);
 rounds=0;now=0;flight_rounds=0;body_pending=1;
 assert(efs_control_drain(25,0)==-1 && rounds==3 && deadline==777);
 rounds=0;now=0;body_pending=0;lease_pending=1;
 assert(efs_control_drain(25,0)==-1 && rounds==3 && deadline==777);
 rounds=0;now=0;lease_pending=0;owed=1;
 assert(efs_control_drain(25,0)==-1 && rounds==3 && deadline==777);
 owed=0;lease_pending=1;
 lease_pending=0;create_pending=1;rounds=0;now=0;
 assert(efs_control_drain(25,0)==-1&&rounds==3&&deadline==777);
 create_pending=0;rounds=0;now=0;assert(!efs_control_drain(25,0) && rounds==1);
 /* K176: a full store is a verdict: one pass, refused at once, no sleep. */
 drain_rc=EFS_ERR_QUOTA;rounds=0;now=0;
 assert(efs_control_drain(25,0)==-1&&rounds==1&&now==0&&deadline==777);
 drain_rc=0;
 rounds=0;assert(!efs_control_drain(25,1) && !rounds && deadline==777);
 /* K102: a refusal names the return codes and counters that caused it. */
 fprintf(stderr,"REFUSAL-A\n");
 drain_rc=-3;report_rc=-13;rounds=0;now=0;assert(efs_control_drain(25,0)==-1);
 fprintf(stderr,"REFUSAL-B\n");
 drain_rc=report_rc=0;body_pending=2;rounds=0;now=0;assert(efs_control_drain(25,0)==-1);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-stop-flight-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
 r=subprocess.run([str(p.with_suffix(''))],check=True,capture_output=True,text=True)
refusals=r.stderr.split('REFUSAL-A\n')[1].split('REFUSAL-B\n')
a,b=(x.strip().splitlines()[-1] for x in refusals)
assert 'ownership-rc=0 data-rc=-3 report-rc=-13 report-pending=0 report-reserved=0 report-inflight=0 dcache-pending=0 record-lock-releases-owed=0)' in a,a
assert 'passes=3 ' in a and 'ownership-rc=0 data-rc=0 report-rc=0 report-pending=0 report-reserved=0 report-inflight=0 dcache-pending=2 record-lock-releases-owed=0)' in b,b
print('stop drain: detached REPORT ownership, unresolved body refusal, deadline restoration and the named refusal PASS')
