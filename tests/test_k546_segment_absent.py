#!/usr/bin/env python3
"""K546, segments: a segment object missing from this member's store alone is not proof that the segment is dead.

Compiles segment_acceptable (reclaim.c), whose OK lets the segment file be deleted, with the host's
server_raft_host_pack_state under it, over stubs: this member hosts the group and its store has no such object. Red on devel while another voter holds it. peer_has_object is what the other voters would
answer and host_peer_pack_object a name for that query, which a fix may change. Control: absent everywhere.
"""
import subprocess, tempfile
from pathlib import Path

import csrc
from sanitize_env import cflags

def cut(s, head):
    a = s.index(head)
    return s[a:s.index('\n}\n', a) + 3]


fn = cut(csrc.module('raft_host'), 'int server_raft_host_pack_state(') + cut(
    (csrc.root / 'src/server/reclaim.c').read_text(), 'static int segment_acceptable(')

C = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "efs/common.h"
#define EFS_PACK_ACTIVE 1
#define EFS_PACK_READ_DEGRADED_BAD 0x80000000u
struct efs_pack_object { struct { int phase; } ledger; };
struct efs_reclaim_item { uint32_t export_id; uint64_t ino, generation; };
struct efs_raft_host { void *kv; int raft_id; };
static struct efs_raft_host host = { &host }, *g_host = &host;
static int peer_has_object;
__attribute__((unused)) static int host_peer_pack_object(uint32_t g, uint64_t id) { (void)g; (void)id; return peer_has_object; }
static uint64_t server_raft_host_read_stamp(void) { return 0; }
static int server_raft_host_read_stable(uint64_t s) { (void)s; return 1; } /* K664 */
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static int efs_pack_group_anchor(uint32_t g) { (void)g; return 1; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
static int host_pack_object_remote(struct efs_raft_host *h, uint32_t g, uint64_t id, uint64_t gen,
                                   struct efs_pack_object *o, uint32_t *d)
{ (void)h; (void)g; (void)id; (void)gen; (void)d; o->ledger.phase = EFS_PACK_ACTIVE; return peer_has_object ? EFS_OK : EFS_ERR_NOT_FOUND; }
/* the fix passes how many absent answers this member already counts as its own */
#define host_pack_object_remote(h, g, id, gen, o, d, ...) host_pack_object_remote(h, g, id, gen, o, d)
__attribute__((unused)) static uint32_t host_route_voters(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 7u; }
__attribute__((unused)) static int hosts_group(int rid, uint32_t v) { return (v >> rid) & 1u; }
static int efs_pack_object_get(void *kv, uint32_t g, uint64_t id, uint64_t gen, struct efs_pack_object *o)
{ (void)kv; (void)g; (void)id; (void)gen; (void)o; return EFS_ERR_NOT_FOUND; }
static uint32_t host_pack_degraded_mask(struct efs_raft_host *h, uint32_t g, uint64_t id, uint64_t gen)
{ (void)h; (void)g; (void)id; (void)gen; return 0; }
static int server_raft_host_pack_object(uint32_t g, uint64_t id, uint64_t gen, struct efs_pack_object *o);
@FN@
static int server_raft_host_pack_object(uint32_t g, uint64_t id, uint64_t gen, struct efs_pack_object *o)
{ return server_raft_host_pack_state(g, id, gen, o, NULL); }
int main(void)
{
    struct efs_reclaim_item it = {1, 7, 1};
    int bad = 0;
    peer_has_object = 1;
    if (segment_acceptable(&it) == EFS_OK) { puts("FAIL object hidden on this member: segment taken as dead"); bad = 1; }
    peer_has_object = 0;
    if (segment_acceptable(&it) != EFS_OK) { puts("FAIL object absent on every voter: segment kept"); bad = 1; }
    return bad;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', fn))
    subprocess.run(['cc', *cflags(), '-std=c99', '-D_GNU_SOURCE', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    p = subprocess.run([d + '/t'])
    print('PASS' if not p.returncode else 'FAIL', 'test_k546_segment_absent')
    raise SystemExit(p.returncode)
