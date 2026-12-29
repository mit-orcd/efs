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
requests = sorted(n for n in enum if not n.endswith('_REPLY') and not n.endswith('_ACK') and n != 'EFS_MSG_MODE_REFUSED')  # a reply
R, I = 'struct efs_msg_inode_reply', 'struct efs_msg_inode_reply'
HOSTED = {  # request: (reply struct, status field)
    'XATTR': ('struct efs_msg_xattr_reply', 'status'),
    'INODE_READLINK': ('struct efs_msg_inode_readlink_reply', 'rpc.status'),
    'INODE_APPEND_HOLDERS': ('struct efs_msg_append_holders_reply', 'rpc.status'),
    'CREATE_RETAINED': ('struct efs_msg_create_retained_reply', 'rpc.status'),
    'RETAINED_ABANDON': ('struct efs_msg_retained_abandon_reply', 'rpc.status'),  # K372 (b): the owner seals or answers NOT_PRIMARY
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
        'DATA_COMMIT', 'SHRINK_QUOTA')},
    # Server to server: the handler calls a server_raft_host_* entry that answers for itself, so the
    # dispatcher step does not (and must not) pre-empt it. What the calling member does is stated here.
    'INODE_ROWS_READ': 'server to server: the entry answers rc NOT_PRIMARY, which the asking member counts as no answer',
    'PACK_OBJECT_READ': 'server to server: the entry answers rc NOT_PRIMARY; the reading member goes on to the next hosting peer',
    'RECOVERY_SCAN': 'server to server: the entry answers rc NOT_PRIMARY; recovery.c treats it as transient and retries the page after RV_RETRY_MS',
    'STORAGE_SESSION_FENCE': 'server to server: a host not running answers BUSY (K109: not sealed is not a refusal); the fencing caller sees a failed attempt and retries',
    **{n: 'management or status, answers its own state (non-blocking, see the page)' for n in (
        'STATUS', 'QUERY_STATS', 'QUERY_SNAPSHOT', 'GC_STATUS', 'RAFT_STATUS', 'KV_DIGEST',
        'RAFT_RESYNC', 'RAFT_STEP_DOWN')},
    'DATA_PROVE': 'store verification: the ticket authority query of a host not running fails, and the entry answers that fragment ERROR (not proven); the client keeps it pending',
    'RAFT': 'consensus frames: intake refuses while not running, the reply is transport only',
}
names = {n[len('EFS_MSG_'):] for n in requests}
unclassified = names - set(HOSTED) - set(EXEMPT)
assert not unclassified, ('message types with no not-running answer and no exemption', sorted(unclassified))
assert not (set(HOSTED) | set(EXEMPT)) - names, 'table names a message type that does not exist'

def program():
    lines = ['#include <stdio.h>', '#include "efs/network.h"', 'static int active, sent, sent_type=-1; static uint32_t sent_len;',
             'int server_raft_host_active(void){return active;}',
             'int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)c;(void)b;sent++;sent_type=t;sent_len=l;return 0;}',
             '#include "not_running_reply.h"', 'int main(void){uint8_t rt;uint32_t len;uint8_t *r;int nr;']
    for n, (st, field) in HOSTED.items():
        want_len = ("offsetof(struct efs_msg_xattr_reply,data)" if n == "XATTR"
                    else "offsetof(struct efs_msg_inode_readdir_reply,ents)" if n == "INODE_READDIR"
                    else "EFS_GETCHUNKS_REPLY_HDR_LEN" if n == "INODE_GETCHUNKS" else "sizeof(" + st + ")")
        status_at = "7" if n == "RAFT_MKFS" else "r[offsetof(" + st + "," + field + ")]"
        lines.append(f'r=server_not_running_reply(EFS_MSG_{n},NULL,0,&rt,&len);if(!r){{printf("{n} NONE %u\\n",len);}}else{{'
                     f'int bad=0;for(uint32_t i=0;i<len;i++)if(r[i]&&i!=offsetof({st},{field})&&!({int(n=="RAFT_MKFS")}&&(i<8))&&!({int(n=="INODE_READDIR")}&&i>=offsetof(struct efs_msg_inode_readdir_reply,format)&&i<offsetof(struct efs_msg_inode_readdir_reply,format)+4))bad++;'
                     f'printf("{n} rt=%u len=%u want_rt=%u want_len=%u status=%u bad=%d\\n",rt,len,EFS_MSG_{n}_REPLY,(unsigned)'
                     f'{want_len},{status_at},bad);'
                     + ('{struct efs_msg_inode_readdir q;memset(&q,0,sizeof(q));q.format=EFS_READDIR_FORMAT;q.max_ents=64;'
                       'printf("readdir validators len_ok=%d for_req_ok=%d\\n",efs_readdir_reply_len_ok(r,len),efs_readdir_reply_for_req_ok(&q,r,len));}' if n == 'INODE_READDIR' else '')
                     + ('printf("getchunks validator len_ok=%d\\n",efs_getchunks_reply_len_ok(r,len));' if n == 'INODE_GETCHUNKS' else '')
                     + ('{struct efs_msg_raft_mkfs_reply m;memcpy(&m,r,sizeof(m));printf("mkfs rc=%d hint=%d\\n",m.rc,m.leader_hint);}' if n == 'RAFT_MKFS' else '')
                     + 'free(r);}')
    for n in EXEMPT:
        if f'EFS_MSG_{n}' in enum:
            lines.append(f'r=server_not_running_reply(EFS_MSG_{n},NULL,0,&rt,&len);printf("{n} exempt len=%u r=%d\\n",len,r!=NULL);free(r);')
    # The dispatcher's step: a not-running host gets the answer sent on the connection, a running host gets nothing sent.
    for n in HOSTED:
        lines.append(f'active=0;sent=0;r=server_not_running_reply(EFS_MSG_{n},NULL,0,&rt,&len);'
                     f'nr=server_answer_not_running((struct efs_conn*)0,EFS_MSG_{n},NULL,0);'
                     f'printf("step {n} not_running=%d sent=%d type=%d len=%u want_type=%d want_len=%u ",'
                     f'nr,sent,sent_type,sent_len,rt,len);'
                     f'active=1;sent=0;nr=server_answer_not_running((struct efs_conn*)0,EFS_MSG_{n},NULL,0);printf("running=%d rsent=%d\\n",nr,sent);free(r);')
    for n in EXEMPT:
        if f'EFS_MSG_{n}' in enum:
            lines.append(f'active=0;sent=0;nr=server_answer_not_running((struct efs_conn*)0,EFS_MSG_{n},NULL,0);printf("step {n} exempt not_running=%d sent=%d\\n",nr,sent);')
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
        elif l.startswith('step'):
            if ' exempt ' in l:
                if not l.endswith('not_running=0 sent=0'): return l
            else:
                d = dict(x.split('=') for x in f[2:])
                if not (d['not_running'] == '1' and d['sent'] == '1' and d['type'] == d['want_type'] and
                        d['len'] == d['want_len'] and d['running'] == '0' and d['rsent'] == '0'): return l
        elif l.startswith('readdir validators'):
            if l != 'readdir validators len_ok=0 for_req_ok=0': return l
        elif l.startswith('getchunks validator'):
            if l != 'getchunks validator len_ok=0': return l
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
    'READDIR sends the full struct': header.replace('(uint32_t)offsetof(struct efs_msg_inode_readdir_reply, ents),', '(uint32_t)sizeof(struct efs_msg_inode_readdir_reply),'),
    'READDIR without the format': header.replace('->format = EFS_READDIR_FORMAT;', '->format = 0;'),
    'GETCHUNKS sends the full struct': header.replace('EFS_MSG_INODE_GETCHUNKS_REPLY, EFS_GETCHUNKS_REPLY_HDR_LEN,', 'EFS_MSG_INODE_GETCHUNKS_REPLY, (uint32_t)sizeof(struct efs_msg_inode_getchunks_reply),'),
    'the step answers while the host runs': header.replace('    if (server_raft_host_active())\n        return 0;\n    uint8_t rtype', '    uint8_t rtype'),
    'the step never sends': header.replace('    efs_conn_send_msg(conn, rtype, r, len);\n', '    (void)conn;\n'),
    'MKFS answers INVAL': header.replace('m.rc = EFS_ERR_NOT_PRIMARY;', 'm.rc = EFS_ERR_INVAL;'),
    'MKFS names a hint': header.replace('m.leader_hint = -1;', 'm.leader_hint = 1;'),
    'receipt query gets the short reply': header.replace('n = (uint32_t)sizeof(struct efs_msg_report_receipt_reply);', '(void)n;'),
}
for name, text in MUTANTS.items():
    assert text != header, name
    assert verdict(run(text)) is not None, ('mutant survived', name)
# server_handle_conn needs a live connection and the whole server, so it is not linked here; its step above is
# what runs. The call site is the only text checked: one call, before the type switch, its result gating the switch.
handler = (root / 'src/server/handler.c').read_text()
call = 'server_answer_not_running(conn, type, payload, payload_len)'
assert handler.count(call) == 1 and '#include "not_running_reply.h"' in handler
i, sw = handler.index(call), handler.index('switch (type) {\n        case EFS_MSG_HEARTBEAT')
assert 0 < i < sw and 'if (!not_running)' in handler[i:sw] and 'close_conn = 1;' in handler[i:sw]
# N1: a stop that has begun refuses new requests at once, while `running` stays set for the joins that need the pump.
import os
import csrc
host = csrc.module('raft_host')
fn = host[host.index('int server_raft_host_active(void)'):]
fn = fn[:fn.index('\n}') + 2]
act = ('#include <assert.h>\n#include <stdint.h>\nstruct efs_raft_host { int running, stopping; };\n'
       'static struct efs_raft_host host, *g_host = &host;\n' + fn +
       'int main(void){host.running=1;assert(server_raft_host_active());host.stopping=1;assert(!server_raft_host_active());'
       'host.stopping=0;host.running=0;assert(!server_raft_host_active());g_host=0;assert(!server_raft_host_active());return 0;}\n')
def run_act(text):
    with tempfile.TemporaryDirectory(prefix='efs-active-') as d:
        c = Path(d) / 't.c'; c.write_text(text)
        b = subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', str(c), '-o', str(c.with_suffix(''))], capture_output=True, text=True)
        assert b.returncode == 0, b.stderr
        return subprocess.run([str(c.with_suffix(''))], capture_output=True).returncode
assert run_act(act) == 0
assert run_act(act.replace('&&\n           !__atomic_load_n(&h->stopping, __ATOMIC_ACQUIRE)', '')) != 0, 'mutant survived: stopping ignored'
# K156 live evidence: under EFS_FAULTS only, a file named by EFS_FAULT_HOST_NOT_RUNNING_FILE makes the dispatcher's
# test report the member as not running (the answer a real stop never reaches: handlers drain first). Without
# EFS_FAULTS the hook is not compiled; it reads the file per call and keeps no pointer.
hook = act.replace('#include <stdint.h>', '#include <stdint.h>\n#include <stdlib.h>\n#include <unistd.h>\n#include <stdio.h>', 1)
assert 'EFS_FAULT_HOST_NOT_RUNNING_FILE' in hook
hook = hook.replace('int main(void){host.running=1;', 'int main(void){const char *g=getenv("EFS_FAULT_HOST_NOT_RUNNING_FILE");FILE *f;host.running=1;'
                    'assert(g);assert(server_raft_host_active());f=fopen(g,"w");assert(f);fclose(f);ASSERT_HELD;unlink(g);assert(server_raft_host_active());', 1)
def run_hook(text, faults, held):
    with tempfile.TemporaryDirectory(prefix='efs-nrhook-') as d:
        c = Path(d) / 't.c'
        c.write_text(text.replace('ASSERT_HELD', 'assert(!server_raft_host_active())' if held else 'assert(server_raft_host_active())'))
        b = subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror'] + (['-DEFS_FAULTS=1'] if faults else []) +
                           [str(c), '-o', str(c.with_suffix(''))], capture_output=True, text=True)
        assert b.returncode == 0, b.stderr
        env = dict(os.environ, EFS_FAULT_HOST_NOT_RUNNING_FILE=str(Path(d) / 'gate'))
        return subprocess.run([str(c.with_suffix(''))], capture_output=True, env=env).returncode
assert run_hook(hook, True, True) == 0, 'hook: file present must make the member not running'
assert run_hook(hook, False, False) == 0, 'hook must have no effect without EFS_FAULTS'
assert run_hook(hook.replace('        return 0;\n#endif', '        (void)0;\n#endif'), True, True) != 0, 'mutant survived: hook ignored'
stop = host[host.index('int server_raft_host_stop_checked(void)'):]
assert stop.index('->stopping, 1,') < stop.index('host_fence_drain();') < stop.index('h->running, 0'), 'stopping must be set first'
print(f'not-running reply: {len(HOSTED)} host-backed types answered NOT_PRIMARY without a hint in the expected reply type and size, '
      f'{len(EXEMPT)} exempt, every enum type classified; {len(MUTANTS)} mutants refused PASS')
