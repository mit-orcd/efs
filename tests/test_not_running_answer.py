#!/usr/bin/env python3
"""A member that is not running answers NOT_PRIMARY, without a hint; INVAL stays a bad payload.

A stopping peer used to answer INVAL (server_raft_host_submit, and the entry of every inode
handler). A ReadIndex that reached it ended as EFS_ERR_INVAL, which the client never retries: the
application saw EIO. The receivers mapped it back, one read at a time, and left routes open. The
source answers instead: NOT_PRIMARY, no hint (a hint would send the client straight back), and
INVAL is a malformed request only.

  1. server_raft_host_submit: not running -> NOT_PRIMARY with leader_hint -1; a missing payload ->
     INVAL at once (compiled slice of the real entry block).
  2. every inode handler in raft_host.c (source scan): a `running` test never has an INVAL body, and
     each is followed by a NOT_PRIMARY answer; none keeps a hint.
  3. the LOOKUP entry and its reads: tests/test_lookup_replacement.py. The read proof's hint:
     tests/test_follower_read_redirect.py.
Mutants: INVAL back at the entry, a hint on the answer, INVAL on a missing payload turned into a retry.
"""
from pathlib import Path
import re, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('/* A member that is not running is simply not the primary')
b = s.index('host_serving_forward = host_submit_serves_forward')
block = s[a:b]
code = r'''
#include "efs/raft.h"
#include "efs/protocol.h"
#include <assert.h>
#include <string.h>
#include <stdint.h>
struct efs_raft_host {int running;};
static int dummy;
static void entry(struct efs_raft_host *h, const uint8_t *payload, uint32_t plen, struct efs_msg_raft_mkfs_reply *out)
{
    memset(out, 0, sizeof(*out));
    out->leader_hint = -1;
''' + block + r'''
    out->rc = EFS_OK; /* past the entry check */
}
int main(void)
{
    struct efs_msg_raft_mkfs_reply out;
    uint8_t payload[4] = {0};
    struct efs_raft_host h = {.running = 1}, stopping = {.running = 0};
    (void)dummy;
    entry(&stopping, payload, sizeof payload, &out);
    assert(out.rc == EFS_ERR_NOT_PRIMARY && out.leader_hint == -1);
    entry(NULL, payload, sizeof payload, &out);
    assert(out.rc == EFS_ERR_NOT_PRIMARY && out.leader_hint == -1);
    entry(&h, NULL, 4, &out);
    assert(out.rc == EFS_ERR_INVAL);
    entry(&h, payload, 0, &out);
    assert(out.rc == EFS_ERR_INVAL);
    entry(&h, payload, 4, &out);
    assert(out.rc == EFS_OK);
    return 0;
}
'''


def build(src, d, name):
    p = Path(d) / name
    p.write_text(src)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-I' + str(root / 'include'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    return subprocess.run([str(p.with_suffix(''))]).returncode


# 2. every `running` guard of an inode handler answers NOT_PRIMARY, never INVAL
guard = re.compile(r'h->running,\s*__ATOMIC_ACQUIRE\)[^{;]*\{\s*out->[\w.]*status\s*=\s*EFS_INODE_RPC_INVAL')
bad = [m.group(0)[:100] for m in guard.finditer(s)]
assert not bad, ('a running guard still answers INVAL', bad)
stopping = s.count('/* stopping: not this member, no hint */')
assert stopping >= 24, ('stopping answers', stopping)

MUTANTS = {
    'stopping member answers INVAL': ('''        out->rc = EFS_ERR_NOT_PRIMARY;
        return;
    }
    if (!payload''', '''        out->rc = EFS_ERR_INVAL;
        return;
    }
    if (!payload'''),
    'a hint on the stopping answer': ('''        out->rc = EFS_ERR_NOT_PRIMARY;
        return;
    }
    if (!payload''', '''        out->rc = EFS_ERR_NOT_PRIMARY;out->leader_hint = 0;
        return;
    }
    if (!payload'''),
    'missing payload retried': ('''    if (!payload || plen < 1) {
        out->rc = EFS_ERR_INVAL;''', '''    if (!payload || plen < 1) {
        out->rc = EFS_ERR_NOT_PRIMARY;'''),
}
with tempfile.TemporaryDirectory(prefix='efs-not-running-') as d:
    assert build(code, d, 't.c') == 0
    for n, (old, new) in MUTANTS.items():
        assert code.count(old) == 1, ('mutant anchor missing', n)
        assert build(code.replace(old, new), d, 'm.c') != 0, ('mutant not refused', n)
print('not-running answer: submit and %d inode-handler entries answer NOT_PRIMARY without a hint, INVAL only for bad payloads, %d mutants refused PASS' % (stopping, len(MUTANTS)))
