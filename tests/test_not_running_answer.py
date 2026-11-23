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
ha = s.index('static inline int host_accepting')
ACCEPT = s[ha:s.index('\n}\n', ha) + 3]  # the real predicate, compiled below
code = r'''
#include "efs/raft.h"
#include "efs/protocol.h"
#include <assert.h>
#include <string.h>
#include <stdint.h>
struct efs_raft_host {int running, stopping;};
''' + ACCEPT + r'''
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
    struct efs_raft_host h = {.running = 1}, stopping = {.running = 0}, stopping_run = {.running = 1, .stopping = 1};
    (void)dummy;
    entry(&stopping, payload, sizeof payload, &out);
    assert(out.rc == EFS_ERR_NOT_PRIMARY && out.leader_hint == -1);
    entry(&stopping_run, payload, sizeof payload, &out);  /* running stays set while a stop begins */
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
# N2: running stays set while a stop begins (the pump needs it), so an entry that tests running alone
# would serve a stopping member; every entry reads stopping through host_accepting.
lines = s.split('\n')
raw = [i + 1 for i, l in enumerate(lines)
       if re.search(r'h->running', l) and 'stopping: not this member' in (l + ' ' + lines[i + 1] + ' ' + lines[i + 2])]
assert not raw, ('entries that test running without stopping', raw)
assert s.count('host_accepting(h)') >= 24, s.count('host_accepting(h)')
accepting = s[s.index('static inline int host_accepting'):]
accepting = accepting[:accepting.index('}')]
assert 'h->stopping' in accepting and 'h->running' in accepting, accepting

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
    drop = ' && !__atomic_load_n(&h->stopping, __ATOMIC_ACQUIRE)'
    assert drop in ACCEPT and code.count(drop) == 1
    assert build(code.replace(drop, ''), d, 'm.c') != 0, 'mutant survived: host_accepting ignores stopping'

# 4. The READDIR entry compiled from the real source: the reply a stopping member sends passes the client's
#    validator (its format word is intact; set_inode_rc would zero it through primary_id).
r0 = s.index('void server_raft_host_readdir(')
ra = s.index('    memset(out, 0, sizeof(*out));\n    out->format = EFS_READDIR_FORMAT;', r0)
rb = s.index('    if (parent == 0) {', ra)
entry = s[ra:rb]
rd = r'''
#include "efs/protocol.h"
#include <assert.h>
#include <string.h>
#include <stdint.h>
struct efs_raft_host {int running, stopping;};
''' + ACCEPT + r'''
static void set_inode_rc(struct efs_msg_inode_reply *out,int rc,int hint){(void)rc;(void)hint;out->primary_id=0;out->status=EFS_INODE_RPC_NOT_PRIMARY;}
static void entry(struct efs_raft_host *h, struct efs_msg_inode_readdir_reply *out)
{
    int stop = 0;
''' + entry + r'''
    out->status = EFS_INODE_RPC_OK;(void)stop;
}
int main(void)
{
    struct efs_msg_inode_readdir_reply out;
    struct efs_raft_host stopping = {.running = 0}, stopping_run = {.running = 1, .stopping = 1};
    entry(&stopping, &out);
    assert(out.status == EFS_INODE_RPC_NOT_PRIMARY && out.format == EFS_READDIR_FORMAT);
    memset(&out, 0, sizeof out);
    entry(&stopping_run, &out);
    assert(out.status == EFS_INODE_RPC_NOT_PRIMARY && out.format == EFS_READDIR_FORMAT);
    assert(efs_readdir_reply_len_ok(&out, (uint32_t)offsetof(struct efs_msg_inode_readdir_reply, ents)) == EFS_OK);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-not-running-readdir-') as d:
    assert build(rd, d, 'r.c') == 0
    old = '        out->status = EFS_INODE_RPC_NOT_PRIMARY; /* stopping: not this member, no hint */'
    assert rd.count(old) == 1
    assert build(rd.replace(old, '        set_inode_rc((struct efs_msg_inode_reply *)out, EFS_ERR_NOT_PRIMARY, -1);'), d, 'rm.c') != 0, \
        'mutant survived: set_inode_rc on the readdir reply zeroes its format'
# 5. every handler that answers through a cast to the inode reply has the same status and primary_id offsets
cast = sorted(set(re.findall(r'set_inode_rc\(\(struct (\w+) \*\)out', s)))
cc = '#include "efs/protocol.h"\n#include <stddef.h>\n' + ''.join(
    '_Static_assert(offsetof(struct %s,status)==offsetof(struct efs_msg_inode_reply,status) && '
    'offsetof(struct %s,primary_id)==offsetof(struct efs_msg_inode_reply,primary_id),"%s");\n' % (t, t, t)
    for t in cast if t != 'efs_msg_inode_reply') + 'int main(void){return 0;}\n'
with tempfile.TemporaryDirectory(prefix='efs-not-running-cast-') as d:
    assert build(cc, d, 'c.c') == 0, cast
print('not-running answer: submit and %d inode-handler entries answer NOT_PRIMARY without a hint, INVAL only for bad payloads, %d mutants refused PASS' % (stopping, len(MUTANTS)))
