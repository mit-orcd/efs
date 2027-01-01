"""Shared harness for the K510 behaviour units (sliced C, no host).

Each unit compiles the real site functions from the tree on a virtual clock. What is real: the request-end functions
(progress.c), the LL_REQUEST scope of ll_run.c, the bodies of the functions named by the unit. What is stubbed: the
clock, the wait scope and the kill watch, and the RPC layer's past-deadline check, which follows inode_rpc.c's
efs_client_rpc_past_deadline (the thread's deadline, or a killed caller under a request end). A unit's RPC leaf is a send
loop, one second per step: it ends when the layer says the call is past its end, or when the holder releases the file.

Ruling (fable, via the tech lead): BUSY file_held is not progress and renews nothing. A killed caller is cut only under a
request end (inode_rpc.c). Cases every unit states: held (EIO at 30 s), silent (EIO at 30 s), killed 1 s in (the call
ends within a second of the kill, under the request's end).
"""
import re
from pathlib import Path

import csrc


def function(src, name):
    m = re.search(r'^(?:static )?(?:int|void|uint64_t) ' + name + r'\([^;]+?\)\n\{', src, re.M)
    if not m:
        raise SystemExit(f'{name} not found')
    return src[m.start():src.index('\n}', m.end()) + 2] + '\n'


def between(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


def tree_text(root):
    return {
        'progress': (Path(root) / 'src/client/progress.c').read_text(),
        'rpc': (Path(root) / 'src/client/inode_rpc.c').read_text(),
        'll': csrc.module('efs_fuse'),
    }


def request_end_c(progress_src):
    """progress.c: the request-end clock and its enter/renew/leave/ms functions, verbatim."""
    return between(progress_src, 'static __thread uint64_t t_request_end;', '#ifndef EFS_WAIT_HOOKS')


# K517: what the reply mapping needs beside the harness's fuse_reply_err stub (fuse_internal.h's value, verbatim)
FIND_LIMIT = re.search(r'^#define EFS_ERRNO_FIND_LIMIT .*\n',
                       (Path(__file__).resolve().parents[1] / 'src/client/efs_fuse/fuse_internal.h').read_text(), re.M).group(0)


def reply_c(ll_src):
    """ll_run.c: ll_reply_err(), the one errno mapping (K517), verbatim; it calls the harness's fuse_reply_err."""
    return FIND_LIMIT + between(ll_src, 'void ll_reply_err(', '#define fuse_reply_err(req, err)')


# weak: a harness that also links the real progress.c (it defines these) takes the real ones
REFUSAL_TAKE_STUB = ('__attribute__((weak)) int efs_refusal_take(int *rc, unsigned *sends) { (void)rc; (void)sends; return 0; }\n'
                     '__attribute__((weak)) void efs_refusal_clear(void) {}\n')


def ll_scope_c(ll_src):
    """ll_run.c: the reply mapping, ll_reply_err, struct ll_request, ll_request_leave and the LL_REQUEST macro, verbatim."""
    return REFUSAL_TAKE_STUB + reply_c(ll_src) + between(ll_src, '#define fuse_reply_err(req, err)', 'q.scope.follow_only = 1; fuse_kill_watch()') + 'fuse_kill_watch()\n'


# Stubs shared by every unit: the clock, the wait scope, the kill watch, and the past-deadline model.
COMMON_HEAD = r'''
#include <efs/metadata.h>
#include <efs/protocol.h>
#include "delegation_fixture.h"
#include "progress.h"
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
typedef uint64_t fuse_ino_t;
typedef void *fuse_req_t;
struct fuse_file_info {uint64_t fh; int flags;};
#define FALLOC_FL_KEEP_SIZE 1
static fuse_req_t t_req;
static uint64_t ll_t0;
static uint64_t efs_client_metadata_seq;
static uint64_t now, deadline, reply_at, kill_at, release_at;
static int silent, reply_err;
/* K398: LL_REPLACED's question; no other cluster here. */
static __attribute__((unused)) int efs_client_other_cluster(void){return 0;}
static uint64_t stats_now_ms(void){return now;}
/* K490: the truncate step's two cache calls; no cache here. */
static __attribute__((unused)) void efs_dcache_truncate_scope(int on){(void)on;}
static __attribute__((unused)) void efs_dcache_truncate_unread(efs_ino_t i, uint64_t n){(void)i;(void)n;}
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
/* K510: the unfixed head still calls this (a no-op here); the fixed tree never does. */
static __attribute__((unused)) void efs_client_rpc_set_busy_end_ms(uint64_t e){(void)e;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
uint64_t efs_wait_now_ms(void){return now;}
int efs_wait_cancelled(void){return kill_at && now >= kill_at;}
void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t absolute_ms){(void)s;(void)absolute_ms;}
void efs_wait_scope_leave(struct efs_wait_scope *s){(void)s;}
void fuse_kill_watch(void){}
int fuse_interrupt_end(int rc){return rc;}
/* inode_rpc.c efs_client_rpc_past_deadline: the thread's deadline, or a killed caller under a request end. */
static int efs_client_rpc_past_deadline(void){
    uint64_t d = efs_client_rpc_deadline_ms(), e = efs_request_end_ms();
    uint64_t bound = d && e ? (d < e ? d : e) : (d ? d : e);
    return (bound && now >= bound) || (e && efs_wait_cancelled());
}
'''
