#!/usr/bin/env python3
"""K148: host_peer_silent calls a peer silent only when it is silent in EVERY
group this node leads and the peer votes in, and at least one; a peer that
acks in one group is alive however stale its timestamp is in another (an ack
moves only on a successful AppendEntries reply, so a backtracking or
snapshotting peer is quiet in one group while live in the other). Runs the
real function from raft_host.c against stubs. argv[1] names an alternative
raft_host.c (a mutant)."""
import os, shlex, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
source = Path(sys.argv[1]).read_text() if len(sys.argv) > 1 else (root / 'src/server/raft_host.c').read_text()
begin = source.index('static int host_peer_silent(')
fn = source[begin:source.index('\n}\n', begin) + 3]
code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#define HOST_NGROUPS 2
#define HOST_ELECT_BASE 100
#define EFS_OK 0
#define EFS_RAFT_LEADER 2
struct efs_raft { int role; uint32_t voters; uint64_t lead_age, ack_age; };
struct efs_raft_peer_progress { uint64_t lead_age, ack_age; };
struct host_group { int hosted; struct efs_raft *r; };
struct efs_raft_host { pthread_mutex_t mu; int raft_id; struct host_group g[HOST_NGROUPS]; };
static int efs_raft_role(struct efs_raft *r){return r->role;}
static uint32_t efs_raft_voters(struct efs_raft *r){return r->voters;}
static int efs_raft_peer_progress(struct efs_raft *r,int peer,struct efs_raft_peer_progress *pp){
 (void)peer;pp->lead_age=r->lead_age;pp->ack_age=r->ack_age;return EFS_OK;}
''' + fn + r'''
int main(void){
 struct efs_raft a={EFS_RAFT_LEADER,7,1000,5000},b={EFS_RAFT_LEADER,7,1000,5000};
 struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER,.raft_id=1,.g={{1,&a},{1,&b}}};
 /* silent in both led groups: silent */
 assert(host_peer_silent(&h,0));
 /* acking in one group, silent in the other: alive */
 b.ack_age=3; assert(!host_peer_silent(&h,0));
 a.ack_age=3; assert(!host_peer_silent(&h,0));
 /* never heard counts as silent, but only after a full election timeout of tenure */
 a.ack_age=b.ack_age=UINT64_MAX; assert(host_peer_silent(&h,0));
 b.lead_age=10; assert(!host_peer_silent(&h,0));
 b.lead_age=1000;
 /* a group that is not led, or in which the peer does not vote, shows nothing */
 b.role=0; assert(host_peer_silent(&h,0));
 a.role=0; assert(!host_peer_silent(&h,0)); /* no led group at all: no evidence */
 a.role=b.role=EFS_RAFT_LEADER; b.voters=0; assert(host_peer_silent(&h,0));
 b.voters=7; assert(!host_peer_silent(&h,1)); /* this node itself */
 h.g[1].hosted=0; assert(host_peer_silent(&h,0));
 puts("K148 peer silence: silent only in every led group, never on tenure under one election timeout PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k148-silent-') as d:
    p = Path(d) / 'test.c'; p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=c99', '-Wall', '-Wextra', '-Werror', '-pthread', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=30)
