#!/usr/bin/env python3
"""Compile the production leader wait queue with deterministic Raft/KV seams."""
from pathlib import Path
import os
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
source = (ROOT / "src/server/raft_host.c").read_text()
start = source.index("static int lock_wait_is_head_locked(")
end = source.index("/* Revocation-barrier hook", start)
owner = source[start:end]

fixture = r'''
#define _POSIX_C_SOURCE 200809L
#include "efs/lock.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#define HOST_LOCK_LEN 65
#define HOST_LOCK_WAIT_MS 50
struct host_lock_wait {
    struct host_lock_wait *next;
    efs_ino_t ino;
    uint64_t owner;
    uint8_t uuid[EFS_OPID_UUID_LEN];
    uint32_t epoch;
    uint8_t domain, ltype;
    uint64_t start, end;
    pthread_cond_t cv;
    int abort, fenced;
};
struct efs_raft_host {
    struct efs_kv *kv;
    pthread_mutex_t wait_mu;
    struct host_lock_wait *wait_head, *wait_tail;
    uint64_t wait_grants;
    int running;
};
static int holder = 1, grants;
static int host_is_leader(struct efs_raft_host *h, uint8_t ig)
{ (void)h; (void)ig; return 1; }
static int host_leader_hint(struct efs_raft_host *h, uint8_t ig)
{ (void)h; (void)ig; return -1; }
static int host_read_index(struct efs_raft_host *h, uint8_t ig, int *hint)
{ (void)h; (void)ig; (void)hint; return EFS_OK; }
int efs_lock_blocked(struct efs_kv *kv, const struct efs_lock_req *req,
                     struct efs_lock_owner *by)
{ (void)kv; (void)req; (void)by; return __atomic_load_n(&holder, __ATOMIC_ACQUIRE); }
static int pack_lock_cmd(uint8_t *cmd, uint32_t *len, uint8_t kind,
                         const struct efs_lock_req *req)
{ (void)cmd; (void)kind; (void)req; *len = HOST_LOCK_LEN; return EFS_OK; }
static int host_propose_wait(struct efs_raft_host *h, uint8_t ig,
                             const uint8_t *cmd, uint32_t len, int *hint)
{ (void)h; (void)ig; (void)cmd; (void)len; (void)hint;
  __atomic_add_fetch(&grants, 1, __ATOMIC_SEQ_CST); return EFS_OK; }
''' + owner + r'''
struct call { struct efs_raft_host *h; struct efs_lock_req req; int result; };
static void *wait_thread(void *p)
{ struct call *c = p; c->result = host_lock_wait(c->h, 0, &c->req, NULL); return NULL; }
static int count(struct efs_raft_host *h)
{ int n=0; pthread_mutex_lock(&h->wait_mu);
  for (struct host_lock_wait *w=h->wait_head; w; w=w->next) n++;
  pthread_mutex_unlock(&h->wait_mu); return n; }
static void await_count(struct efs_raft_host *h, int target)
{ for (int i=0;i<200;i++) {
    if (count(h)==target) return;
    struct timespec pause={.tv_nsec=1000000}; nanosleep(&pause,NULL);
  } assert(count(h)==target); }
int main(void)
{
  struct efs_raft_host h={.running=1};
  struct call a={.h=&h}, b={.h=&h};
  pthread_t ta,tb;
  assert(!pthread_mutex_init(&h.wait_mu,NULL));
  a.req.ino=4097; a.req.owner.id=7; a.req.owner.epoch=1;
  a.req.domain=EFS_LOCK_FCNTL; a.req.type=EFS_LOCK_EX;
  a.req.start=0; a.req.end=100;
  b.req=a.req;
  assert(!pthread_create(&ta,NULL,wait_thread,&a));
  await_count(&h,1);
  /* The first RPC's client fd has closed. The owner function receives no
   * connection handle, so the same request can enter again on another fd. */
  assert(!pthread_create(&tb,NULL,wait_thread,&b));
  await_count(&h,2);
  __atomic_store_n(&holder,0,__ATOMIC_RELEASE);
  pthread_mutex_lock(&h.wait_mu);
  lock_wait_signal_locked(&h,a.req.ino);
  pthread_mutex_unlock(&h.wait_mu);
  assert(!pthread_join(ta,NULL)); assert(!pthread_join(tb,NULL));
  assert(a.result==EFS_OK && b.result==EFS_OK);
  assert(grants==2);
  assert(count(&h)==0);
  assert(!pthread_mutex_destroy(&h.wait_mu));
  puts("K120 baseline: identical WAITs queue twice and both propose GRANT");
}
'''

with tempfile.TemporaryDirectory(prefix="efs-k120-") as temp:
    path = Path(temp)
    (path / "k120.c").write_text(fixture)
    cmd = (shlex.split(os.environ.get("CC", "cc")) +
           ["-std=c11", "-Wall", "-Wextra", "-Werror", "-pthread",
            "-I" + str(ROOT / "include"), str(path / "k120.c"),
            "-o", str(path / "k120")])
    subprocess.run(cmd, check=True)
    subprocess.run([str(path / "k120")], check=True)
