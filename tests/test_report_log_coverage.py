#!/usr/bin/env python3
"""Production REPORT/background durability flags follow completed log coverage; K205: a report proposes the batches it
forwards only after it has written this member's log and released its hold."""
from pathlib import Path
import subprocess
import re
import tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
def fn(name):
 # Require a definition: a forward declaration is not executable coverage.
 match=re.search(r'static int '+re.escape(name)+r'\([^;{]*\)\s*\{',s)
 assert match is not None,name
 a=match.start();return s[a:s.index('\n}',a)+2]
code=r'''
#include "efs/common.h"
#include <assert.h>
#include <stdint.h>
#include <pthread.h>
#include <string.h>
struct efs_raft_disk {int unused;};struct efs_raft {int unused;};
struct efs_raft_host {struct efs_raft_disk *disk;pthread_mutex_t mu;int raft_id;};
static uint64_t covered,synced=1000,last_marked;static unsigned marks,releases,kicks,broadcasts,applies;static int release_rc,durable_rc;
enum{WP_HOLD,WP_MU,WP_APPEND,WP_SPIN,WP_PERSIST,WP_MU_AFTER,WP_PROPOSE,WP_COMMIT_APPLY,WP_WAKE,WP_VERDICT,WP_APPLY,WP_COVER,WP_REPORT_MU};__attribute__((unused)) static inline int write_prof_on(void){return 0;}__attribute__((unused)) static inline uint64_t wprof_now(void){return 0;}__attribute__((unused)) static inline void wprof_add(int p,uint64_t us){(void)p;(void)us;}__attribute__((unused)) static inline void wprof_tick(void){}
static uint64_t efs_raft_disk_synced_bytes(struct efs_raft_disk*d){assert(d);return synced;}
static uint64_t efs_raft_disk_covered_index(struct efs_raft_disk*d,uint32_t g,uint64_t end){assert(d && g==2 && end==synced);return covered;}
static int efs_raft_durable(struct efs_raft*r,uint64_t i){assert(r);marks++;applies++;last_marked=i;return durable_rc;}
static int efs_raft_note_durable(struct efs_raft*r,uint64_t i){assert(r);marks++;last_marked=i;return durable_rc;}

static char order[32];static unsigned said;
static int efs_raft_disk_sync_release_wait(struct efs_raft_disk*d){assert(d);releases++;order[said++]='R';return release_rc;}
static void host_note_durable_synced(struct efs_raft_host*h){assert(h);broadcasts++;}
static void host_pump_kick(struct efs_raft_host*h){assert(h);kicks++;}
#define HOST_NGROUPS 4
''' + s[s.index('struct host_pub_batch {'):].split('\n};')[0] + '\n};\n' + r'''
static int leader_of[16],refused[HOST_NGROUPS];
static int host_local_leader(struct efs_raft_host*h,uint8_t g){assert(h);return leader_of[g];}
static struct host_pub_batch bat[HOST_NGROUPS];
static int host_pub_batch_finish(struct efs_raft_host*h,struct host_pub_batch*b,int*hint)
{assert(h&&hint);order[said++]=(char)('0'+(b-bat));return refused[b-bat];}
static int host_report_release(struct efs_raft_host*,int);
''' +fn('host_mark_durable_covered')+fn('host_report_release')+fn('host_report_submit')+r'''
/* Batches 0 and 2 hold records for groups 0 and 2, batch 1 and 3 are empty; this member is 1 and `away` leads what it
 * does not. */
static void submit(struct efs_raft_host*h,int held,int away0,int away2,int fail,const char*want,int want_held,int want_log,int want_rc)
{
 int hint=0,log_rc=EFS_OK;
 for(int i=0;i<16;i++)leader_of[i]=7;
 leader_of[0]=away0?7:1;leader_of[2]=away2?7:1;
 for(int i=0;i<HOST_NGROUPS;i++){bat[i]=(struct host_pub_batch){.group=(uint8_t)(i==2?2:i==0?0:9),.len=i==0||i==2};}
 memset(order,0,sizeof(order));said=0;release_rc=fail;
 int rc=host_report_submit(h,bat,&held,&hint,&log_rc);
 assert(!strcmp(order,want)&&held==want_held&&log_rc==want_log&&rc==want_rc);
}
int main(void){struct efs_raft_disk disk={0};struct efs_raft raft={0};struct efs_raft_host h={.disk=&disk,.mu=PTHREAD_MUTEX_INITIALIZER};
 covered=40;assert(!host_mark_durable_covered(&h,2,&raft,41) && !marks);
 covered=41;assert(!host_mark_durable_covered(&h,2,&raft,41) && marks==1 && last_marked==41);
 covered=45;durable_rc=EFS_ERR_IO;assert(host_mark_durable_covered(&h,2,&raft,41)==EFS_ERR_IO && last_marked==45);
 release_rc=EFS_ERR_IO;assert(host_report_release(&h,1)==EFS_ERR_IO && releases==1 && !broadcasts && !kicks);
 release_rc=EFS_OK;assert(!host_report_release(&h,1) && releases==2 && broadcasts==1 && kicks==1);
 assert(!host_report_release(&h,0) && releases==2 && broadcasts==2 && kicks==2);
 assert(!applies); /* Disk-backed handler paths only note; no apply callback. */
 h.raft_id=1;
 submit(&h,1,0,0,EFS_OK,"0123",1,EFS_OK,EFS_OK);          /* all led here: one hold, written by the caller */
 submit(&h,1,0,1,EFS_OK,"013R2",0,EFS_OK,EFS_OK);         /* own batches, the log, then the forwarded one */
 submit(&h,1,1,0,EFS_OK,"123R0",0,EFS_OK,EFS_OK);
 submit(&h,1,1,1,EFS_OK,"13R02",0,EFS_OK,EFS_OK);
 submit(&h,0,1,1,EFS_OK,"0123",0,EFS_OK,EFS_OK);          /* no hold: nothing to release */
 submit(&h,1,0,1,EFS_ERR_IO,"013R",0,EFS_ERR_IO,EFS_OK);  /* nothing is proposed behind a failed log write */
 refused[2]=EFS_ERR_BUSY;refused[3]=EFS_ERR_STALE;        /* every batch is tried; the first refusal is returned */
 submit(&h,1,0,0,EFS_OK,"0123",1,EFS_OK,EFS_ERR_BUSY);
 submit(&h,1,0,1,EFS_OK,"013R2",0,EFS_OK,EFS_ERR_STALE);
 h.disk=NULL;durable_rc=0;assert(!host_mark_durable_covered(&h,2,&raft,99) && applies==1 && last_marked==99);
 pthread_mutex_destroy(&h.mu);return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-report-log-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
# Check all three former unchecked index announcements use the tested guard.
for name,end in [('host_propose_impl','static int host_propose('),('host_bg_propose','static int host_gc_propose(')]:
 a=s.index('static int '+name+'(');b=s.index(end,a)
 assert 'rc = efs_raft_durable(r,' not in s[a:b]
a=s.index('static void host_report_once(');b=s.index('\n}',a)
assert 'efs_raft_durable(' not in s[a:b]
assert 'host_report_release(h, held)' in s[a:b]
assert 'host_report_submit(h, bat, &held, &hint, &sync_rc)' in s[a:b]
print('REPORT/shared log: uncovered suffix waits, covered index only, sync failure refusal, forwarded batches after the log '
      'write and background call sites PASS')
