#!/usr/bin/env python3
"""release.c's last close over the real lease edges: a virtual inode releases
without a lease edge, and a momentarily full identity window is waited out at
release. The open.c edges this test used to prove are cases of
tests/test_open_interface.c (Task ER); these two are release.c's and open.h
does not expose them.
One thread, so TSan cannot see g_open_mu taken out."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
import sanitize_env
root = Path(__file__).resolve().parents[1]
text = csrc.module('efs_fuse')
def function(name):
    match = re.search(r'^(?:static )?[^\n;]*\b' + name + r'\([^;]+?\)\n\{', text, re.M)
    if not match: raise RuntimeError(name)
    return text[match.start():text.index('\n}', match.end()) + 2]
refs = text[text.index('struct efs_open_wait {'):text.index('/* Returns 1 when this is the first open')]
source = r"""
#include "client_internal.h"
static __thread uint64_t t_open_read_size;
uint64_t efs_client_map_clock(void){return 1;}
void efs_client_map_install(efs_ino_t i,const struct efs_chunk_rec *r,uint32_t n,uint64_t u,uint64_t a){(void)i;(void)r;(void)n;(void)u;(void)a;}
uint64_t efs_client_seq_next(void){return 1;} /* K485 */
void efs_client_prefetch_open(efs_ino_t i,uint64_t s){(void)i;(void)s;}
#include "efs/session.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <errno.h>
#include <unistd.h>
#include <time.h>
static _Thread_local uint64_t mock_deadline;
uint64_t efs_client_rpc_deadline_ms(void){return mock_deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){mock_deadline=d;}
static uint64_t stats_now_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
int efs_client_rpc_past_deadline(void){return mock_deadline && stats_now_ms()>=mock_deadline;}
void efs_client_opid_wait(unsigned max_ms){usleep(max_ms*1000u);}
void efs_client_opid_notify(void){}
void efs_client_busy_retry_note(void){}
static int append_abandon_owed(efs_ino_t ino){(void)ino;return 0;} /* K191: test_fuse_lease_retention.py */
struct efs_client g_client;
struct fuse_file_info { uint64_t fh, lock_owner;unsigned flock_release; };
struct efs_file_handle {uint64_t flock_owner;int flock_owner_known;};
static int efs_delegation_detach(struct fuse_file_info *fi){assert(fi);return EFS_OK;}
static struct efs_file_handle*efs_file_handle(const struct fuse_file_info*f){(void)f;return NULL;}
typedef uint64_t fuse_ino_t;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static int holds, drops, fail, block, entered, unblock, fileid_calls, close_busy;
int efs_client_rpc_getchunks_fileid(efs_export_id_t ex,efs_ino_t ino,uint64_t gen,uint32_t start,struct efs_chunk_rec *recs,uint32_t *count,uint64_t *out) {
 fileid_calls++;(void)ex;(void)ino;(void)gen;(void)start;(void)recs;(void)count;*out=99;return EFS_OK;
}
void efs_client_put_fileid_note(efs_ino_t ino,uint64_t gen) { assert(ino && gen); }
static uint64_t efs_delegation_surrenders(efs_ino_t ino) { (void)ino; return 0; }
void efs_delegation_abandon(efs_ino_t ino,uint64_t gen) { assert(ino && gen); } /* D83: only after a create's open step went out */
int efs_client_lease_begin(struct efs_client_lease_request *r,efs_ino_t ino,uint64_t gen,unsigned flags,uint64_t token) {
 assert(!r->active&&gen==99&&!token);
 if(!(flags&EFS_LEASE_EDGE_OPEN)&&close_busy){close_busy--;return EFS_ERR_BUSY;}
 *r=(struct efs_client_lease_request){.ino=ino,.generation=gen,.flags=flags,.active=1};return EFS_OK;
}
int efs_client_lease_resume(struct efs_client_lease_request *r,int probe) {
 assert(!probe&&r->active);if(r->complete)return r->result;
 int open=!!(r->flags&EFS_LEASE_EDGE_OPEN);
 pthread_mutex_lock(&gate);
 if(!r->attempted){if(open)++holds;else ++drops;}
 r->attempted=1;
 if(block==(open?1:2)) {
   entered=1;pthread_cond_broadcast(&cv);
   while(!unblock)pthread_cond_wait(&cv,&gate);
 }
 int rc=fail?EFS_ERR_IO:EFS_OK;
 if(!rc){r->complete=1;r->result=rc;}
 pthread_mutex_unlock(&gate);return rc;
}
int efs_client_lease_reset(struct efs_client_lease_request *r) {
 assert(!r->active||r->complete);memset(r,0,sizeof(*r));return EFS_OK;
}
static efs_ino_t efs_file_ino(struct fuse_file_info *fi, efs_ino_t fallback) { return fi->fh ? fi->fh : fallback; }
static void efs_file_close(struct fuse_file_info *fi) { fi->fh = 0; }
static int virt_kind(fuse_ino_t ino) { return (ino & (7ULL << 60)) != 0; }
int efs_client_note_meta_change(int force) { (void)force; return EFS_OK; }
void efs_client_stage_evict_ino(efs_ino_t ino) { (void)ino; }
static void efs_fuse_log_err(const char *where,int rc,efs_ino_t ino,uint64_t offset,size_t size,const char *path){(void)where;(void)rc;(void)ino;(void)offset;(void)size;(void)path;}
static int efs_rc_to_errno(int rc){return rc?-EIO:0;}
int efs_client_rpc_flock(efs_export_id_t ex, efs_ino_t ino, uint32_t op, uint64_t owner) {
    (void)ex; (void)ino; (void)op; (void)owner; return EFS_OK;
}
""" + csrc.hblock('efs_fuse','#define CLOSE_ADMIT_SPINS') + refs + r'''
static int open_wait_barrier(struct efs_open_ref*r,uint64_t o,uint32_t p,uint64_t a,uint64_t b,int all){(void)o;(void)p;(void)a;(void)b;(void)all;assert(!r->waits&&!r->wait_count&&!g_open_wait_nodes);return EFS_OK;}
void efs_client_append_closed(efs_ino_t i){assert(i==42);}
/* K625: no append of this mount is unstored in these cells, so the last release does not try the give-back. */
static __thread efs_ino_t t_give_back_held __attribute__((unused)), t_give_back_releaser __attribute__((unused));
uint64_t efs_client_append_granted(efs_ino_t i){(void)i;return 0;}
static int give_back_due(efs_ino_t i,int*slot,uint64_t*from){(void)i;(void)slot;(void)from;return 0;}
static void append_unlock(efs_ino_t i){(void)i;abort();}
void efs_client_give_back_unclaim(int slot){(void)slot;abort();}
void efs_open_give_back_try(efs_ino_t i){(void)i;}
void efs_open_give_back_done(void){}
int efs_client_give_back_drop(efs_ino_t i,uint64_t from){(void)i;(void)from;abort();}
static int efs_open_flock_release_locked(efs_ino_t i,uint64_t o){assert(!g_open_wait_nodes);return efs_client_rpc_flock(g_client.export_id,i,EFS_FLOCK_UN,o);}
static void efs_fuse_plock_release_desc(fuse_ino_t i,struct fuse_file_info *f){(void)i;(void)f;}
''' + '\n'.join(function(n) for n in ['efs_open_note', 'efs_open_set_leased', 'efs_open_retry_order', 'efs_close_note', 'efs_open_release_pending_run', 'efs_open_release_pending', 'efs_open_close_unadmitted', 'wb_lock_budget','efs_open_lease_resume_wait','efs_open_acquire_fileid_run','efs_open_acquire_fileid_mode','efs_open_acquire_fileid','efs_open_acquire', 'efs_fuse_release_ino']) + r"""
static void release(void) { struct fuse_file_info fi = {.fh = 42}; assert(!efs_fuse_release_ino(42, &fi)); }
int main(void) {
    struct fuse_file_info query = {.fh = 1ULL << 60};
    assert(!efs_fuse_release_ino(query.fh, &query));
    assert(!query.fh && !holds && !drops && !g_open_refs);
    /* A momentarily full identity window on the last close is waited out
     * at release (not left to the 10/s background drain). */
    assert(!efs_open_acquire(42)); close_busy = 3; int before_drops = drops;
    release(); assert(!close_busy && drops == before_drops + 1 && !g_open_refs);
    puts("release: virtual inode, CLOSE admission wait PASS");
}
"""
with tempfile.TemporaryDirectory(prefix='efs-open-lease-') as directory:
    path = Path(directory) / 'test.c'; path.write_text(source)
    command = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-pthread', *sanitize_env.cflags(), '-I' + str(root / 'include'), '-I' + str(root / 'src/client')]
    command += shlex.split(os.environ.get('LEASE_TEST_CFLAGS', ''))
    subprocess.run(command + [str(path), '-o', str(path.with_suffix(''))], check=True)
    subprocess.run([*sanitize_env.wrap(), str(path.with_suffix(''))], check=True, timeout=sanitize_env.timeout(60))
