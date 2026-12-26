"""K510 resize_file loop: a refusal (STALE) with no move of the file does not renew the request's end.

Extracts resize_file from src/client/ops.c and compiles it with stubs. The request end is live: every answered RPC
renews it (as inode_rpc.c does, STALE included); the clock is fake and advanced only by the pace pause.

F1: a refused SETATTR, then a moved file and an OK: truncate() returns 0 and the second SETATTR names the new state.
(a) always STALE with an unmoved file: the loop ends at the bound of the last real move, with the refusal (EIO at the
    boundary); the first resend is at once; later resends pause with EFS_BUSY_PACE_MS.
(b) STALE with a file that moves on each refusal for longer than the bound, then OK: truncate() returns 0.
(c) after the pace has grown, consecutive SETATTRs are at least the pace cap apart (800 ms).
(d) a caller's own deadline still ends the loop at that deadline (the fallocate shape, 8 s).
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/ops.c').read_text()
a = s.index('static int resize_file(')
f = s[a:s.index('/* K126: the victim tuple', a)]
code = r'''
#include "client_internal.h"
#include "efs/busy_pace.h"
void efs_client_row_floor_raise(efs_ino_t i){(void)i;} /* K485 */
uint64_t efs_export_chunk_rows_left(void){return 0;}
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct efs_client g_client;
#define B_MS 30000u
#define CAP 5000
static uint64_t now_ms, req_end, deadline, cur_rev = 1, cur_epoch = 7, cur_size = 42;
static uint64_t sa_ms[CAP], sa_exp[CAP][3], pause_ms[CAP];
static uint32_t sa_sec[CAP], sa_nsec[CAP];
static unsigned pause_att[CAP];
static int req_scope, getattrs, setattrs, pauses, capped, mover, pause_fails;
static int stale_left, stale_moves, stale_forever;
static int cancelled, cancel_after = -1; /* a SIGKILL to the caller after this many SETATTRs */
static uint64_t stale_until;
static int report_rc = EFS_OK, dropped_from = -1, invalidated, map_fenced, reports;
static uint32_t nsec_ctr;
static uint32_t data_chunk_size(void) {return 131072;}
static void now_ns(uint64_t *s, uint32_t *n) {*s = 10; *n = nsec_ctr++;}
static void renew(void) {if (req_scope) req_end = now_ms + B_MS;}
void efs_client_lock_dir(efs_ino_t i) {(void)i;}
void efs_client_unlock_dir(efs_ino_t i) {(void)i;}
int efs_export_get_inode(struct efs_export *e, efs_ino_t i, struct efs_inode *r) {(void)e;(void)i;memset(r,0,sizeof(*r));r->size=3*131072;return 0;}
int efs_client_stat_local(efs_ino_t i, struct efs_inode *r) {return efs_export_get_inode(&g_client.export, i, r);}
int efs_client_stat_refresh(efs_ino_t i, struct efs_inode *r) {(void)i;(void)r;assert(!"warm-cache truncate unexpectedly refreshed");return EFS_ERR_NET;}
int efs_client_report_dirty_ino(efs_ino_t i, int sync) {(void)i;assert(sync);reports++;return report_rc;}
int efs_client_rpc_getattr(efs_export_id_t e, efs_ino_t i, struct efs_inode *out) {
    (void)e;(void)i;memset(out,0,sizeof(*out));
    getattrs++;
    if (mover) cur_rev++;
    out->revision = cur_rev; out->content_epoch = cur_epoch; out->size = cur_size;
    renew();
    return EFS_OK;
}
int efs_client_rpc_setattr(efs_export_id_t e, efs_ino_t i, uint32_t mask, uint32_t mode, uid_t uid, gid_t gid,
                           uint64_t size, uint64_t mt, uint32_t mn, uint64_t at, uint32_t an, const uint64_t *ex,
                           struct efs_inode *out) {
    (void)e;(void)i;(void)mask;(void)mode;(void)uid;(void)gid;(void)size;(void)at;(void)an;
    memset(out,0,sizeof(*out));
    if (setattrs >= CAP) { capped = 1; return EFS_OK; }
    if (cancel_after >= 0 && setattrs == cancel_after) cancelled = 1;
    sa_ms[setattrs] = now_ms; memcpy(sa_exp[setattrs], ex, sizeof(sa_exp[0]));
    sa_sec[setattrs] = (uint32_t)mt; sa_nsec[setattrs] = mn;
    setattrs++;
    renew();
    int stale = stale_forever || stale_left > 0 || (stale_until && now_ms < stale_until);
    if (stale_left > 0) stale_left--;
    if (stale) {
        if (stale_moves) cur_rev++;
        return EFS_ERR_STALE;
    }
    return EFS_OK;
}
uint64_t efs_request_end_ms(void) {return req_scope ? req_end : 0;}
uint64_t efs_wait_now_ms(void) {return now_ms;}
int efs_client_retry_pause(unsigned attempt) {
    if (pause_fails) { pause_fails = 0; return EFS_ERR_BUSY; } /* case (f): the next pause refuses */
    uint64_t d = EFS_BUSY_PACE_MS(attempt);
    if (pauses < CAP) { pause_att[pauses] = attempt; pause_ms[pauses] = d; pauses++; }
    now_ms += d;
    return EFS_OK;
}
uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
int efs_client_rpc_past_deadline(void) {return (deadline && now_ms >= deadline) || (req_scope && req_end && cancelled);}
void efs_export_drop_chunks_from(struct efs_export *e, efs_ino_t i, uint32_t ci) {(void)e;(void)i;dropped_from = (int)ci;}
int efs_export_upsert_inode(struct efs_export *e, const struct efs_inode *r) {(void)e;(void)r;return 0;}
void efs_client_stage_touch(efs_ino_t i) {(void)i;}
void efs_client_map_opened(efs_ino_t ino) {(void)ino;map_fenced++;}
void efs_rdcache_invalidate(efs_ino_t i, uint32_t ci) {(void)i;(void)ci;invalidated++;}
void efs_dcache_drop_if_clean(efs_ino_t i, uint32_t ci) {(void)i;(void)ci;}
'''+f+r'''
static void reset(uint64_t start)
{
    now_ms = start; req_end = 0; deadline = 0; cur_rev = 1; cur_epoch = 7; cur_size = 42;
    getattrs = setattrs = pauses = capped = mover = 0;
    stale_left = stale_moves = stale_forever = 0; stale_until = 0;
    req_scope = 1; nsec_ctr = 0; cancelled = 0; cancel_after = -1;
}
int main(void)
{
    int rc;
    pthread_mutex_init(&g_client.idx_mu, NULL);

    /* F1: refused, the file moved, then OK: truncate returns 0 and the resend names the new state. */
    reset(1000);
    stale_left = 1; stale_moves = 1;
    rc = efs_client_truncate(1, 100);
    assert(rc == EFS_OK);
    assert(!capped && setattrs == 2);
    assert(sa_exp[0][0] == 1 && sa_exp[1][0] == 2);            /* the resend carries the moved revision */
    assert(sa_exp[1][1] == cur_epoch && sa_exp[1][2] == cur_size);
    printf("F1 STALE then moved then OK: rc %d, SETATTRs %d, resend revision %llu\n", rc, setattrs,
           (unsigned long long)sa_exp[1][0]);

    /* (a) always STALE, unmoved: the loop ends at the bound of the last real move, with the refusal. */
    reset(1000);
    stale_forever = 1;
    uint64_t t0 = now_ms;
    rc = efs_client_truncate(1, 100);
    assert(!capped);
    assert(rc == EFS_ERR_STALE);
    assert(now_ms - t0 >= B_MS && now_ms - t0 <= B_MS + 800);
    assert(setattrs >= 3 && sa_ms[1] == sa_ms[0]);              /* first resend at once */
    assert(pause_att[0] == 0 && pauses > 0);
    for (int i = 1; i < pauses; i++) assert(pause_att[i] == pause_att[i - 1] + 1 || pause_att[i] == pause_att[i - 1]);
    for (int i = 0; i < pauses; i++) assert(pause_ms[i] <= 800);
    /* (c) once the pace has grown, consecutive resends are at least the cap (800 ms) apart */
    for (int i = 6; i < setattrs; i++) assert(sa_ms[i] - sa_ms[i - 1] >= 800);
    printf("(a) always STALE, unmoved: rc %d after %llu ms, %d SETATTRs, %d pauses\n", rc,
           (unsigned long long)(now_ms - t0), setattrs, pauses);

    /* (b) STALE on a file that moves each refusal for longer than the bound, then OK: truncate returns 0. */
    reset(1000);
    stale_until = now_ms + B_MS + 10000; stale_moves = 1;
    rc = efs_client_truncate(1, 100);
    assert(!capped);
    assert(rc == EFS_OK);
    assert(now_ms >= 1000 + B_MS);
    printf("(b) STALE while moving past the bound, then OK: rc %d after %llu ms, %d SETATTRs\n", rc,
           (unsigned long long)(now_ms - 1000), setattrs);

    /* (e) SIGKILL to the caller while the file keeps moving and every answer is STALE: the call ends at the next look
     * (no bound, no deadline), and no pause runs after the kill. */
    reset(1000);
    stale_forever = 1; stale_moves = 1; mover = 0; cancel_after = 3;
    rc = efs_client_truncate(1, 100);
    assert(!capped);
    assert(rc == EFS_ERR_STALE);
    assert(setattrs == 4 && cancelled);                 /* the kill is seen at the look after the third refusal */
    assert(pauses <= 2);                                /* pauses only before the kill: attempts 0 and 1 */
    assert(now_ms - 1000 <= 2 * EFS_BUSY_PACE_MS(0) + 2 * EFS_BUSY_PACE_MS(1));
    printf("(e) SIGKILL mid-loop, always STALE and moving: rc %d, SETATTRs %d, pauses %d\n", rc, setattrs, pauses);

    /* (f) the pause after the second refusal fails once: the loop ends there with the refusal, no further SETATTR. */
    reset(1000);
    stale_forever = 1; stale_moves = 0; pause_fails = 1;
    rc = efs_client_truncate(1, 100);
    assert(!capped);
    assert(rc == EFS_ERR_STALE);
    assert(setattrs == 2 && pauses == 0);
    printf("(f) pause refused once after the second STALE: rc %d, SETATTRs %d\n", rc, setattrs);

    /* (d) a caller's own deadline (fallocate: 8 s) still ends the loop at that deadline. */
    reset(1000);
    stale_forever = 1; deadline = now_ms + 8000;
    rc = efs_client_truncate(1, 100);
    assert(!capped);
    assert(rc == EFS_ERR_STALE);
    assert(now_ms >= deadline && now_ms <= deadline + 800);
    printf("(d) caller deadline 8 s, always STALE: rc %d at %llu ms after the start\n", rc,
           (unsigned long long)(now_ms - 1000));
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = str(p.with_suffix(''))
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), '-o', exe], check=True)
    subprocess.run(wrap() + [exe], timeout=60, check=True)
print('truncate resize loop: STALE with no move ends at the bound, a moving file waits, a deadline still ends it PASS')
