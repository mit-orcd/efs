#!/usr/bin/env python3
"""K345: why one commit's stage takes seconds. Apply after step1_stamps.py to the same export (devel 4973fa1dd; never
commit the result). Client: every session and delegation exchange with its answer, every pause with its source line, the
owner's drain steps. Member: received, proposed, applied, replied. Meta: which rule refused with BUSY.
Usage: step2_stamps.py TREE"""
import re, sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(path, old, new, count=1):
    p = root / path
    text = p.read_text()
    assert text.count(old) == count, (path, old, text.count(old))
    p.write_text(text.replace(old, new))


def say(fmt, args):
    return 'fprintf(stderr, "k345 %s t=%%lu\\n", %s, (unsigned long)pthread_self());' % (fmt, args)


R = 'src/client/inode_rpc.c'
edit(R, 'static int rpc_writer_retry_pause(unsigned attempt);\n/* A NOT_PRIMARY',
     'static int k345_pause(unsigned attempt, int line);\n#define rpc_writer_retry_pause(a) k345_pause(a, __LINE__)\n'
     '/* A NOT_PRIMARY')
edit(R, 'static int rpc_writer_retry_pause(unsigned attempt)\n{\n',
     'static int k345_pause(unsigned attempt, int line)\n{\n    ' +
     say('pause ms=%u line=%d', 'EFS_BUSY_PACE_MS(attempt), line') + '\n')
# session admit and every other session command
edit(R, '        if (rpc_mkfs_exchange(nid,conn,body,bytes+1,&type,&payload,&len)) {\n',
     '        ' + say('sess-send cmd=%u shard=%u attempt=%u', 'command[1], shard, attempt') + '\n'
     '        int k345_lost = rpc_mkfs_exchange(nid,conn,body,bytes+1,&type,&payload,&len);\n'
     '        if (k345_lost) ' + say('sess-lost cmd=%u', 'command[1]') + '\n'
     '        if (k345_lost) {\n')
edit(R, '        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,sizeof(reply));free(payload);\n',
     '        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,sizeof(reply));free(payload);\n        ' +
     say('sess-reply cmd=%u rc=%d hint=%d', 'command[1], reply.rc, reply.leader_hint') + '\n')
# delegation commands: BEGIN, SURRENDER, CANCEL, ...
edit(R, '        uint8_t type=0;uint32_t len=0;void *reply=NULL;\n        if (efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS,payload,plen) ||\n',
     '        uint8_t type=0;uint32_t len=0;void *reply=NULL;\n'
     '        int k345 = plen == 1 + EFS_MD_DELEGATE_LEN && payload[2] == EFS_MD_SESS_DELEGATE;\n'
     '        if (k345) ' + say('deleg-send ino=%llu act=%u attempt=%u',
                                '(unsigned long long)efs_load_be64(payload+31), payload[47], attempt') + '\n'
     '        if (efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS,payload,plen) ||\n')
edit(R, '        memcpy(out,reply,sizeof(*out));free(reply);\n        if (out->rc==EFS_ERR_UNFORMED)',
     '        memcpy(out,reply,sizeof(*out));free(reply);\n        if (k345) ' +
     say('deleg-reply ino=%llu act=%u rc=%d', '(unsigned long long)efs_load_be64(payload+31), payload[47], out->rc') +
     '\n        if (out->rc==EFS_ERR_UNFORMED)')

D = 'src/client/efs_fuse/delegation.c'
INO = '(unsigned long long)'
edit(D, '    int rc = quiesce(f, w);\n    if (rc == EFS_OK) {\n',
     '    ' + say('a-begin ino=%llu phase=%d', INO + 'f->ino, v->phase') + '\n'
     '    int rc = quiesce(f, w);\n    ' + say('a-quiesced ino=%llu rc=%d', INO + 'f->ino, rc') + '\n'
     '    if (rc == EFS_OK) {\n')
edit(D, '        efs_reclaimed_report = previous;\n    }\n    efs_client_recall_progress = NULL;\n',
     '        efs_reclaimed_report = previous;\n    }\n    ' + say('a-flushed ino=%llu rc=%d', INO + 'f->ino, rc') +
     '\n    efs_client_recall_progress = NULL;\n')
edit(D, '    rc = recall_apply(f, id, action, p.revision, w);\n',
     '    rc = recall_apply(f, id, action, p.revision, w);\n    ' +
     say('a-apply ino=%llu act=%u rc=%d', INO + 'f->ino, action, rc') + '\n')
edit(D, '        rc = observe(f, &id, opening, closing, &waiting, &w, &seen, NULL);\n        transition_release(f);\n',
     '        rc = observe(f, &id, opening, closing, &waiting, &w, &seen, NULL);\n        transition_release(f);\n        ' +
     say('a-round ino=%llu rc=%d waiting=%d', INO + 'f->ino, rc, waiting') + '\n')
edit(D, '    efs_client_session_stop = efs_metadata_interrupted;\n    int rc = efs_client_session_admit(shard, id);\n',
     '    efs_client_session_stop = efs_metadata_interrupted;\n    ' + say('admit-begin shard=%u', 'shard') +
     '\n    int rc = efs_client_session_admit(shard, id);\n    ' + say('admit-end shard=%u rc=%d', 'shard, rc') + '\n')

L = 'src/client/efs_fuse/ll_run.c'
edit(L, '    t_lookup_memo_serial = lookup_memo_start();\n    t_req = req;\n    rc = efs_fuse_lookup_at(parent, name, &e);\n',
     '    t_lookup_memo_serial = lookup_memo_start();\n    t_req = req;\n    ' + say('lookup-in name=%s', 'name') +
     '\n    rc = efs_fuse_lookup_at(parent, name, &e);\n    ' + say('lookup-out name=%s rc=%d', 'name, rc') + '\n')
edit(L, '    t_req = req;\n    rc = efs_fuse_getattr_ino(ino, &st, fi);\n',
     '    t_req = req;\n    ' + say('getattr-in node=%llu', INO + 'ino') +
     '\n    rc = efs_fuse_getattr_ino(ino, &st, fi);\n    ' + say('getattr-out node=%llu rc=%d', INO + 'ino, rc') + '\n')

T = 'src/client/put_ticket_owner.c'
edit(T, 'int efs_client_put_admit(efs_ino_t ino, uint32_t ci,\n', 'static int k345_put_admit(efs_ino_t ino, uint32_t ci,\n')
p = root / T
p.write_text(p.read_text() +
             '\nint efs_client_put_admit(efs_ino_t ino, uint32_t ci, const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],\n'
             '                         const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_HASH_SIZE], uint32_t frag_len,\n'
             '                         uint32_t delta_off, uint32_t delta_len, struct efs_put_ticket *out)\n{\n    ' +
             say('ticket-begin ino=%llu', INO + 'ino') +
             '\n    int rc = k345_put_admit(ino, ci, nodes, checksums, frag_len, delta_off, delta_len, out);\n    ' +
             say('ticket-end ino=%llu rc=%d', INO + 'ino, rc') + '\n    return rc;\n}\n')

S = 'src/server/raft_host.c'
edit(S, 'static int host_propose_wait_idx_impl(struct efs_raft_host *h, uint8_t group,\n',
     '/* 1 for a session or delegation command; act and ino where it has them. */\n'
     'static int k345_key(const uint8_t *c, uint32_t n, unsigned *act, unsigned long long *ino)\n{\n'
     '    *act = 0; *ino = 0;\n    if (n < 2 || c[0] != EFS_MD_CMD_SESSION) return 0;\n'
     '    if (c[1] == EFS_MD_SESS_DELEGATE && n == EFS_MD_DELEGATE_LEN) { *act = c[46]; *ino = rd64be(c + 30); return 1; }\n'
     '    if (c[1] == EFS_MD_SESS_DELEG_MIRROR || c[1] == EFS_MD_SESS_DELEG_SYNC) { *ino = rd64be(c + 2); return 1; }\n'
     '    return !c[1] || c[1] == EFS_MD_SESS_REGISTER || c[1] == EFS_MD_SESS_ESTABLISH ||\n'
     '           c[1] == EFS_MD_SESS_REGISTER_ESTABLISH;\n}\n'
     '#define K345_SAY(stage, c, n, g, rc_) do { unsigned a_; unsigned long long i_; \\\n'
     '    if (k345_key(c, n, &a_, &i_)) fprintf(stderr, "k345 " stage " cmd=%u act=%u ino=%llu g=%u rc=%d t=%lu\\n", \\\n'
     '        (c)[1], a_, i_, (unsigned)(g), (rc_), (unsigned long)pthread_self()); } while (0)\n'
     'static int host_propose_wait_idx_impl(struct efs_raft_host *h, uint8_t group,\n')
edit(S, '    rc = host_propose_hinted(h, group, cmd, clen, &idx, &term, hint, 0);\n#if EFS_RESOLVE_DIAG\n    if(rd)rd_stamp(rd,&rd->p1,20);\n#endif\n',
     '    rc = host_propose_hinted(h, group, cmd, clen, &idx, &term, hint, 0);\n#if EFS_RESOLVE_DIAG\n    if(rd)rd_stamp(rd,&rd->p1,20);\n#endif\n'
     '    K345_SAY("proposed", cmd, clen, group, rc);\n')
edit(S, '    return host_wait_verdict(h, group, idx, term, hint);\n#endif\n}',
     '    int k345 = host_wait_verdict(h, group, idx, term, hint);\n    K345_SAY("applied", cmd, clen, group, k345);\n'
     '    return k345;\n#endif\n}')
edit(S, '            host_pins_finish(h, rd64be(cmd + 30));\n',
     '        {\n            fprintf(stderr, "k345 pins-begin ino=%llu\\n", (unsigned long long)rd64be(cmd + 30));\n'
     '            host_pins_finish(h, rd64be(cmd + 30));\n'
     '            fprintf(stderr, "k345 pins-end ino=%llu\\n", (unsigned long long)rd64be(cmd + 30));\n        }\n')
edit(S, 'void server_raft_host_submit(const uint8_t *payload, uint32_t plen,\n                             struct efs_msg_raft_mkfs_reply *out)\n{\n',
     'static void k345_submit(const uint8_t *payload, uint32_t plen,\n                        struct efs_msg_raft_mkfs_reply *out)\n{\n')
p = root / S
p.write_text(p.read_text() +
             '\nvoid server_raft_host_submit(const uint8_t *payload, uint32_t plen, struct efs_msg_raft_mkfs_reply *out)\n{\n'
             '    if (payload && plen >= 3) K345_SAY("recv", payload + 1, plen - 1, payload[0], 0);\n'
             '    k345_submit(payload, plen, out);\n'
             '    if (payload && plen >= 3) K345_SAY("reply", payload + 1, plen - 1, payload[0], out->rc);\n}\n')

M = 'src/meta/delegation.c'
p = root / M
text = p.read_text()
text, n = re.subn(r'\bEFS_ERR_BUSY\b', 'K345_BUSY', text)
assert n >= 5, n
text = text.replace('        rc = efs_meta_pub_pinned(kv, ino, gen);\n        if (rc != 0)\n            return rc;\n        if (s.phase == EFS_DELEG_PAUSED)',
                    '        rc = efs_meta_pub_pinned(kv, ino, gen);\n        if (rc != 0) {\n'
                    '            fprintf(stderr, "k345 meta-pinned ino=%llu rc=%d\\n", (unsigned long long)ino, rc);\n'
                    '            return rc;\n        }\n        if (s.phase == EFS_DELEG_PAUSED)')
assert 'k345 meta-pinned' in text
i = text.index('\n', text.rindex('#include')) + 1
p.write_text(text[:i] + '#include <stdio.h>\n#define K345_BUSY (fprintf(stderr, "k345 meta-busy line=%d\\n", __LINE__), EFS_ERR_BUSY)\n'
             + text[i:])
