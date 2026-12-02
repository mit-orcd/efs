#!/usr/bin/env python3
"""A blocked lease admission must leave time for the CREATE owning its slot."""
from pathlib import Path
import os,resource,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('efs_fuse','EFS_FUSE_RETRY_SOURCE')
a=s.index('int efs_open_retry_pass(');b=s.index('static void *efs_open_retry_worker(',a)
code=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#define EFS_OK 0
#define EFS_ERR_BUSY -13
#define EFS_ERR_AGAIN -18
static uint64_t now, budget;
static int creates, leases, consume, create_rc, backlog, unadmitted;
static uint64_t stats_now_ms(void){return now;}
static uint64_t efs_client_rpc_deadline_ms(void){return budget;}
static void efs_client_rpc_set_deadline_ms(uint64_t v){budget=v;}
#define OPEN_DRAIN_PER_PASS 4096u
static int efs_client_rpc_past_deadline(void){return budget && now>=budget;}
static int efs_open_drain_pending(void){leases++;if(unadmitted)return EFS_ERR_AGAIN;if(consume){now=budget;return EFS_ERR_BUSY;}if(backlog){backlog--;return EFS_ERR_BUSY;}return EFS_OK;}
static int append_abandon_owed(unsigned long long ino){(void)ino;return 0;}
static int sender_passes;static void append_abandon_pass(void){sender_passes++;}
static int efs_pending_create_drain(void){creates++;assert(now<budget);return create_rc;}
static int (*g_owed_hook)(void);
static int hooks,hook_rc;static int owed_stub(void){hooks++;return hook_rc;}
'''+s[a:b]+r'''
int main(void) {
 now=100;budget=0;consume=1;
 assert(efs_open_retry_pass(1100)==EFS_ERR_BUSY);
 assert(now==600 && creates==1 && leases==1 && budget==0);
 /* K191: every pass starts a refused owed sender, also one already past its deadline. */
 assert(sender_passes==1 && efs_open_retry_pass(now)==EFS_ERR_BUSY && sender_passes==2);
 now=100;budget=900;consume=1;
 assert(efs_open_retry_pass(2000)==EFS_ERR_BUSY && budget==900 && now==500);
 now=100;budget=200;consume=1;
 assert(efs_open_retry_pass(2000)==EFS_ERR_BUSY && now==150 && budget==200);
 now=100;budget=0;consume=0;create_rc=EFS_ERR_BUSY;
 assert(efs_open_retry_pass(1100)==EFS_ERR_BUSY);
 create_rc=0;assert(efs_open_retry_pass(1100)==EFS_OK);
 /* K226: a pending create does not hold the owed record-lock releases back; either one unfinished is BUSY. */
 g_owed_hook=owed_stub;hooks=0;hook_rc=0;create_rc=EFS_ERR_BUSY;
 assert(efs_open_retry_pass(1100)==EFS_ERR_BUSY && hooks==1 && "owed releases starved by a pending create");
 create_rc=0;hook_rc=EFS_ERR_BUSY;assert(efs_open_retry_pass(1100)==EFS_ERR_BUSY && hooks==2);
 hook_rc=0;assert(efs_open_retry_pass(1100)==EFS_OK && hooks==3);g_owed_hook=0;
 /* One pass drains a whole retained backlog, not one row per pass. */
 now=100;budget=0;consume=0;create_rc=0;leases=0;backlog=50;
 assert(efs_open_retry_pass(1100)==EFS_OK && !backlog && leases==51);
 /* No identity can be taken: yield directly to the queue that can free
  * capacity, retaining the refusal and the caller's existing deadline. */
 now=100;budget=0;consume=0;unadmitted=1;leases=creates=0;
 assert(efs_open_retry_pass(1100)==EFS_ERR_BUSY);
 assert(leases==1 && creates==1 && now==100 && budget==0);
 puts("retry fairness: exhausted lease budget leaves CREATE proof time; inherited deadline/result preserved PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-open-retry-fairness-') as directory:
 p=Path(directory)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
 legacy=code.replace('uint64_t split = now + share;', 'uint64_t split = deadline;')
 p.write_text(legacy)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra',str(p),'-o',str(p.with_suffix(''))],check=True)
 resource.setrlimit(resource.RLIMIT_CORE,(0,0))
 failed=subprocess.run([str(p.with_suffix(''))],capture_output=True)
 assert failed.returncode!=0,'negative control must reject lease starvation'
 print('legacy full-budget lease starvation negative control rejected PASS')
