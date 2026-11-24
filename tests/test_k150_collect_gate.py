#!/usr/bin/env python3
"""K150: EFS_MD_SESS_COLLECT is refused at the leader and again in the apply when it is malformed or names a
shard of another group (B1). The checker host_collect_wrong is compiled from the production source; the two
call sites are checked in the source text (leader branch before the log, dispatch before apply_session_cmd)."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('static int host_collect_wrong(')
fn = s[a:s.index('\n}\n', a) + 3]
rd = s[s.index('static uint32_t rd32be('):s.index('\n}\n', s.index('static uint32_t rd32be(')) + 3]
rd += s[s.index('static uint64_t rd64be('):s.index('\n}\n', s.index('static uint64_t rd64be(')) + 3]

# Leader branch: the check sits in the RPC entry, before the first host_hosts() decision of the session
# commands, and answers INVAL without logging.
lead = s.index('cmd[1] == EFS_MD_SESS_COLLECT &&\n        host_collect_wrong(cmd, clen, group)) {\n        out->rc = EFS_ERR_INVAL;')
assert s.index('cmd[1] == EFS_MD_SESS_FENCE_LOC) {\n        /* Every shard of the mask') < lead
assert 'return;' in s[lead:lead + 200]
# Apply dispatch: the same check right before apply_session_cmd, returning INVAL (the entry is audible).
d = s.index('cmd[1] == EFS_MD_SESS_COLLECT &&\n        host_collect_wrong(cmd, clen, group))\n        return EFS_ERR_INVAL;')
assert s.index('return apply_session_cmd(h, cmd, clen, index);', d) - d < 200

# The skipped-shard mask reaches the wire: after the proposal the reply salt is the extra of this replica's
# ring slot for the command's own index, and an overwritten slot answers BUSY, never a zero mask.
m = s.index('cmd[1]==EFS_MD_SESS_COLLECT) {\n            struct efs_arc_view av;')
assert 'salt=av.extra;' in s[m:m + 300] and 'else rc=EFS_ERR_BUSY;' in s[m:m + 300] and 'av.idx==idx' in s[m:m + 300]

code = r'''
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include "efs/raft.h"
#include "efs/session.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
''' + rd + fn + r'''
static void put32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (24 - 8 * i)); }
static void put64(uint8_t *p, uint64_t v) { for (int i = 0; i < 8; i++) p[i] = (uint8_t)(v >> (56 - 8 * i)); }
static int wrong(uint32_t epoch, uint32_t word, uint64_t mask, uint8_t group, uint32_t len) {
    uint8_t cmd[128] = {0};
    cmd[0] = EFS_MD_CMD_SESSION; cmd[1] = EFS_MD_SESS_COLLECT;
    put32(cmd + 18, epoch); put32(cmd + 22, word); put64(cmd + 26, mask);
    return host_collect_wrong(cmd, len, group);
}
int main(void) {
    uint32_t len = EFS_MD_SESS_COLLECT_LEN;
    uint32_t sh = 5 * 64u + 3; /* a shard of word 5 */
    uint8_t g = efs_raft_shard_group(sh), other = (uint8_t)(g ? 0 : 1);
    uint64_t ones = 1ull << 3, mixed = (1ull << 3) | (1ull << 4);
    assert(efs_raft_shard_group(5 * 64u + 4) != g);
    assert(!wrong(7, 5, ones, g, len));
    assert(wrong(7, 5, ones, other, len));          /* a shard of the other group */
    assert(wrong(7, 5, mixed, g, len));             /* one shard of the mask in the other group */
    assert(wrong(7, 5, mixed, other, len));
    assert(wrong(7, 5, ones, g, len - 1));          /* wrong length */
    assert(wrong(7, 5, ones, g, len + 1));
    assert(wrong(0, 5, ones, g, len));              /* epoch 0 */
    assert(wrong(7, 5, 0, g, len));                 /* empty mask */
    assert(wrong(7, EFS_SESSION_BITS / 64u, ones, g, len)); /* word out of range */
    assert(!wrong(7, EFS_SESSION_BITS / 64u - 1, 1ull << 1, efs_raft_shard_group(EFS_SESSION_BITS - 64u + 1), len));
    puts("k150 collect gate: length, epoch, mask, word and group refused PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k150-gate-') as td:
    path = Path(td)/'t.c'; path.write_text(code)
    binary = path.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                   ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root/'include'),
                    str(path), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=10)
