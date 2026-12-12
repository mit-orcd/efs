#!/usr/bin/env python3
"""K341: a reader's request for a read round starts the round at once when h->mu is free.

A leader must answer a read after one heartbeat round whatever its disk does. The pump thread alone began rounds, and
it can sit in a follower's log fsync() of another group (host_receive_persist drops h->mu there): the round of the
leader's own group was never begun and the read timed out with no round pending. Executes the production
read_proof_host_kick() and read_proof_host_start() with a real mutex: free mutex -> the round is begun under h->mu; mutex
held by any other thread -> returns at once without it, and the next ask begins the round (read_proof.c asks again at each
wake while its round is neither begun nor pending: tests/test_read_proof.c).
EFS_K341_SOURCE_REF=<rev> slices raft_host.c from another revision (the red-before on devel).
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout
root = Path(__file__).resolve().parents[1]
ref = os.environ.get('EFS_K341_SOURCE_REF')
s = subprocess.check_output(['git', 'show', ref + ':src/server/raft_host.c'], cwd=root, text=True) if ref else csrc.module('raft_host')
def fn(sig):
    a = s.index(sig)
    return s[a:s.index('\n}', a) + 2]
kick = (fn('void read_proof_host_start(') if 'void read_proof_host_start(' in s else 'static void read_proof_host_start(struct efs_raft_host *h){(void)h;} /* devel: no such function */') + '\n' + fn('void read_proof_host_kick(')
code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
struct efs_raft_host {pthread_mutex_t mu;};
static unsigned kicks, begun;
static int mu_held_in_start;
static struct efs_raft_host *the_host;
static void host_pump_kick(struct efs_raft_host *h){(void)h;kicks++;}
static unsigned __attribute__((unused)) host_read_start_requested(struct efs_raft_host *h){
 mu_held_in_start = pthread_mutex_trylock(&h->mu) != 0; /* held by the caller: trylock must fail */
 if (!mu_held_in_start) pthread_mutex_unlock(&h->mu);
 begun++;return 1;
}
'''+kick+r'''
int main(void){
 struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER};the_host=&h;
 /* h->mu free: the round is begun by the reader, with h->mu held, and the mutex is free again after. */
 read_proof_host_kick(&h);
 assert(kicks==1 && begun==1 && mu_held_in_start);
 assert(!pthread_mutex_trylock(&h.mu));assert(!pthread_mutex_unlock(&h.mu));
 /* h->mu busy: held by a thread that is not the pump (a reader, the read-ACK path, a proposer) while the pump sits
  * in a disk wait. No wait, no begin; the reader's next ask, after the holder lets go, begins the round. */
 assert(!pthread_mutex_lock(&h.mu));
 read_proof_host_kick(&h);
 assert(kicks==2 && begun==1);
 read_proof_host_start(&h);
 assert(begun==1);
 assert(!pthread_mutex_unlock(&h.mu));
 read_proof_host_start(&h);
 assert(begun==2 && mu_held_in_start);
 puts("K341 read round start: begun by the reader when h->mu is free, no wait when busy PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k341-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread'] + cflags() + [str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run(wrap() + [str(p.with_suffix(''))], check=True, timeout=timeout(10))
