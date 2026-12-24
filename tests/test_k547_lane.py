#!/usr/bin/env python3
"""K547: a sender that has no open of a file activates the file's second lane with the sessionless 25-byte
ACTIVATE_LANE, then publishes chunk 1 in the other group (the K543 write). The activation is the production
apply_activate_lane_cmd(); it must refuse, and a proposer publishes only after an activation that answered OK
(host_pub_pack_inner, host_report_once). Every proposer in the server appends a session, so the 25-byte form has
no legitimate sender.

Also: a REPORT that names no session is refused before anything is proposed (the head of host_report_once()), so
every publication record a member applies has a sender.

Needs libefs.a (EFS_TEST_LIBEFS names it where the tree's does not build, as on a Mac)."""
from sanitize_env import cflags, libefs, wrap  # K416: the libefs.a this harness links
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc

root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')


def part(a, b):
    i = s.index(a)
    return s[i:s.index(b, i)]


code = r'''
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "efs/raft.h"
#include "efs/session.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#define HOST_ACTIVATE_AT_LEN 25u
#define APPLY_LOG(...) ((void)0)
void efs_telemetry_log(int critical, const char *format, ...);
#define T0 1000000000000000000ull
struct efs_raft_host { struct efs_kv *kv; };
static int raft_dbg_on(void) { return 0; }
static uint64_t rd64be(const uint8_t *p) { return efs_load_be64(p); }
static void wr64be(uint8_t *p, uint64_t v) { efs_store_be64(p, v); }
''' + part('static int pack_activate_at_cmd(', '\n/* D25 floor') + \
    part('static int apply_activate_lane_cmd(', '\n/* D25 sweep commands') + r'''
struct efs_raft_host *g_host;
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int hint) { (void)hint; out->status = (uint32_t)rc; }
''' + part('static void host_report_once(', '    if (count == 0) {') + r'''
    out->status = 200; /* past the sender checks */
}
int main(void)
{
    struct efs_raft_host h = { efs_kv_mem_create() };
    struct efs_msg_inode_reply rep;
    struct efs_opid who = {.client_uuid = {0xbb}, .session_epoch = 1};
    g_host = &h;
    host_report_once(NULL, 0, NULL, 0, 0, NULL, NULL, &rep);
    assert(rep.status == EFS_INODE_RPC_UNREGISTERED);
    host_report_once(NULL, 0, NULL, 0, EFS_REPORT_F_SESSION, &who, NULL, &rep);
    assert(rep.status == 200);
    struct efs_kv *kv = h.kv;
    const struct efs_meta_attrs owner = {1000, 1000, T0};
    const uint8_t b[EFS_OPID_UUID_LEN] = {0xbb};
    efs_ino_t ino = 0;
    assert(kv && efs_meta_apply_init(kv, T0) == EFS_OK);
    assert(efs_meta_apply_create_file(kv, &owner, EFS_ROOT_INO, S_IFREG | 0600, "f", &ino) == EFS_OK);
    uint32_t ish = efs_kv_inode_shard(ino), lsh = efs_kv_lane_shard(ino, 1);
    assert(efs_raft_shard_group(ish) != efs_raft_shard_group(lsh));
    assert(efs_session_establish(kv, ish, b, 1) == EFS_OK);
    assert(efs_session_establish(kv, lsh, b, 1) == EFS_OK || efs_session_accept(kv, lsh, b, 1) == EFS_OK);
    struct efs_meta_row row = {0};
    assert(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK && !(row.active_lanes & 2));

    uint8_t cmd[HOST_ACTIVATE_AT_LEN];
    uint32_t len = 0;
    assert(pack_activate_at_cmd(cmd, &len, ino, 2, row.content_epoch) == EFS_OK && len == 25);
    int act = apply_activate_lane_cmd(&h, cmd, len, 1, efs_raft_shard_group(ish));

    struct efs_meta_pub p = {.ino = ino, .chunk_index = 1, .now = T0 + 9, .new_size = 131072 + 16,
                             .coding_profile_id = EFS_META_PROFILE_K2F1, .inode_gen = 1,
                             .ticketed = 1, .fresh_object = 1, .put_fragment_len = 1u << 16, .put_member_mask = 7};
    p.put_id = (struct efs_opid){.session_epoch = 1, .seq = 101};
    memcpy(p.put_id.client_uuid, b, sizeof(b));
    p.publication_id = p.put_id;
    p.candidate_gen = efs_meta_candidate_gen(b, 1, p.put_id.seq, 1, 0);
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
        p.ch.nodes[i] = (efs_node_id_t)(i + 1);
    int pub = -999;
    if (act == EFS_OK) {
        struct efs_put_ticket t;
        assert(efs_put_ticket_from_pub(&p, &t) == EFS_OK && efs_put_ticket_admit(kv, &t) == EFS_OK);
        pub = efs_meta_apply_publish(kv, &p);
    }
    assert(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK);
    printf("sessionless activation rc %d, lane 1 %s, publish %s (rc %d)\n", act,
           row.active_lanes & 2 ? "active" : "not active", pub == -999 ? "not sent" : "sent", pub);
    if (act == EFS_OK || (row.active_lanes & 2))
        return 1;
    efs_kv_mem_free(kv);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k547-lane-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = str(Path(d) / 't')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-w', '-I' + str(root / 'include'), str(p), libefs(), '-pthread', '-lm', '-o', exe],
                   check=True)
    subprocess.run([*wrap(), exe], check=True, timeout=15)
print('K547 lane: the sessionless activation and a sessionless REPORT are refused PASS')
