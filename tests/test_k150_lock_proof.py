#!/usr/bin/env python3
"""K150: host_lock_receipt_proof (the WAIT/FLOCK replay proof of raft_host.c) compiled from the production source with
a scripted floor: a seq at or below the floor answers STALE from the floor in both seq spaces without reading the
window, a floor error is returned as it is, an absent window is a miss, a recorded receipt is a hit."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('static int host_lock_receipt_proof(')
fn = s[a:s.index('\n}\n', a) + 3]
assert 'EFS_ERR_STALE' in fn and 'efs_session_floor_covers' in fn
code = r'''
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/opid.h"
#include "efs/session.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <string.h>
struct efs_raft_host { struct efs_kv *kv; };
static uint64_t floor_op, floor_wait; static int floor_rc; static int last_space = -1;
int efs_session_floor_covers(struct efs_kv *kv, uint32_t sh, const uint8_t u[EFS_OPID_UUID_LEN], uint32_t e, int sp, uint64_t seq) {
    (void)kv; (void)sh; (void)u; (void)e; last_space = sp;
    if (floor_rc) return floor_rc;
    return seq <= (sp == EFS_FLOOR_WAIT ? floor_wait : floor_op) && (sp == EFS_FLOOR_WAIT ? floor_wait : floor_op);
}
''' + fn + r'''
static void put(struct efs_kv *kv, efs_ino_t ino, int wait, const struct efs_opid_req *q) {
    uint8_t k[EFS_KV_KEY_MAX], out[EFS_OPID_VAL_MAX]; uint32_t kl = 0, on = sizeof(out);
    struct efs_opid_reply r = {.seq = q->id.seq, .rc = EFS_OK, .ino = ino};
    assert(!(wait ? efs_kv_key_wait_window(efs_kv_inode_shard(ino), q->id.client_uuid, q->id.session_epoch, k, &kl)
                  : efs_kv_key_opid(efs_kv_inode_shard(ino), q->id.client_uuid, q->id.session_epoch, k, &kl)));
    assert(!efs_opid_fold(NULL, 0, q->id.client_uuid, q->id.session_epoch, q, &r, out, &on));
    assert(!efs_kv_put(kv, k, kl, out, on));
}
int main(void) {
    struct efs_raft_host h = {.kv = efs_kv_mem_create()};
    struct efs_opid_req q = {.id = {.client_uuid = {1}, .session_epoch = 1, .seq = 5}};
    struct efs_opid_reply rep;
    assert(h.kv);
    assert(host_lock_receipt_proof(&h, 42, &q, 0, &rep) == 0);              /* no window: a miss */
    put(h.kv, 42, 0, &q);
    assert(host_lock_receipt_proof(&h, 42, &q, 0, &rep) == 1 && rep.rc == EFS_OK);
    floor_op = 5;                                                          /* covered: STALE from the floor */
    assert(host_lock_receipt_proof(&h, 42, &q, 0, &rep) == 1 && rep.rc == EFS_ERR_STALE && rep.seq == 5 && !rep.ino && last_space == EFS_FLOOR_OP);
    floor_op = 4;
    assert(host_lock_receipt_proof(&h, 42, &q, 0, &rep) == 1 && rep.rc == EFS_OK);   /* above the floor: the window answers */
    q.id.seq = 7; floor_wait = 7;
    assert(host_lock_receipt_proof(&h, 42, &q, 1, &rep) == 1 && rep.rc == EFS_ERR_STALE && last_space == EFS_FLOOR_WAIT);
    assert(host_lock_receipt_proof(&h, 42, &q, 0, &rep) == 0);              /* the op space floor 4 does not cover seq 7 */
    floor_rc = EFS_ERR_PROTO;
    assert(host_lock_receipt_proof(&h, 42, &q, 0, &rep) == EFS_ERR_PROTO);
    efs_kv_mem_free(h.kv);
    puts("k150 lock receipt proof: floor answers STALE in both spaces, floor errors propagate, window answers above it PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k150-lp-') as td:
    path = Path(td)/'t.c'; path.write_text(code)
    binary = path.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                   ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-I' + str(root/'include'),
                    str(path), str(root/'src/sim/opid.c'), str(root/'src/kv/kv_mem.c'), str(root/'src/kv/kv_key.c'),
                    '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=10)
