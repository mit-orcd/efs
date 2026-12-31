#!/usr/bin/env python3
"""K664: a read answered while an image import was writing this member's store is replaced, and no request type is
left unclassified.

Every request type of the protocol is in one of: STAMPED (its handler case sends through stamped_send), OWN (stamped,
but with its own error field), PENDING (reads or changes the metadata store, not wired yet: the row stays open while
this is not empty) or NONE (needs no stamp, with the reason). A new type is in none of them and fails here. The real
stamped_send is compiled with a stub connection: a stable stamp sends the handler's reply, a moved one sends what
not_running_reply.h builds for that request (NOT_PRIMARY, no data), and a reply that cannot be built is not sent."""
from pathlib import Path
import re, shlex, os, subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
handler = (root / 'src/server/handler.c').read_text()
host_text = (root / 'src/server/raft_host.c').read_text()
proto = (root / 'include/efs/protocol.h').read_text()
requests = {m[0][8:] for m in re.findall(r'^\s+(EFS_MSG_[A-Z0-9_]+)\s*=\s*(\d+)', proto, re.M)
            if not m[0].endswith(('_REPLY', '_ACK'))}

STAMPED = ['XATTR', 'INODE_READLINK', 'INODE_APPEND_HOLDERS', 'INODE_LOOKUP', 'INODE_GETATTR', 'INODE_LOOKUP_PATH',
           'INODE_READDIR', 'PUBLICATION_STATUS', 'LANE_WRITER_VIEW', 'INODE_WRITER_VIEW', 'INODE_GETCHUNKS']
OWN = ['INODE_ROWS_READ', 'MEMBERSHIP_READ', 'QUERY_SNAPSHOT', 'PACK_OBJECT_READ', 'RECOVERY_SCAN']
# a mutation: a refusal is replaced when the request proposed nothing; a success only where its reply carries what was
# read from the store AND a resend of the same identity is answered from its receipt (RESENT)
RESENT = ['INODE_CREATE', 'INODE_UNLINK', 'INODE_RENAME_AT', 'INODE_SETATTR', 'INODE_LINK', 'CREATE_RETAINED',
          'LANE_BOOTSTRAP']
KEPT = ['INODE_APPEND', 'INODE_HOLD', 'INODE_FLOCK', 'RETAINED_ABANDON', 'PUBLICATION', 'PUBLICATION_RETIRE']
PENDING = {}
# REPORT: every verdict of its records is checked where it is read (host_pub_moved, below), not at the reply
INSIDE = ['REPORT_CHUNKS', 'RAFT_MKFS']
NONE = {
    **{n: 'process, connection or counter state' for n in (
        'HEARTBEAT', 'HELLO', 'CLIENT_HELLO', 'RDMA_SETUP', 'VERSION', 'GET_FEATURES', 'LIST_NODES', 'STATUS',
        'IO_STATS', 'SYNC_STATS', 'SETTINGS', 'BENCH_PUT', 'QUERY_STATS', 'GC_STATUS', 'SHRINK_QUOTA')},
    **{n: 'fragment and segment store, not the metadata store' for n in (
        'GET_CHUNK', 'PUT_CHUNK', 'REBUILD_PUT', 'PUT_ORPHAN_DELETE', 'PUT_SEGMENT', 'GET_SEGMENT', 'SEGMENT_AUDIT',
        'GC_SEGMENT_BATCH', 'GC_FRAG_BATCH', 'GC_INODE_BATCH', 'DATA_COMMIT', 'DATA_PROVE', 'PACK_COMPACT')},
    'STORAGE_SESSION_FENCE': 'session epochs only grow',
    'MODE_REFUSED': 'the refusal a metadata-only member answers a storage request with; nothing read from the store',
    **{n: 'the raft protocol and its administration' for n in (
        'RAFT', 'RAFT_STATUS', 'RAFT_RESYNC', 'RAFT_STEP_DOWN', 'KV_DIGEST')}}
listed = STAMPED + OWN + RESENT + KEPT + INSIDE + list(PENDING) + list(NONE)
assert len(listed) == len(set(listed)), 'a type is listed twice'
assert requests == set(listed), 'unclassified: %s; gone: %s' % (requests - set(listed), set(listed) - requests)


def block(name):
    """The handler's case for NAME, up to the next case at the same depth."""
    at = handler.index('case EFS_MSG_%s:' % name, handler.index('server_raft_host_request_begin();'))
    end = re.compile(r'\n        case EFS_MSG_(?!%s:)' % name).search(handler, at + 1)
    return handler[at:end.start() if end else len(handler)]


for n in STAMPED:
    if n == 'INODE_GETATTR':                            # the shared tail of the inode requests
        assert re.search(r'type == EFS_MSG_INODE_GETATTR \|\| getlk \|\|\s+import_replaces\(', handler), n
    elif n == 'PUBLICATION_STATUS':
        assert 'type == EFS_MSG_%s ? stamped_send(' % n in handler, n + ' answers without the stamp'
    else:
        assert 'stamped_send(' in block(n), n + ' answers without the stamp'
assert 'op->op == EFS_XATTR_GET || op->op == EFS_XATTR_LIST' in block('XATTR'), 'SET and REMOVE are not replaced'
tail = handler[handler.index('const int resendable ='):]
for n in ('INODE_CREATE', 'INODE_UNLINK', 'INODE_RENAME_AT', 'INODE_SETATTR', 'INODE_LINK'):
    assert 'EFS_MSG_' + n in tail[:tail.index(';')], n + ' is not answered again after a success'
for n in ('CREATE_RETAINED', 'LANE_BOOTSTRAP'):
    assert re.search(r'import_replaces\([^;]*, 1\)', block(n)) and 'stamped_send(' in block(n), n
for n in ('XATTR', 'RETAINED_ABANDON'):
    assert re.search(r'import_replaces\([^;]*, 0\)', block(n)), n + ': a refusal is not replaced'
assert re.search(r'PUBLICATION_STATUS \? stamped_send\(.*?import_replaces\([^;]*, 0\)', handler, re.S), 'PUBLICATION'
for n in OWN:
    assert 'server_raft_host_read_stable(stamp)' in block(n), n + ' answers without the stamp'
assert handler.index('uint64_t stamp = server_raft_host_read_stamp();') < handler.index(
    'server_raft_host_request_begin();'), 'the stamp is not taken before the request is served'

# REPORT judges from the store before each unit: each verdict is taken back if an import touched the store since
# before its first read, at both pack sites and once more before anything is placed
host = (root / 'src/server/raft_host.c').read_text()
report = host[host.index('static void host_report_once('):host.index('static int host_report_blocked(const')
              if 'static int host_report_blocked(const' in host else host.index('void server_raft_host_report(')]
assert report.count('host_pub_moved(seen, i, count)') == 2 and report.count('seen = server_raft_host_read_stamp();') == 1, 'pack'
assert report.index('seen = server_raft_host_read_stamp();') < report.index('efs_meta_apply_get_inode('), 'before the first row read'
assert report.index('read_stable(u->stamp)') < report.index('host_pub_place(&units, bat)'), 'before placing'

# the queries answered inside raft_host.c come through RAFT_MKFS: every EFS_MD_REQ_* is one that only reads (replaced
# whenever the stamp moved) or one that acts (replaced when it proposed nothing)
reqs = set(re.findall(r'\bEFS_MD_REQ_[A-Z0-9_]+(?=\s*=|\s+\d)', (root / 'include/efs/meta_cmd.h').read_text()))
a = host_text.index('static int md_query_reads(uint8_t cmd)\n{')
reads = set(re.findall(r'case (EFS_MD_REQ_\w+):', host_text[a:host_text.index('\n}\n', a)]))
ACTS = {'EFS_MD_REQ_' + n for n in ('SWEEP_NEXT', 'CLOSE_APPEND_NEXT', 'SESSION_APPEND_NEXT', 'EXPIRY_POLICY_SET',
        'EXPIRY_CLOCK_RESET', 'EXPIRY_DELETE', 'EXPIRY_ENABLE', 'MEMBER_ADD', 'DIR_MIGRATE', 'GIVE_BACK_APPEND')}
assert len(reqs) > 25 and not reads & ACTS and reads | ACTS == reqs, 'unclassified queries: %s' % (reqs ^ (reads | ACTS))
a = host_text.index('void server_raft_host_submit(')
assert 'cleanup(host_submit_moved)' in host_text[a:a + 500], 'every way out of submit looks'
for fn in ('void server_raft_host_inodes_reaped(', 'int server_raft_host_pack_state('):
    body = host_text[host_text.index(fn):]
    assert 'server_raft_host_read_stable(seen)' in body[:body.index('\n}\n')], fn + ' answers without the stamp'

# a group is counted only when it moved, or is odd and this request passed a read proof for it; sending a follower's
# read proof on proposes nothing
assert 'host_request_read_groups |= 1u << (s - h->g)' in host_text, 'the gate marks what may be read'
assert host_text.count('const unsigned reads = host_reads_enter();') == 2, 'submit and report start clean'
assert 'if (clen && !md_query_reads(cmd[0]))' in host_text, 'a sent read proof is not a proposal'

# the functions that read the store with no proof or wait of their own, or that write rows of both groups, mark them
for fn in ('host_sess_gate', 'host_get_dir_row', 'host_inode_row_state', 'host_pins_finish', 'host_opid_replay',
           'host_report_session_admit', 'host_stamp_lanes', 'host_unlink_txn', 'server_raft_host_link',
           'server_raft_host_hold', 'server_raft_host_setattr', 'host_utimens', 'host_append_transaction',
           'host_report_blocked', 'query_consume', 'host_victim_check', 'host_stage_hint_one'):
    found = re.search(r'^[A-Za-z_][^\n;=]*\b%s\([^;{]*\)\s*\{(.*?)^\}' % fn, host_text, re.M | re.S)
    assert found and 'host_read_mark' in found.group(1), fn

a = handler.index('static int stamped_send(')
send = handler[a:handler.index('\n}\n', a) + 3]
a = handler.index('static int import_replaces(')
send += handler[a:handler.index('\n}\n', a) + 3]
code = r'''
#include <assert.h>
#include <stdio.h>
#include "efs/common.h"
static int proposed, stable, sent; static uint8_t got_type, got[1 << 20]; static uint32_t got_len;
int server_raft_host_read_stable(uint64_t stamp){ assert(stamp == 4); return stable; }
int server_raft_host_active(void){ return 1; }
int server_raft_host_request_proposed(void){ return proposed; }
#include "not_running_reply.h"
int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *p, uint32_t len)
{ (void)c; sent++; got_type = type; got_len = len; memcpy(got, p, len); return 0; }
''' + send + r'''
int main(void){
    static uint8_t mine[64]; memset(mine, 7, sizeof(mine));
    stable = 1;
    assert(!stamped_send(0, EFS_MSG_INODE_LOOKUP, 0, 0, 4, EFS_MSG_INODE_LOOKUP_REPLY, mine, sizeof(mine)));
    assert(sent == 1 && got_len == sizeof(mine) && got[0] == 7);
    stable = 0;
    for (size_t i = 0; i < sizeof(not_running_table) / sizeof(not_running_table[0]); i++) {
        const struct not_running_entry *e = &not_running_table[i];
        if (e->request == EFS_MSG_RAFT_MKFS) continue;
        sent = 0;
        assert(!stamped_send(0, e->request, 0, 0, 4, e->reply, mine, sizeof(mine)));
        assert(sent == 1 && got_type == e->reply && got_len == e->len && got[e->status] == EFS_INODE_RPC_NOT_PRIMARY);
        for (uint32_t b = 0; b < e->len; b++)   /* no data: nothing but the status (and READDIR's format) */
            assert(!got[b] || b == e->status || e->request == EFS_MSG_INODE_READDIR);
    }
    sent = 0;                                   /* a type the table lacks keeps fail-closed: nothing is sent */
    assert(stamped_send(0, EFS_MSG_HEARTBEAT, 0, 0, 4, EFS_MSG_HEARTBEAT_ACK, mine, 1) == -1 && !sent);
    /* which answers are looked at: (success, resendable, proposed) */
    for (proposed = 0; proposed < 2; proposed++) {
        assert(import_replaces(1, 1) == 1);            /* committed, the resend finds the receipt */
        assert(import_replaces(1, 0) == 0);            /* committed, no receipt: keep the success */
        assert(import_replaces(0, 1) == !proposed && import_replaces(0, 0) == !proposed);
    }
    static struct efs_msg_inode_reply done; done.status = EFS_INODE_RPC_OK;
    sent = 0;                                          /* a replaced success says the change may have been made */
    assert(!stamped_send(0, EFS_MSG_INODE_RENAME_AT, 0, 0, 4, EFS_MSG_INODE_RENAME_AT_REPLY, &done, sizeof(done)));
    assert(got[offsetof(struct efs_msg_inode_reply, uncached)] == 1);
    done.status = EFS_INODE_RPC_NOT_FOUND;
    assert(!stamped_send(0, EFS_MSG_INODE_RENAME_AT, 0, 0, 4, EFS_MSG_INODE_RENAME_AT_REPLY, &done, sizeof(done)));
    assert(got[offsetof(struct efs_msg_inode_reply, uncached)] == 0);
    puts("PASS"); return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    Path(d, 't.c').write_text(code)
    exe = Path(d, 't')
    subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                    '-Wno-unused-function', '-Wno-unused-parameter', '-Iinclude', '-Isrc/server', '-Ideps/blake3',
                    str(Path(d, 't.c')), '-o', str(exe)], cwd=root, check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    print(r.stdout + r.stderr, end='')
    sys.exit(r.returncode)
