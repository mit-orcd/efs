#!/usr/bin/env python3
"""A command larger than a cohort slot flushes the cohort and goes out alone, in order.

Cohort slots hold HOST_CMD_COHORT_CMD_MAX bytes (a symlink-bearing PREPARE is
larger). One oversized command between two small ones must be proposed after
the first and before the third; exactly slot-sized stays captured. Cost: the
oversized command and the cohort it flushes no longer share one fsync.
"""
from pathlib import Path
import os, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]; s = csrc.module('raft_host')
a = s.index('#define HOST_CMD_COHORT_MAX'); b = s.index('/* DECIDE COMMIT at the coordinator', a)
code = r'''
#include "efs/raft.h"
#include <assert.h>
#include <pthread.h>
#include <string.h>
#include <stdio.h>
struct efs_raft {int role;};struct efs_raft_disk {int depth;};
struct efs_raft_host {pthread_mutex_t mu;struct efs_raft_disk *disk;struct efs_raft r;};
struct host_idx_ref {uint8_t group;uint64_t idx,term;};
static unsigned nprop;static uint8_t order[16];static uint32_t sizes[16];
static struct efs_raft *group_raft(struct efs_raft_host *h,uint8_t g){(void)g;return &h->r;}
int efs_raft_role(const struct efs_raft *r){return r->role;}
uint32_t efs_raft_voters(const struct efs_raft *r){(void)r;return 7;}
static int efs_raft_disk_sync_hold(struct efs_raft_disk *d){d->depth++;return 0;}
static int host_propose_mode(struct efs_raft_host*h,uint8_t g,const uint8_t*p,uint32_t n,uint64_t*i,uint64_t*t,int*hint,int local){
 (void)h;(void)g;(void)hint;(void)local;order[nprop]=p[0];sizes[nprop]=n;*i=++nprop;*t=3;return 0;}
static int host_propose(struct efs_raft_host*h,uint8_t g,const uint8_t*p,uint32_t n,uint64_t*i,uint64_t*t,int*hint){return host_propose_mode(h,g,p,n,i,t,hint,0);}
'''+s[a:b]+r'''
static int host_report_release(struct efs_raft_host*h,int held){assert(held && h->disk->depth);h->disk->depth--;return 0;}
static uint8_t big[HOST_CMD_COHORT_CMD_MAX+1];
int main(void){
 struct efs_raft_disk d={0};struct efs_raft_host h={.disk=&d,.r={.role=EFS_RAFT_LEADER}};
 pthread_mutex_init(&h.mu,NULL);
 struct host_idx_ref r[4]={0};uint8_t one[1]={'1'},three[1]={'3'};int hint=0;
 struct host_command_cohort c;
 memset(big,'2',sizeof big);
 host_command_cohort_begin(&c,&h);
 assert(host_command_cohort_add(&h,&r[0],one,1,&hint)==0 && nprop==0 && c.n==1);
 assert(host_command_cohort_add(&h,&r[1],big,sizeof big,&hint)==0);
 /* flushed the small one first, then proposed the oversized one alone */
 assert(nprop==2 && order[0]=='1' && order[1]=='2' && sizes[1]==sizeof big && c.n==0);
 assert(r[0].idx==1 && r[1].idx==2);
 assert(host_command_cohort_add(&h,&r[2],three,1,&hint)==0 && nprop==2 && c.n==1);
 assert(host_command_cohort_end(&c,0,&hint)==0);
 assert(nprop==3 && order[2]=='3' && r[2].idx==3 && !host_command_capture);
 /* exactly slot-sized stays in the cohort */
 host_command_cohort_begin(&c,&h);
 assert(host_command_cohort_add(&h,&r[3],big,HOST_CMD_COHORT_CMD_MAX,&hint)==0 && nprop==3 && c.n==1);
 assert(host_command_cohort_end(&c,0,&hint)==0 && nprop==4);
 /* outside a cohort an oversized command is proposed at once */
 assert(host_command_cohort_add(&h,&r[0],big,sizeof big,&hint)==0 && nprop==5);
 puts("cohort oversize: flush, propose alone in order, slot-sized stays captured PASS");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-cohort-oversize-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    flags = ['-fsanitize=address,undefined'] if os.getenv('EFS_TEST_SANITIZE') == '1' else []
    subprocess.run(['cc', *flags, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation', '-pthread',
                    '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
