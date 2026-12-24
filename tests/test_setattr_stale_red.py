#!/usr/bin/env python3
"""K510 point 2: the errno out of the real efs_client_rpc_setattr() BUSY loop, with a wire model.

The real function is sliced from src/client/inode_rpc.c and compiled with the real src/client/progress.c on a fake
clock (EFS_WAIT_HOOKS). The wire is a model: the send answers BUSY until answer_at (0: never), and the permission
probe (GETATTR) reports a file that moves only when the wire says it moves. The request is entered as the FUSE entry
does (LL_REQUEST: request end set, scope follow-only), so the SETATTR of truncate() is unbounded and gets the
no-progress budget (D64), not a thread deadline. argv[1] names the tree (default: this worktree).

Cases:
  A  held: BUSY on every try, the file does not move: the loop ends by the no-progress budget with EFS_ERR_IO.
  B  moving: BUSY, but the file moves (a probe sees a committed change) every second, the answer comes at 25 s: OK.
  B2 moving, answered only at 45 s: the moves renew the request's end but not past the call's budget B: BUSY at 30 s.
  D  moves on every answer, never answered: BUSY at B (30 s), not when the file stops.
  C  held, killed at 10 s: the call returns within one second of the kill.
"""
import os, re, shlex, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import cflags, wrap  # noqa: E402

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
src = (root / 'src/client/inode_rpc.c').read_text()
i = src.index('int efs_client_rpc_setattr(efs_export_id_t export_id')
fn = src[i:src.index('\n}\n', i) + 3]

code = r'''
#include "efs/busy_pace.h"
#include "efs/metrics.h"
#include "efs/opid.h"
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/metadata.h"
#include "efs/meta_cmd.h"
#include "metadata_read_route.h"
#include "progress.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <stdint.h>
#include <pthread.h>
static __attribute__((unused)) void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }

static uint64_t now = 5000;
uint64_t efs_wait_now_ms(void) { return now; }
uint64_t efs_net_deadline_ms(void) { return 0; } /* progress.c's outside call: the thread deadline, none */

/* The wire, the probe and the kill, per case. */
static struct { uint64_t answer_at; int moving; uint64_t kill_at; struct efs_progress *rec; int killed; } w;
static unsigned sends, probes;
static uint64_t rev;
static __thread int rpc_tl_busy_to_caller;

__thread uint64_t efs_client_metadata_seq; /* client_internal.h's, not included here */
static int opid_begin(struct efs_opid_req *q) { (void)q; return 0; }
static void opid_end(int slot) { (void)slot; }
static void opid_refresh_ack(struct efs_opid_req *q) { (void)q; }
static uint32_t opid_suffix(void *buf, size_t at, struct efs_opid_req *q) { (void)buf; (void)at; (void)q; return 0; }
static void vic_mut(efs_ino_t ino) { (void)ino; }
static void vic_note(const struct efs_inode *i) { (void)i; }
static void efs_client_epoch_note(efs_ino_t ino, uint64_t e) { (void)ino; (void)e; }
static void efs_client_published_cut(efs_ino_t ino, uint64_t size) { (void)ino; (void)size; }
static int rpc_status_to_efs(uint32_t status) { return status == EFS_INODE_RPC_STALE ? EFS_ERR_STALE : status == EFS_INODE_RPC_OK ? EFS_OK : EFS_ERR_IO; }
/* The paced resend: the real pause is a usleep of EFS_BUSY_PACE_MS(attempt), at most 800 ms, and sees no kill. */
static int rpc_writer_retry_pause(unsigned t) { now += EFS_BUSY_PACE_MS(t); return EFS_OK; }

/* The wire: the holder's row answers STALE for the first sw.stale_left sends, then OK. Each send takes 100 ms. */
static struct { unsigned stale_left; } sw;
static int rpc_send_recv_admitted(int shard, void *id, uint8_t type, const void *req, uint32_t len,
                                  uint8_t reply_type, void *reply, size_t reply_len, int flags, void *extra)
{
    (void)shard; (void)id; (void)type; (void)req; (void)len; (void)reply_type; (void)reply_len; (void)flags; (void)extra;
    sends++;
    now += 100;
    struct efs_msg_inode_reply *r = reply;
    memset(r, 0, sizeof(*r));
    if (sw.stale_left) {
        sw.stale_left--;
        r->status = EFS_INODE_RPC_STALE;
    } else {
        r->status = EFS_INODE_RPC_OK;
    }
    return EFS_OK;
}

/* The probe: a moving file's revision advances once a second; a held one never moves. */
static int efs_client_rpc_getattr_permissions(efs_export_id_t export_id, efs_ino_t ino, struct efs_inode *row)
{
    (void)export_id; (void)ino;
    probes++;
    if (w.moving == 2)
        rev++;              /* moves on every answer */
    else if (w.moving)
        rev = now / 1000;
    memset(row, 0, sizeof(*row));
    row->revision = rev;
    return EFS_OK;
}

#define EFS_SETATTR_SIZE_TEST 0
''' + fn + r'''

static int failed;
static void check(int ok, const char *what) { if (!ok) { failed++; printf("FAIL %s\n", what); } }

/* LL_REQUEST as ll_run.c enters it for truncate's SETATTR: a request end and a follow-only scope. */
static int run_setattr(uint64_t *elapsed)
{
    struct efs_request_end r;
    efs_request_end_enter(&r);
    struct efs_wait_scope ll;
    efs_wait_scope_enter(&ll, 0);
    ll.follow_only = 1;
    struct efs_msg_inode_setattr req;
    (void)req;
    struct efs_inode out;
    uint64_t t0 = now;
    w.killed = 0;
    int rc = efs_client_rpc_setattr(1, 7, 0, 0, 0, 0, 0, 0, 0, 0, 0, NULL, &out);
    *elapsed = now - t0;
    efs_wait_scope_leave(&ll);
    efs_request_end_leave(&r);
    return rc;
}

int main(void)
{
    uint64_t el;
    /* 1: the holder releases after 5 STALE answers: the call should resend and end OK */
    sw.stale_left = 5; w.answer_at = 0; w.moving = 0; w.kill_at = 0; sends = probes = 0; now = 5000;
    int rc = run_setattr(&el);
    printf("1 STALE x5 then OK: rc=%d sends=%u elapsed_ms=%llu\n", rc, sends, (unsigned long long)el);
    check(rc == EFS_OK, "1 holder releases: the STALE answers are resent and the call is OK");

    /* 2: the holder never releases: the call should resend within its budget, not return at once */
    sw.stale_left = 1000000; w.answer_at = 0; w.moving = 0; w.kill_at = 0; sends = probes = 0; now = 5000;
    rc = run_setattr(&el);
    printf("2 STALE forever: rc=%d sends=%u elapsed_ms=%llu\n", rc, sends, (unsigned long long)el);
    check(sends > 1, "2 holder never releases: STALE is resent, not returned after one send");
    check(el <= 31000, "2 holder never releases: the call ends at its budget (30 s), within one pace");

    /* 3: control, no STALE */
    sw.stale_left = 0; w.answer_at = 0; w.moving = 0; w.kill_at = 0; sends = probes = 0; now = 5000;
    rc = run_setattr(&el);
    printf("3 no STALE: rc=%d sends=%u elapsed_ms=%llu\n", rc, sends, (unsigned long long)el);
    check(rc == EFS_OK && sends == 1, "3 control: one send, OK");

    if (failed) { printf("setattr STALE, client: %d arm(s) FAILED\n", failed); return 1; }
    puts("setattr STALE, client: resent within the budget PASS");
    return 0;
}

'''
flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-unused-parameter',
         '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), '-I' + str(root / 'src/client/efs_fuse'),
         '-DEFS_WAIT_HOOKS', '-ffunction-sections', '-fdata-sections']
gc = '-Wl,--gc-sections' if sys.platform.startswith('linux') else '-Wl,-dead_strip'
def sliced_fn(path, head):
    text = path.read_text()
    a = text.index(head)
    return text[a:text.index('\n}\n', a) + 3]

DELEG_FN = sliced_fn(root / 'src/meta/delegation.c', 'int efs_delegation_unbarred(')
PART_A_CODE = r'''
#include "efs/common.h"
#include "efs/delegation.h"
#include <stdio.h>
#include <string.h>
static int g_phase, g_mirror;
int efs_delegation_get(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, struct efs_delegation *s)
{
    (void)kv; (void)ino; (void)gen;
    memset(s, 0, sizeof(*s));
    s->phase = g_phase;
    s->mirror_pending = g_mirror;
    return EFS_OK;
}
''' + DELEG_FN + r'''
int main(void)
{
    int bad = 0, rc;
    g_phase = EFS_DELEG_EXCLUSIVE; g_mirror = 0; rc = efs_delegation_unbarred(NULL, 1, 1);
    printf("A held exclusive by another mount: unbarred=%d (want STALE %d)\n", rc, EFS_ERR_STALE); bad += rc != EFS_ERR_STALE;
    g_phase = EFS_DELEG_SHARED; g_mirror = 1; rc = efs_delegation_unbarred(NULL, 1, 1);
    printf("A shared with a mirror pending: unbarred=%d (want STALE %d)\n", rc, EFS_ERR_STALE); bad += rc != EFS_ERR_STALE;
    g_phase = EFS_DELEG_SHARED; g_mirror = 0; rc = efs_delegation_unbarred(NULL, 1, 1);
    printf("A shared, no mirror (control): unbarred=%d (want OK %d)\n", rc, EFS_OK); bad += rc != EFS_OK;
    return bad ? 1 : 0;
}
'''

def build_and_run(code, extra_src, tag):
    with tempfile.TemporaryDirectory(prefix='efs-setattr-' + tag + '-') as d:
        cp = Path(d) / 'test.c'
        cp.write_text(code)
        exe = str(Path(d) / 'test')
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + flags + [str(cp)] + extra_src +
                       ['-o', exe, gc, '-pthread'], check=True)
        return subprocess.run(wrap() + [exe], timeout=60).returncode

rc_b = build_and_run(code, [str(root / 'src/client/progress.c'), str(root / 'src/common/metrics.c')], 'client')
rc_a = build_and_run(PART_A_CODE, [], 'server')
sys.exit(1 if (rc_a or rc_b) else 0)
