#!/usr/bin/env python3
"""python3 mutants.py <tree>

K205: every branch condition of the forward cut and of the pick order, broken one at a time in a copy of <tree>, must fail the unit test
named for it (and the same for the K204 shrink that finishes a publication). The tree needs `make libefs.a` first only if a test does. Linux or any host where those tests pass
unmodified (that is checked first). Output: one line per mutant, `killed`, `SURVIVED` or `NOCOMPILE` (which proves nothing); exit 1 unless every mutant is
killed and every mutation text is found exactly once.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

GV, RH, PP = 'src/server/group_view.c', 'src/server/raft_host.c', 'src/server/peer_pool.c'
CL = 'src/server/cluster.c'
HD = 'src/server/handler.c'
BATCH = 'python3 tests/test_txn_batch_apply.py'
SESS, LOCK = 'src/meta/session.c', 'src/meta/lock.c'
VIEW = ('{cc} -std=gnu11 -O1 -Wall -Wextra -Wno-unused-function -Wno-deprecated-declarations -pthread -Iinclude '
        '-Isrc/server tests/test_group_view.c src/server/group_view.c -o gv.bin && ./gv.bin test_leader_wait')
HOST = 'python3 tests/test_host_read_deadline.py'
POOL = 'python3 tests/test_peer_pool_deadline.py'
PICK = 'python3 tests/test_query_target_route.py'
BEAT = 'python3 tests/test_heartbeat_shutdown.py'
HOLD = 'python3 tests/test_u4_hold_receipt.py'
FLOCK = 'python3 tests/test_u4_flock_receipt.py'
# K204 (a shrink finishes a decided publication); the last two need <tree> built (libefs.a).
REUSE = 'python3 tests/test_truncate_read_reuse.py'
SWEEP = 'python3 tests/test_txn_decision_sweep.py'
PUB = ('{cc} -std=gnu11 -O1 -D_GNU_SOURCE -Iinclude -Isrc/common -pthread tests/test_pub_stage.c '
       'src/meta/meta_apply/pub_stage.c libefs.a -lm -ldl -o ps.bin && ./ps.bin')
PS = 'src/meta/meta_apply/pub_stage.c'
M = [
    (GV, 'an election is not a move', 'return leader >= 0 && leader != w->target', 'return leader != w->target', VIEW),
    (GV, 'the target leading is not a move', 'leader >= 0 && leader != w->target &&', 'leader >= 0 &&', VIEW),
    (GV, 'newer term, not equal', 'term > w->base_term', 'term >= w->base_term', VIEW),
    (GV, 'first known leader moves', ' || w->base_leader < 0)', ')', VIEW),
    (GV, 'arm refuses after a move', 'v.has && leader_moved(w, v.leader, v.term) ? HOST_CUT_LEADER : 0;', '0;', VIEW),
    (GV, 'arm links the wait', 'w->gv->leader_waits = w;\n', '\n', VIEW),
    (GV, 'disarm unlinks', '*at = w->next;\n', '\n', VIEW),
    (GV, 'only this group', 'w->group == group && !w->cut', '!w->cut', VIEW),
    (GV, 'the socket is shut', '(void)shutdown(w->fd, SHUT_RDWR);', ';', VIEW),
    (GV, 'a leader change publishes a cut', 'V_LOAD(g->v_leader) != leader || ', '', VIEW),
    (GV, 'a term change publishes a cut', ' || V_LOAD(g->v_term) != term;', ';', VIEW),
    (RH, 'only RESOLVE and DROP batches besides PREPARE', 'return clen > 1 && (cmd[1] == EFS_MD_CMD_RESOLVE || cmd[1] == EFS_MD_CMD_DROP);', 'return 1;', HOST),
    # which PREPAREs are sent again
    (RH, 'a plain PREPARE can qualify', 'if (cmd[0] == EFS_MD_CMD_PREPARE)\n        return host_prepare_resendable(cmd, clen);\n', '', BATCH),
    (RH, 'only a publication by that rule', 'if (cmd[1] == EFS_TXN_PUBLISH)', 'if (1)', BATCH),
    (RH, 'a publication of an image only', 'return row == EFS_KV_KIND_CHUNK || row == EFS_KV_KIND_INODE;', 'return 1;', BATCH),
    (RH, 'the inode pin is one', 'return row == EFS_KV_KIND_CHUNK || row == EFS_KV_KIND_INODE;', 'return row == EFS_KV_KIND_CHUNK;', BATCH),
    (RH, 'only the request guard', 'return row == EFS_KV_KIND_TRUNC_REQ;', 'return 1;', BATCH),
    (RH, 'only an exact value besides', 'if (cmd[1] != EFS_TXN_EXCL_VALUE || row', 'if (row', BATCH),
    (RH, 'only a lane row', '|| row != EFS_KV_KIND_LANE || n < 9)', '|| n < 9)', BATCH),
    (RH, 'absent: only a DEL', 'return v[0] == EFS_TXN_DEL && !vn && n == 9;', 'return !vn && n == 9;', BATCH),
    (RH, 'absent: no value', 'return v[0] == EFS_TXN_DEL && !vn && n == 9;', 'return v[0] == EFS_TXN_DEL && n == 9;', BATCH),
    (RH, 'absent: the whole frame', 'return v[0] == EFS_TXN_DEL && !vn && n == 9;', 'return v[0] == EFS_TXN_DEL && !vn;', BATCH),
    (RH, 'identity: only a PUT', 'return v[0] == EFS_TXN_PUT && en == vn', 'return en == vn', BATCH),
    (RH, 'identity: equal lengths', '&& en == vn && en <= EFS_TXN_VALUE_MAX', '&& en <= EFS_TXN_VALUE_MAX', BATCH),
    (RH, 'identity: a possible length', '&& en <= EFS_TXN_VALUE_MAX && n == 9', '&& n == 9', BATCH),
    (RH, 'identity: the whole frame', '&& n == 9 + 2 * en &&', '&&', BATCH),
    (RH, 'identity: equal bytes', '!memcmp(v + 9, v + 9 + en, en);', '1;', BATCH),
    (RH, 'a participant', 'cmd[0] != EFS_MD_CMD_PREPARE || !cmd[18] || cmd[18] > EFS_TXN_MAX_PART)', 'cmd[0] != EFS_MD_CMD_PREPARE || cmd[18] > EFS_TXN_MAX_PART)', BATCH),
    (RH, 'no more than the most participants', 'cmd[0] != EFS_MD_CMD_PREPARE || !cmd[18] || cmd[18] > EFS_TXN_MAX_PART)', 'cmd[0] != EFS_MD_CMD_PREPARE || !cmd[18])', BATCH),
    (RH, 'a key that names its row', 'if (klen < 3 || klen > EFS_KV_KEY_MAX || clen - off < klen)', 'if (klen > EFS_KV_KEY_MAX || clen - off < klen)', BATCH),
    (RH, 'a key no longer than a key', 'if (klen < 3 || klen > EFS_KV_KEY_MAX || clen - off < klen)', 'if (klen < 3 || clen - off < klen)', BATCH),
    (RH, 'the key is all there', 'if (klen < 3 || klen > EFS_KV_KEY_MAX || clen - off < klen)', 'if (klen < 3 || klen > EFS_KV_KEY_MAX)', BATCH),
    (RH, 'every member qualifies', 'if (len > clen - at || !host_prepare_resendable(cmd + at, len))', 'if (len > clen - at)', BATCH),
    (RH, 'a batch of two or more', 'return n >= 2 && at == clen;', 'return at == clen;', BATCH),
    (RH, 'nothing after the members', 'return n >= 2 && at == clen;', 'return n >= 2;', BATCH),
    (RH, "a batch's first member", 'cmd += 6; /* tag', 'cmd += 4; /* tag', BATCH),
    (RH, 'a txid is all there', 'return clen >= 18 && cmd[0] == EFS_MD_CMD_PREPARE', 'return cmd[0] == EFS_MD_CMD_PREPARE', BATCH),
    # a forwarded PREPARE whose sender closed
    (HD, 'a closed sender is refused', 'if (tx && efs_conn_peer_closed(conn)) {', 'if (0) {', BATCH),
    (HD, 'a waiting sender is served', 'if (tx && efs_conn_peer_closed(conn)) {', 'if (tx) {', BATCH),
    (HD, 'only a PREPARE is refused', 'if (tx && efs_conn_peer_closed(conn)) {', 'if (efs_conn_peer_closed(conn)) {', BATCH),
    (HD, 'a refused copy is not dispatched', 'close_conn = 1;\n                break;\n            }\n            if (payload_len >= 1)', 'close_conn = 1;\n            }\n            if (payload_len >= 1)', BATCH),
    (HD, 'a refused connection is closed', 'close_conn = 1;\n                break;\n            }\n            if (payload_len >= 1)', 'break;\n            }\n            if (payload_len >= 1)', BATCH),
    (RH, 'resendable is dispatched', 'if(host_cmd_resendable(cmd,clen))return', 'if(0)return', HOST),
    (RH, 'stale cut cleared', 'f->lw.cut = 0; /* an earlier', '(void)0; /* an earlier', HOST),
    (RH, 'spent budget stops', 'if (!left) {\n            rc = EFS_ERR_BUSY;', 'if (left < 0) {\n            rc = EFS_ERR_BUSY;', HOST),
    (RH, 'budget clamps the receive', 'if (left < io_ms)\n            io_ms = left;', '', HOST),
    (RH, 'armed before send', 'if (f && host_leader_wait_arm(pc->fd, &f->lw)) {', 'if (0) {', HOST),
    (RH, 'disarmed before the conn leaves', 'if (f)\n        host_leader_wait_disarm(&f->lw);', '', HOST),
    (RH, 'a cut conn is dropped', 'if (f && f->lw.cut)\n        server_peer_conn_drop', 'if (0)\n        server_peer_conn_drop', HOST),
    (RH, 'a cut dial that connected is not used', 'if (f && f->lw.cut) {\n        server_peer_conn_drop', 'if (0) {\n        server_peer_conn_drop', HOST),
    (RH, 'a refused connection is dropped', 'if (f && host_leader_wait_arm(pc->fd, &f->lw)) {\n        server_peer_conn_drop', 'if (f && host_leader_wait_arm(pc->fd, &f->lw)) {\n        server_peer_conn_release', HOST),
    (RH, 'the pool is given the cut flag', '&f->lw, &f->lw.cut};', '&f->lw, NULL};', HOST),
    (RH, 'an answered copy is not lost', 'f->lost = rc != EFS_OK && f->lw.cut;', 'f->lost = f->lw.cut;', HOST),
    (RH, 'a plain failure is not lost', 'f->lost = rc != EFS_OK && f->lw.cut;', 'f->lost = rc != EFS_OK;', HOST),
    (RH, 'the cut is remembered', 'f->cut |= f->lost;', '', HOST),
    (RH, 'a reply is remembered', 'f->replied |= rc == EFS_OK;', '', HOST),
    (RH, 'halted self forwards', 'led == h->raft_id && !host_group_incompatible(h, group)', 'led == h->raft_id', HOST),
    (RH, 'self refusal routes on', 'if (rep->rc != EFS_ERR_NOT_PRIMARY)\n                return rep->rc;\n            led', 'return rep->rc;\n            led', HOST),
    (RH, 'unknown leader keeps the preference', 'if (led >= 0 && led != h->raft_id)\n            prefer_rid = led;', 'if (led != h->raft_id)\n            prefer_rid = led;', HOST),
    (RH, 'a lost copy is sent again', 'if (!f.lost)\n            return f.cut', 'if (1)\n            return f.cut', HOST),
    (RH, 'old preference dropped after a cut', '        prefer_rid = -1;\n        efs_telemetry_log(0, "raft-host: forward-cut', '        efs_telemetry_log(0, "raft-host: forward-cut', HOST),
    (RH, 'uncut errors pass through', 'return f.cut && none', 'return none', HOST),
    (RH, 'a verdict after a cut passes', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY); /*', '1; /*', HOST),
    (RH, 'no reply after a cut is IO', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY); /*', '(rc == EFS_ERR_NOT_PRIMARY); /*', HOST),
    (RH, 'NOT_PRIMARY after a cut is IO', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY); /*', '(!f.replied); /*', HOST),
    # the down mark and the pick order
    (GV, 'arm refuses a newly marked target', 'peer_in(w->gv->peers_marked & ~w->base_marked, w->target) ? HOST_CUT_MARK :', '0 ? HOST_CUT_MARK :', VIEW),
    (GV, 'arm ignores a mark that stood at begin', 'w->gv->peers_marked & ~w->base_marked,', 'w->gv->peers_marked,', VIEW),
    (GV, 'begin takes the marks', '.base_marked = __atomic_load_n(&gv->peers_marked, __ATOMIC_RELAXED)}', '.base_marked = 0}', VIEW),
    (GV, "an arm refusal's cause is the mark", 'w->target) ? HOST_CUT_MARK :', 'w->target) ? HOST_CUT_LEADER :', VIEW),
    (GV, 'a mark cuts armed waits', 'wait_cut(w, HOST_CUT_MARK);', ';', VIEW),
    (GV, 'only a new mark cuts', 'uint32_t fresh = marked & ~gv->peers_marked;', 'uint32_t fresh = marked;', VIEW),
    (GV, 'only a marked target is cut', 'if (!w->cut && peer_in(fresh, w->target))', 'if (!w->cut && peer_in(missed, w->target))', VIEW),
    (GV, 'the first cause stays', 'if (!w->cut && peer_in(fresh, w->target))', 'if (peer_in(fresh, w->target))', VIEW),
    (GV, 'the marked set is kept', '__atomic_store_n(&gv->peers_marked, marked,', '__atomic_store_n(&gv->peers_marked, 0,', VIEW),
    (GV, 'the missed set is kept', '__atomic_store_n(&gv->peers_missed, missed,', '__atomic_store_n(&gv->peers_missed, 0,', VIEW),
    (RH, 'a mark ends the routing call', '(host_submit_fwd && host_submit_fwd->lw.cut == HOST_CUT_MARK))', '0)', HOST),
    (RH, 'a new leader does not end the routing call', 'host_submit_fwd->lw.cut == HOST_CUT_MARK))', 'host_submit_fwd->lw.cut))', HOST),
    (RH, 'a marked preference is dropped', 'if (prefer_rid >= 0 && prefer_rid < 32 && marked >> prefer_rid & 1u)', 'if (0)', HOST),
    (RH, 'only a marked preference is dropped', 'if (prefer_rid >= 0 && prefer_rid < 32 && marked >> prefer_rid & 1u)', 'if (prefer_rid >= 0 && prefer_rid < 32)', HOST),
    (RH, 'only the session lookup', 'return clen > 1 && cmd[1] == HOST_SESS_GET;', 'return clen > 1;', HOST),
    (RH, 'only the one-byte policy read', 'return clen == 1;', 'return 1;', HOST),
    (RH, 'forwarded reads are listed', 'case EFS_MSG_INODE_APPEND_HOLDERS:\n        return 1;', 'case EFS_MSG_INODE_APPEND_HOLDERS:\n        return 0;', HOST),
    (RH, 'a hold without identity keeps the wait', 'return reqlen == sizeof(struct efs_msg_inode_hold) + EFS_OPID_WIRE_LEN;', 'return 1;', HOST),
    (RH, 'only the identified nonblocking flock', 'return reqlen == sizeof(struct efs_msg_inode_flock) + EFS_FLOCK_RANGE_LEN + EFS_OPID_WIRE_LEN;', 'return reqlen >= sizeof(struct efs_msg_inode_flock);', HOST),
    (RH, 'a change with no two-copy case keeps the wait', '    case EFS_MSG_INODE_APPEND_HOLDERS:\n        return 1;', '    case EFS_MSG_INODE_APPEND_HOLDERS: case EFS_MSG_INODE_SETATTR:\n        return 1;', HOST),
    (SESS, 'a second hold copy answers its receipt', '    if(rc)return result.rc;\n    if(!gen)', '    if(!gen)', HOLD),
    (LOCK, 'a second lock copy reads its receipt', '    if(!r->request.id.seq)return 0; /* trusted internal apply / unchanged WAIT */\n', '    (void)reply;(void)wait;(void)kv;return 0;\n', FLOCK),
    (RH, 'other requests keep the wait', '    }\n    return 0;\n}\n\n/* The exchange of one forward', '    }\n    return 1;\n}\n\n/* The exchange of one forward', HOST),
    (RH, 'an inode dial is armed', 'w, &w->cut};\n        pc = server_peer_conn_get_armed(host, port, &ar);', 'w, &w->cut};\n        pc = server_peer_conn_get(host, port);', HOST),
    (RH, 'a cut inode dial is not used', 'if (w && (w->cut || host_leader_wait_arm(pc->fd, w))) {', 'if (w && host_leader_wait_arm(pc->fd, w)) {', HOST),
    (RH, 'an inode wait is armed', 'if (w && (w->cut || host_leader_wait_arm(pc->fd, w))) {', 'if (w && w->cut) {', HOST),
    (RH, 'an inode wait is disarmed', 'if (w)\n        host_leader_wait_disarm(w);', '', HOST),
    (RH, 'a cut inode connection is dropped', 'if (ok && !(w && w->cut))', 'if (ok)', HOST),
    (RH, 'an inode cut is logged', 'if (w && w->cut)\n        efs_telemetry_log', 'if (0)\n        efs_telemetry_log', HOST),
    (RH, 'a member that answered comes first', 'int r = marked >> rid & 1u ? 2 : missed >> rid & 1u ? 1 : 0;', 'int r = marked >> rid & 1u ? 2 : 0;', PICK),
    (RH, 'a marked member comes last', 'int r = marked >> rid & 1u ? 2 : missed >> rid & 1u ? 1 : 0;', 'int r = missed >> rid & 1u ? 1 : 0;', PICK),
    (RH, 'a marked member is still picked', 'int rid, best = -1, rank = 3;', 'int rid, best = -1, rank = 2;', PICK),
    (RH, 'a silent leader is passed over', 'if (skip >= 0 || !((missed | marked) >> rid & 1u))', 'if (1)', PICK),
    (RH, 'a marked leader is passed over', 'if (skip >= 0 || !((missed | marked) >> rid & 1u))', 'if (skip >= 0 || !(missed >> rid & 1u))', PICK),
    (RH, 'a leader named again is taken', 'if (skip >= 0 || !((missed | marked) >> rid & 1u))', 'if (!((missed | marked) >> rid & 1u))', PICK),
    (RH, 'a marked leader is forgotten', 'int old = rid;\n', 'int old = -2;\n', PICK),
    (RH, 'a leader that missed is kept first among equals', 'best = rid;\n                rank = 1;', 'rank = 3;', PICK),
    (CL, 'missed is the streak', 'if (hb_peer[id].streak)\n            *missed', 'if (hb_peer[id].down_until_ms)\n            *missed', BEAT),
    (CL, 'marked is the mark', 'if (hb_peer[id].down_until_ms)\n            *marked', 'if (hb_peer[id].streak)\n            *marked', BEAT),
    (CL, 'bit is id minus one', '*marked |= 1u << (id - 1u);', '*marked |= 1u << (id & 31u);', BEAT),
    (RH, 'the wait is scoped to the call', '        host_submit_fwd = NULL;\n', '', HOST),
    (PP, 'a cut dial is not counted', 'if (!(ar && ar->cut && *ar->cut)) {', 'if (1) {', POOL),
    (PP, 'an uncut armed dial counts', 'if (!(ar && ar->cut && *ar->cut)) {', 'if (!(ar && ar->cut)) {', POOL),
    (PP, 'a caller without a flag counts', 'if (!(ar && ar->cut && *ar->cut)) {', 'if (!(ar && (!ar->cut || *ar->cut))) {', POOL),
    (PP, 'an unarmed dial counts', 'if (!(ar && ar->cut && *ar->cut)) {', 'if (ar && !(ar->cut && *ar->cut)) {', POOL),
    (PP, 'the dial is armed', 'struct efs_conn *nc = peer_connect(h, pt, ar);', 'struct efs_conn *nc = peer_connect(h, pt, NULL);', POOL),
    (RH, 'only a shrink finishes pins', 'if (rc == EFS_OK && size < ex->size)', 'if (rc == EFS_OK)', REUSE),
    (RH, 'an equal size is not a shrink', 'if (rc == EFS_OK && size < ex->size)', 'if (rc == EFS_OK && size <= ex->size)', REUSE),
    (RH, 'a shrink does finish pins', '            host_pins_finish(h, ino); /* before', '            if (0) host_pins_finish(h, ino); /* before', REUSE),
    (RH, 'a failed RESOLVE keeps the decision', 'int rc = host_bg_propose(h, efs_raft_shard_group(parts->shard[i]), cmd, 22, 1);\n        if (rc != EFS_OK)\n            return rc;', '(void)host_bg_propose(h, efs_raft_shard_group(parts->shard[i]), cmd, 22, 1);', SWEEP),
    (RH, 'a finished decision is retired', '    host_txn_retire(h, t, coord);\n    return EFS_OK;', '    return EFS_OK;', SWEEP),
    (RH, 'an undecided pin is left alone', 'continue; /* undecided: its publisher', 'decision = EFS_TXN_ABORT; /* undecided: its publisher', SWEEP),
    (RH, 'no row, no finish', 'if (efs_meta_apply_get_inode(h->kv, ino, &row) != EFS_OK ||', 'if ((efs_meta_apply_get_inode(h->kv, ino, &row), 0) ||', SWEEP),
    (RH, 'a failed pin scan finishes nothing', 'efs_meta_pub_pins(h->kv, ino, row.generation, t, parts, HOST_PIN_FINISH, &n) != EFS_OK)', '(efs_meta_pub_pins(h->kv, ino, row.generation, t, parts, HOST_PIN_FINISH, &n), 0))', SWEEP),
    (PS, 'the pin scan stops at its cap', 'return ++a->n == a->cap;', '++a->n;\n    return 0;', PUB),
    (PS, 'no room is refused', '|| !cap || !n)', '|| !n)', PUB),
    (PS, 'a pin that does not parse is an error', 'if (a.rc != EFS_OK)\n        return a.rc;\n    if (rc < 0)', 'if (rc < 0)', PUB),
    (RH, 'an aborted publication is finished', '(decision != EFS_TXN_COMMIT && decision != EFS_TXN_ABORT)', '(decision != EFS_TXN_COMMIT)', SWEEP),
    (RH, 'a committed publication is finished', '(decision != EFS_TXN_COMMIT && decision != EFS_TXN_ABORT)', '(decision != EFS_TXN_ABORT)', SWEEP),
    (RH, 'the sweep counts a failed drive', 'coord, recs[i].decision) != EFS_OK)\n            h->dec_sweep_fail++;', 'coord, recs[i].decision) == EFS_OK)\n            h->dec_sweep_fail++;', SWEEP),
    # K204 F3: a retry ends its own marks; a handler whose caller is gone does not cut.
    (RH, 'another request keeps its marks', 'if (efs_kv_get(h->kv, gk, gl, val, &vl) != EFS_OK)\n            continue;', 'if (0)\n            continue;', SWEEP),
    (RH, 'a recorded commit is driven as one', '        if (rc == EFS_ERR_PROTO)\n            decision = EFS_TXN_COMMIT;\n        else if (rc != EFS_OK)\n            return 0; /* undecided', '        if (0)\n            decision = EFS_TXN_COMMIT;\n        else if (rc != EFS_OK)\n            return 0; /* undecided', SWEEP),
    (RH, 'an unknown DECIDE drives nothing', 'return 0; /* undecided here', '(void)0; /* undecided here', SWEEP),
    (RH, 'a driven transaction recaptures', 'rc = EFS_ERR_BUSY;\n            continue; /* capture again */', 'rc = EFS_OK; /* capture again */', REUSE),
    (RH, 'gone caller: no marks touched', '        if (host_caller_gone(ino)) {\n            rc = EFS_ERR_BUSY;', '        if (0) {\n            rc = EFS_ERR_BUSY;', REUSE),
    (RH, 'gone caller: no proposal', 'rc = host_caller_gone(ino) ? EFS_ERR_BUSY : host_propose(', 'rc = host_propose(', REUSE),
]


def main():
    tree = Path(sys.argv[1]).resolve()
    work = Path(tempfile.mkdtemp(prefix='efs-k205-mutants-', dir=os.environ.get('TMPDIR'))) / 'tree'
    for d in ('src', 'include', 'tests'):
        shutil.copytree(tree / d, work / d)
    shutil.copy2(tree / 'libefs.a', work / 'libefs.a')

    # A mutant must fail the test's assertions, not the compile: what a removal leaves unused is not an error.
    cc = os.environ.get('CC', 'cc') + ' -Wno-unused-function -Wno-unused-variable -Wno-unused-parameter -Wno-misleading-indentation'
    env = dict(os.environ, CC=cc)

    def run(cmd):
        """(exit status, True when the compiler refused the mutated text)"""
        try:
            r = subprocess.run(cmd.format(cc=cc), shell=True, cwd=work, timeout=120, env=env, errors='replace',
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired:
            return -1, False
        return r.returncode, bool(re.search(r'\.[ch]:\d+:\d+: (fatal )?error:', r.stdout))

    for cmd in (VIEW, HOST, POOL, PICK, BEAT, HOLD, FLOCK, REUSE, SWEEP, PUB, BATCH):
        assert run(cmd)[0] == 0, 'the unmodified tree fails: ' + cmd
    bad = 0
    for path, what, old, new, cmd in M:
        text = (work / path).read_text()
        if text.count(old) != 1:
            print('NOT FOUND (%d) %s: %s' % (text.count(old), path, what))
            bad += 1
            continue
        (work / path).write_text(text.replace(old, new))
        rc, refused = run(cmd)
        (work / path).write_text(text)
        verdict = 'NOCOMPILE' if refused else 'killed' if rc else 'SURVIVED'
        print('%-9s %s: %s' % (verdict, path, what), flush=True)
        bad += verdict != 'killed'
    print('mutants: %d, not killed %d' % (len(M), bad))
    shutil.rmtree(work.parent)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
