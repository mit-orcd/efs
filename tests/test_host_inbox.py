#!/usr/bin/env python3
"""Compile the actual bounded inbox slicing and pump wake checks."""
from pathlib import Path
import os,re,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
take=s.index('static int host_inbox_take(');take_end=s.index('\n}',take)+2
poll=s.index('static int host_pump_poll_timeout(');poll_end=s.index('\n}',poll)+2
limit=int(re.search(r'#define HOST_INBOX_SLICE_MAX\s+(\d+)',s).group(1))
assert 'n=host_inbox_take(h,local);' in s
assert 'poll(&pfd, 1, host_pump_poll_timeout(h))' in s
# K119: a group goes live only after the durable import mark was read.
att=s.index('static int attach_replica(');att=s[att:s.index('\n}\n',att)]
assert att.index('efs_raft_restore_applied(')<att.index('snap_import_mark_load(')<att.index('host_publish_view('),'attach_replica must load the import mark before the group goes live'
bad=att[att.index('recovered=snap_import_mark_load(h,&h->g[gi]);'):att.index('host_publish_view(')]
assert 'if (recovered!=EFS_OK) {' in bad and 'return recovered;' in bad and 'h->g[gi].r = NULL;' in bad,'attach_replica must return a failed mark load with nothing hosted'

code=r'''
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#define HOST_TICK_US 5000
#include "efs/raft_frame.h"
#include "efs/wire.h"
#define HOST_INBOX_MAX 256
#define HOST_NGROUPS 2
struct host_inbox_item {uint8_t *buf;uint32_t len;uint64_t queued_us;int read_noted;};
struct efs_raft_host {pthread_mutex_t inbox_mu;int inbox_n;uint64_t inbox_bytes;struct host_inbox_item inbox[HOST_INBOX_MAX];};
'''+f'#define HOST_INBOX_SLICE_MAX {limit}\n'+s[take:take_end]+s[poll:poll_end]+r'''
int main(void) {
 /* A popped FIFO prefix cannot reorder an old tail behind new arrivals or
  * sleep waiting for a drained eventfd. */
 struct efs_raft_host h={.inbox_mu=PTHREAD_MUTEX_INITIALIZER};
 struct host_inbox_item prefix[256];
 unsigned next=200,expected=0;uint64_t accounted=0;
 for(unsigned i=0;i<next;i++) {
  h.inbox[i]=(struct host_inbox_item){.buf=(void*)(uintptr_t)(i+1),.len=80+17*i,.queued_us=i,.read_noted=i%2};
  h.inbox_bytes+=h.inbox[i].len;
 }
 h.inbox_n=200;
 assert(host_pump_poll_timeout(&h)==0);
 while(h.inbox_n) {
  int n=host_inbox_take(&h,prefix);
  assert(n>0 && n<=HOST_INBOX_SLICE_MAX);
  uint64_t want=0;
  for(int i=0;i<n;i++) {
   assert(prefix[i].queued_us==expected && prefix[i].buf==(void*)(uintptr_t)(expected+1));
   assert(prefix[i].read_noted==(int)(expected%2));
   want+=80+17*expected++;
  }
  accounted+=want;
  uint64_t remaining=0;for(int i=0;i<h.inbox_n;i++)remaining+=h.inbox[i].len;
  assert(h.inbox_bytes==remaining);
  assert(host_pump_poll_timeout(&h)==(h.inbox_n?0:5));
  if(next<256) {
   /* Arrival after the pop appends behind every older retained frame. */
   pthread_mutex_lock(&h.inbox_mu);
   h.inbox[h.inbox_n++]=(struct host_inbox_item){.buf=(void*)(uintptr_t)(next+1),.len=80+17*next,.queued_us=next,.read_noted=next%2};
   h.inbox_bytes+=80+17*next++;
   pthread_mutex_unlock(&h.inbox_mu);
   assert(host_pump_poll_timeout(&h)==0);
  }
 }
 assert(expected==256 && accounted==256*80+17*(255*256/2));
 assert(!host_inbox_take(&h,prefix));
 assert(host_pump_poll_timeout(&h)==5);
 pthread_mutex_destroy(&h.inbox_mu);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-host-inbox-') as d:
 p=Path(d)/'test.c';p.write_text(code);binary=p.with_suffix('')
 flags=['-fsanitize=address,undefined','-fno-omit-frame-pointer'] if os.environ.get('EFS_TEST_SANITIZE')=='1' else []
 subprocess.run([os.environ.get('CC','cc'),*flags,'-std=c99','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(binary)],check=True)
 subprocess.run([str(binary)],check=True)
print('host inbox: bounded FIFO slices, exact byte accounting and backlog wakes PASS')

# Wall heartbeat cadence survives a coarse pump without advancing an election
# clock or counting the past interval after a newly received leader contact.
a=s.index('static int host_heartbeat_due(');body=s[a:s.index('\n}',a)+2]
code=r'''
#include <assert.h>
#include <stdint.h>
#define HOST_TICK_US 5000u
#define HOST_HB_TICKS 10u
'''+body+r'''
int main(void){uint64_t last=1000000;
 for(unsigned i=0;i<50000;i++)assert(!host_heartbeat_due(1000000+i,&last,10000));
 assert(!host_heartbeat_due(1050000,&last,9999)&&last==1000000);
 assert(last==1000000&&host_heartbeat_due(1050000,&last,10000)&&last==1050000);
 assert(host_heartbeat_due(1259001,&last,10000)&&last==1250000);
 assert(!host_heartbeat_due(1259002,&last,10000));assert(!host_heartbeat_due(100,&last,10000));
 assert(host_heartbeat_due(1300000,&last,10000)&&last==1300000);
 assert(host_heartbeat_due(UINT64_MAX,&last,10000));assert(!host_heartbeat_due(UINT64_MAX,&last,10000));
}
'''
with tempfile.TemporaryDirectory(prefix='efs-host-heartbeat-') as d:
 p=Path(d)/'test.c';p.write_text(code)
 subprocess.run([os.environ.get('CC','cc'),'-std=gnu11','-Wall','-Wextra','-Werror',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
assert 'efs_raft_heartbeat(h->g[i].r)' in s
print('host heartbeat: no early sends, slow-cycle cadence, fractional carry, one coalesced event after huge pause PASS')
