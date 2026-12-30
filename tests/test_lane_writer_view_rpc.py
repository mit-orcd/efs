#!/usr/bin/env python3
"""Exercise the production D25 RPC retry and reply-validation boundary."""
from pathlib import Path
import os, shlex, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
text = (root / 'src/client/inode_rpc.c').read_text()
start = text.index('int efs_client_rpc_lane_writer_view(')
function = text[start:text.index('\n}', start) + 2]
helper_start = text.index('static int rpc_writer_retry_pause(unsigned attempt)\n{')
helper = text[helper_start:text.index('\n}', helper_start) + 2]
hl_start = text.index('static int rpc_hintless_refused(')
hintless = text[hl_start:text.index('\n}', hl_start) + 2]
hint_start = text.index('static struct efs_conn *rpc_hint_or_voter(')
hint = text[hint_start:text.index('\n}', hint_start) + 2]
source = r'''
#include "efs/busy_pace.h"
#include "efs/protocol.h"
#define rpc_paced_conn(s,t,k,n,p) ((void)(p),rpc_hint_or_voter((s),(t),(k),(n))) /* K387: the pacing is test_k387_oneshot.py's */
#include <time.h>
static uint64_t efs_wait_now_ms(void){struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);return (uint64_t)ts.tv_sec*1000u+(uint64_t)ts.tv_nsec/1000000u;} /* K372: the injectable clock, through this harness's clock */
static void vic_mut(uint64_t i) __attribute__((unused));static void vic_mut(uint64_t i){(void)i;}
static void vic_note(const struct efs_inode *n) __attribute__((unused));static void vic_note(const struct efs_inode *n){(void)n;}
#include "efs/kv_key.h"
#include <assert.h>
#define efs_wait_scope_end_ms() ((uint64_t)0) /* no wait scope here */
#include <stdlib.h>
#include <stdio.h>
#include <time.h>
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
int efs_client_rpc_past_deadline(void) { return 0; }
struct efs_conn { int unused; };
int efs_chunk_size_valid(uint32_t cs) { return cs == EFS_MIN_CHUNK_SIZE || cs == EFS_MIN_CHUNK_SIZE * 2; }
static struct efs_conn connection;
static struct efs_msg_lane_writer_view_reply replies[8];
static unsigned calls, releases, drops, sleeps;
static int fail_send, fail_recv, fail_first, bad_type, bad_length;
static efs_node_id_t last_target;
static struct efs_conn *efs_client_conn_get(efs_node_id_t nid) {
    last_target = nid; return &connection;
}
/* K106: the hinted-member-or-voter pick under test (production text below) needs the node table and the voter pick */
static unsigned down_mask; static efs_node_id_t picked;
int efs_client_node_is_down(efs_node_id_t n) { return !!(down_mask & (1u << n)); }
#define efs_client_node_avoid efs_client_node_is_down
static struct efs_conn *raft_voter_conn_skip(uint32_t shard, efs_node_id_t *nid, efs_node_id_t skip) {
    assert(shard == efs_kv_lane_shard(123, 17));
    for (efs_node_id_t i = 1; i <= 3; ++i)
        if (i != skip && !efs_client_node_is_down(i)) { picked = *nid = i; return &connection; }
    return NULL;
}
static void efs_client_conn_drop(efs_node_id_t nid, struct efs_conn *c) {
    (void)nid; (void)c; ++drops;
}
static void efs_client_conn_release(efs_node_id_t nid, struct efs_conn *c) {
    (void)nid; (void)c; ++releases;
}
int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *p, uint32_t n) {
    (void)c; assert(type == EFS_MSG_LANE_WRITER_VIEW);
    assert(n == sizeof(struct efs_msg_lane_writer_view));
    const struct efs_msg_lane_writer_view *q = p;
    assert(q->ino == 123 && q->generation == 456 && q->chunk_index == 17 && q->chunk_size == EFS_MIN_CHUNK_SIZE);
    return fail_send;
}
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *type, void **p, uint32_t *n) {
    (void)c;
    *type = bad_type ? EFS_MSG_VERSION_REPLY : EFS_MSG_LANE_WRITER_VIEW_REPLY;
    *n = sizeof(replies[0]) - bad_length;
    *p = malloc(sizeof(replies[0])); assert(*p);
    memcpy(*p, &replies[calls++], sizeof(replies[0]));
    return fail_recv || (fail_first && calls == 1);
}
/* K106: the reply-wait hook (a real exchange in production) and the retry-peer skip: the repeat asks another voter */
void efs_client_conn_await_reply(efs_node_id_t nid, struct efs_conn *c) { (void)nid; (void)c; }
static void rpc_retry_peer(uint32_t shard, efs_node_id_t nid, efs_node_id_t *target, efs_node_id_t *skip, int f) {
    (void)shard; (void)f; *target = 0; *skip = nid;
}
static int mock_sleep(unsigned usec) { (void)usec; ++sleeps; return 0; }
#define usleep mock_sleep
static int rpc_status_to_efs(uint8_t status) {
    switch (status) {
    case EFS_INODE_RPC_OK: return EFS_OK;
    case EFS_INODE_RPC_BUSY: return EFS_ERR_BUSY;
    case EFS_INODE_RPC_STALE: return EFS_ERR_STALE;
    default: return EFS_ERR_NOT_PRIMARY;
    }
}

#include "efs/raft.h"
static struct {uint32_t node_count;} g_client = {3};
static uint32_t raft_group_voters(uint8_t g, int n) { (void)g; (void)n; return 7; }
static void rpc_forget_leader(uint8_t g, efs_node_id_t n, efs_node_id_t h) { (void)g; (void)n; (void)h; }
''' + helper + '\n' + hintless + '\n' + hint + '\n' + function + r'''
static void reset(void) {
    calls = releases = drops = sleeps = 0; down_mask = 0; picked = 0;
    fail_send = fail_recv = fail_first = bad_type = bad_length = 0; last_target = 0;
    for (unsigned i = 0; i < 8; ++i) {
        replies[i] = (struct efs_msg_lane_writer_view_reply){0};
        replies[i].chunk_size = EFS_MIN_CHUNK_SIZE; replies[i].view.ino = 123; replies[i].view.generation = 456; replies[i].view.chunk_index = 17;
    }
}
int main(void) {
    struct efs_msg_lane_writer_view_reply out, saved;
    memset(&saved, 0xa5, sizeof(saved)); out = saved;
    reset(); replies[0].view.status = EFS_INODE_RPC_NOT_PRIMARY; replies[0].view.primary_id = 2;
    replies[1].view.status = EFS_INODE_RPC_BUSY;
    assert(efs_client_rpc_lane_writer_view(123, 456, 17, EFS_MIN_CHUNK_SIZE, &out) == EFS_OK);
    assert(calls == 3 && releases == 3 && !drops && sleeps == 1 && last_target == 2);
    /* K106: a NOT_PRIMARY hint naming the member just cut (marked down) is not dialed: another voter is asked */
    reset(); down_mask = 1u << 2; replies[0].view.status = EFS_INODE_RPC_NOT_PRIMARY; replies[0].view.primary_id = 2;
    assert(efs_client_rpc_lane_writer_view(123, 456, 17, EFS_MIN_CHUNK_SIZE, &out) == EFS_OK);
    assert(calls == 2 && picked != 2 && last_target == 0 && drops == 0);
    reset(); out = saved;
    for (unsigned i = 0; i < 8; ++i) replies[i].view.status = EFS_INODE_RPC_BUSY;
    assert(efs_client_rpc_lane_writer_view(123, 456, 17, EFS_MIN_CHUNK_SIZE, &out) == EFS_ERR_BUSY);
    assert(calls == 8 && releases == 8 && !memcmp(&out, &saved, sizeof(out)));
    for (unsigned fault = 0; fault < 8; ++fault) {
        reset(); out = saved;
        if (fault == 0) ++replies[0].view.generation;
        if (fault == 1) ++replies[0].view.chunk_index;
        if (fault == 2) bad_type = 1;
        if (fault == 3) bad_length = 1;
        if (fault == 4) replies[0].view.authority_epoch = 1;
        if (fault == 6) replies[0].chunk_size *= 2;
        if (fault == 7) replies[0].reserved = 1;
        if (fault == 5) replies[0].view.history.count = EFS_FENCE_HISTORY_MAX + 1;
        assert(efs_client_rpc_lane_writer_view(123, 456, 17, EFS_MIN_CHUNK_SIZE, &out) == EFS_ERR_PROTO);
        assert(releases == 1 && !drops && !memcmp(&out, &saved, sizeof(out)));
    }
    reset(); out = saved; replies[0].view.status = EFS_INODE_RPC_STALE;
    assert(efs_client_rpc_lane_writer_view(123, 456, 17, EFS_MIN_CHUNK_SIZE, &out) == EFS_ERR_STALE);
    assert(!memcmp(&out, &saved, sizeof(out)));
    reset(); fail_send = 1;
    assert(efs_client_rpc_lane_writer_view(123, 456, 17, EFS_MIN_CHUNK_SIZE, &out) == EFS_ERR_NET);
    assert(drops == 1 && !releases && !calls);
    /* K106: a failed receive (a halted member's cut) repeats on another voter; every attempt failing ends at the attempt bound */
    reset(); fail_recv = 1;
    assert(efs_client_rpc_lane_writer_view(123, 456, 17, EFS_MIN_CHUNK_SIZE, &out) == EFS_ERR_BUSY);
    assert(drops == 8 && !releases && calls == 8);
    reset(); out = saved; fail_first = 1;
    assert(efs_client_rpc_lane_writer_view(123, 456, 17, EFS_MIN_CHUNK_SIZE, &out) == EFS_OK);
    assert(drops == 1 && releases == 1 && calls == 2);
    puts("lane writer RPC: lane routing, geometry, redirects, bounded BUSY, malformed replies and failure retention PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-writer-view-rpc-') as directory:
    path = Path(directory) / 'test.c'
    path.write_text(source)
    command = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include')]
    command += shlex.split(os.environ.get('WRITER_RPC_TEST_CFLAGS', ''))
    subprocess.run(command + [str(path), str(root / 'src/kv/kv_key.c'), '-o', str(path.with_suffix(''))], check=True)
    subprocess.run([str(path.with_suffix(''))], check=True)
