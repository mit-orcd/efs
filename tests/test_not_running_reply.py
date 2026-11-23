#!/usr/bin/env python3
"""A member whose Raft host is not running answers every host-backed request with
NOT_PRIMARY and no hint, in the reply type and size the running path sends
(src/server/not_running_reply.h, called once before the dispatcher's switch).
Runs the real builder for every message type in the enum: a type that is neither
answered nor listed as exempt (with its reason) fails, so a new message cannot slip
by. Mutants: a silent drop, INVAL instead of NOT_PRIMARY, a hint, a short reply."""
import re, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
proto = (root / 'include/efs/protocol.h').read_text()
enum = {m[0]: int(m[1]) for m in re.findall(r'^\s+(EFS_MSG_[A-Z0-9_]+)\s*=\s*(\d+)', proto, re.M)}
requests = sorted(n for n in enum if not n.endswith('_REPLY') and not n.endswith('_ACK'))
R, I = 'struct efs_msg_inode_reply', 'struct efs_msg_inode_reply'
HOSTED = {  # request: (reply struct, status field)
    'XATTR': ('struct efs_msg_xattr_reply', 'status'),
    'INODE_READLINK': ('struct efs_msg_inode_readlink_reply', 'rpc.status'),
    'INODE_APPEND_HOLDERS': ('struct efs_msg_append_holders_reply', 'rpc.status'),
    'CREATE_RETAINED': ('struct efs_msg_create_retained_reply', 'rpc.status'),
    'INODE_LOOKUP': ('struct efs_msg_inode_lookup_reply', 'rpc.status'),
    **{n: (I, 'status') for n in ('INODE_CREATE', 'INODE_GETATTR', 'INODE_UNLINK', 'INODE_RENAME_AT',
                                   'INODE_SETATTR', 'INODE_APPEND', 'INODE_LINK', 'INODE_HOLD',
                                   'INODE_FLOCK', 'REPORT_CHUNKS')},
    'INODE_LOOKUP_PATH': ('struct efs_msg_inode_lookup_path_reply', 'status'),
    'INODE_READDIR': ('struct efs_msg_inode_readdir_reply', 'status'),
    'PUBLICATION': ('struct efs_msg_publication_reply', 'rpc.status'),
    'PUBLICATION_STATUS': ('struct efs_msg_publication_reply', 'rpc.status'),
    'PUBLICATION_RETIRE': ('struct efs_msg_publication_reply', 'rpc.status'),
    'LANE_BOOTSTRAP': ('struct efs_msg_lane_writer_view_reply', 'view.status'),
    'LANE_WRITER_VIEW': ('struct efs_msg_lane_writer_view_reply', 'view.status'),
    'INODE_WRITER_VIEW': ('struct efs_msg_inode_writer_view_reply', 'status'),
    'INODE_GETCHUNKS': ('struct efs_msg_inode_getchunks_reply', 'status'),
    'RAFT_MKFS': ('struct efs_msg_raft_mkfs_reply', 'rc'),
}
EXEMPT = {  # not host-backed here: served from the store, the process or the connection
    **{n: 'process or connection state, no host' for n in (
        'HEARTBEAT', 'HELLO', 'CLIENT_HELLO', 'RDMA_SETUP', 'VERSION', 'GET_FEATURES', 'LIST_NODES',
        'MEMBERSHIP_READ', 'IO_STATS', 'SYNC_STATS', 'SETTINGS', 'BENCH_PUT')},
    **{n: 'chunk and segment store, no host' for n in (
        'GET_CHUNK', 'PUT_CHUNK', 'REBUILD_PUT', 'PUT_ORPHAN_DELETE', 'PUT_SEGMENT', 'GET_SEGMENT',
        'SEGMENT_AUDIT', 'GC_INODE_BATCH', 'GC_SEGMENT_BATCH', 'GC_FRAG_BATCH', 'PACK_COMPACT',
        'PACK_OBJECT_READ', 'RECOVERY_SCAN', 'DATA_COMMIT', 'STORAGE_SESSION_FENCE', 'SHRINK_QUOTA')},
    **{n: 'management or status, answers its own state (non-blocking, see the page)' for n in (
        'STATUS', 'QUERY_STATS', 'QUERY_SNAPSHOT', 'GC_STATUS', 'RAFT_STATUS', 'KV_DIGEST',
        'RAFT_RESYNC', 'RAFT_STEP_DOWN')},
    'RAFT': 'consensus frames: intake refuses while not running, the reply is transport only',
}
names = {n[len('EFS_MSG_'):] for n in requests}
unclassified = names - set(HOSTED) - set(EXEMPT)
assert not unclassified, ('message types with no not-running answer and no exemption', sorted(unclassified))
assert not (set(HOSTED) | set(EXEMPT)) - names, 'table names a message type that does not exist'

def program():
    lines = ['#include <stdio.h>', '#include "not_running_reply.h"', 'int main(void){uint8_t rt;uint32_t len;uint8_t *r;']
    for n, (st, field) in HOSTED.items():
        lines.append(f'r=server_not_running_reply(EFS_MSG_{n},NULL,0,&rt,&len);if(!r){{printf("{n} NONE %u\\n",len);}}else{{'
                     f'int bad=0;for(uint32_t i=0;i<len;i++)if(r[i]&&i!=offsetof({st},{field})&&!({int(n=="RAFT_MKFS")}&&(i<8)))bad++;'
                     f'printf("{n} rt=%u len=%u want_rt=%u want_len=%u status=%u bad=%d\\n",rt,len,EFS_MSG_{n}_REPLY,(unsigned)'
                     f'{"offsetof(struct efs_msg_xattr_reply,data)" if n=="XATTR" else "sizeof("+st+")"},{'7' if n=='RAFT_MKFS' else 'r[offsetof('+st+','+field+')]'},bad);'
                     + ('{struct efs_msg_raft_mkfs_reply m;memcpy(&m,r,sizeof(m));printf("mkfs rc=%d hint=%d\\n",m.rc,m.leader_hint);}' if n == 'RAFT_MKFS' else '')
                     + 'free(r);}')
    for n in EXEMPT:
        if f'EFS_MSG_{n}' in enum:
            lines.append(f'r=server_not_running_reply(EFS_MSG_{n},NULL,0,&rt,&len);printf("{n} exempt len=%u r=%d\\n",len,r!=NULL);free(r);')
    lines.append('{struct efs_msg_report_chunks q;memset(&q,0,sizeof(q));q.sync=EFS_REPORT_F_RECEIPT;'
                 'r=server_not_running_reply(EFS_MSG_REPORT_CHUNKS,&q,sizeof(q),&rt,&len);printf("receipt len=%u want=%u status=%u\\n",len,'
                 '(unsigned)sizeof(struct efs_msg_report_receipt_reply),r?r[0]:255);free(r);}return 0;}')
    return '\n'.join(lines)

def run(header_text):
    with tempfile.TemporaryDirectory(prefix='efs-notrunning-') as d:
        d = Path(d)
        (d / 'not_running_reply.h').write_text(header_text)
        (d / 't.c').write_text(program())
        r = subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                            '-I' + str(d), str(d / 't.c'), '-o', str(d / 't')], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return subprocess.run([str(d / 't')], capture_output=True, text=True).stdout.splitlines()

def verdict(out):
    """Return the first problem found in the builder's answers, or None."""
    for l in out:
        f = l.split()
        if l.startswith('mkfs'):
            if l != 'mkfs rc=-15 hint=-1': return l
        elif l.startswith('receipt'):
            if f[1] != 'len=' + f[2].split('=')[1] or f[3] != 'status=7': return l
        elif 'NONE' in l: return 'silent drop: ' + l
        elif 'exempt' in l:
            if l.split()[2:] != ['len=0', 'r=0']: return l
        else:
            d = dict(x.split('=') for x in f[1:])
            if d['rt'] != d['want_rt'] or d['len'] != d['want_len'] or d['status'] != '7' or d['bad'] != '0': return l
    return None

header = (root / 'src/server/not_running_reply.h').read_text()
assert verdict(run(header)) is None, verdict(run(header))
MUTANTS = {
    'silent drop of LOOKUP': header.replace('    NR_INODE(EFS_MSG_INODE_LOOKUP, EFS_MSG_INODE_LOOKUP_REPLY, struct efs_msg_inode_lookup_reply, rpc.status),\n', ''),
    'INVAL instead of NOT_PRIMARY': header.replace('r[e->status] = EFS_INODE_RPC_NOT_PRIMARY;', 'r[e->status] = EFS_INODE_RPC_INVAL;'),
    'a hint on the answer': header.replace('r[e->status] = EFS_INODE_RPC_NOT_PRIMARY;', 'r[e->status] = EFS_INODE_RPC_NOT_PRIMARY; r[e->status + 1] = 2;'),
    'short reply': header.replace('uint32_t n = e->len;', 'uint32_t n = e->len > 8 ? e->len - 1 : e->len;'),
    'MKFS answers INVAL': header.replace('m.rc = EFS_ERR_NOT_PRIMARY;', 'm.rc = EFS_ERR_INVAL;'),
    'MKFS names a hint': header.replace('m.leader_hint = -1;', 'm.leader_hint = 1;'),
    'receipt query gets the short reply': header.replace('n = (uint32_t)sizeof(struct efs_msg_report_receipt_reply);', '(void)n;'),
}
for name, text in MUTANTS.items():
    assert text != header, name
    assert verdict(run(text)) is not None, ('mutant survived', name)
# The dispatcher (server_handle_conn needs a live connection and the whole server, so it is not
# linked here) must call the builder before its type switch and send what it returns.
handler = (root / 'src/server/handler.c').read_text()
call = 'server_not_running_reply(type, payload, payload_len, &nrtype, &nrlen)'
assert handler.count(call) == 1 and '#include "not_running_reply.h"' in handler
i, sw = handler.index(call), handler.index('switch (type) {\n        case EFS_MSG_HEARTBEAT')
assert 0 < i < sw and 'if (!not_running)' in handler[i:sw] and 'efs_conn_send_msg(conn, nrtype, nr, nrlen)' in handler[i:sw]
assert handler.index('server_raft_host_active()') < i, 'the builder runs only when the host is not active'
print(f'not-running reply: {len(HOSTED)} host-backed types answered NOT_PRIMARY without a hint in the expected reply type and size, '
      f'{len(EXEMPT)} exempt, every enum type classified; {len(MUTANTS)} mutants refused PASS')
