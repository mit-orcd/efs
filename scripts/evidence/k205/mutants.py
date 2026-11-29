#!/usr/bin/env python3
"""python3 mutants.py <tree>

K205: every branch condition of the forward cut and of the pick order, broken one at a time in a copy of <tree>, must fail the unit test
named for it. The tree needs `make libefs.a` first only if a test does. Linux or any host where the five tests pass
unmodified (that is checked first). Output: one line per mutant, `killed`, `SURVIVED` or `NOCOMPILE` (which proves nothing); exit 1 unless every mutant is
killed and every mutation text is found exactly once.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

GV, RH, PP = 'src/server/group_view.c', 'src/server/raft_host.c', 'src/server/peer_pool.c'
CL = 'src/server/cluster.c'
VIEW = ('{cc} -std=gnu11 -O1 -Wall -Wextra -Wno-unused-function -Wno-deprecated-declarations -pthread -Iinclude '
        '-Isrc/server tests/test_group_view.c src/server/group_view.c -o gv.bin && ./gv.bin test_leader_wait')
HOST = 'python3 tests/test_host_read_deadline.py'
POOL = 'python3 tests/test_peer_pool_deadline.py'
PICK = 'python3 tests/test_query_target_route.py'
BEAT = 'python3 tests/test_heartbeat_shutdown.py'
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
    (RH, 'PREPARE is not resent', 'return cmd[0] == EFS_MD_CMD_DECIDE ||', 'return cmd[0] == EFS_MD_CMD_PREPARE || cmd[0] == EFS_MD_CMD_DECIDE ||', HOST),
    (RH, 'batched PREPARE is not resent', 'return clen > 1 && (cmd[1] == EFS_MD_CMD_RESOLVE || cmd[1] == EFS_MD_CMD_DROP);', 'return 1;', HOST),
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
    (RH, 'a lost copy is sent again', 'if (!f.lost && !(', 'if (1 || !(', HOST),
    (RH, 'old preference dropped after a cut', '        prefer_rid = -1;\n        if (!f.marked', '        if (!f.marked', HOST),
    (RH, 'uncut errors pass through', 'return f.cut && none', 'return none', HOST),
    (RH, 'a verdict after a cut passes', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY); /*', '1; /*', HOST),
    (RH, 'no reply after a cut is IO', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY); /*', '(rc == EFS_ERR_NOT_PRIMARY); /*', HOST),
    (RH, 'NOT_PRIMARY after a cut is IO', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY); /*', '(!f.replied); /*', HOST),
    # the down mark and the pick order
    (GV, 'arm refuses a marked target', 'peer_in(w->gv->peers_marked, w->target) ? HOST_CUT_MARK :', '0 ? HOST_CUT_MARK :', VIEW),
    (GV, "an arm refusal's cause is the mark", 'w->target) ? HOST_CUT_MARK :', 'w->target) ? HOST_CUT_LEADER :', VIEW),
    (GV, 'a mark cuts armed waits', 'wait_cut(w, HOST_CUT_MARK);', ';', VIEW),
    (GV, 'only a marked target is cut', 'if (!w->cut && peer_in(marked, w->target))', 'if (!w->cut && peer_in(missed, w->target))', VIEW),
    (GV, 'the first cause stays', 'if (!w->cut && peer_in(marked, w->target))', 'if (peer_in(marked, w->target))', VIEW),
    (GV, 'the marked set is kept', '__atomic_store_n(&gv->peers_marked, marked,', '__atomic_store_n(&gv->peers_marked, 0,', VIEW),
    (GV, 'the missed set is kept', '__atomic_store_n(&gv->peers_missed, missed,', '__atomic_store_n(&gv->peers_missed, 0,', VIEW),
    (RH, 'a marked target is refused before the pool', 'if (marked >> rid & 1u) { /* arming', 'if (0) { /* arming', HOST),
    (RH, 'the mark is remembered', 'f->marked |= f->lost && f->lw.cut == HOST_CUT_MARK;', '', HOST),
    (RH, 'a leader cut is not a mark', 'f->marked |= f->lost && f->lw.cut == HOST_CUT_MARK;', 'f->marked |= f->lost;', HOST),
    (RH, 'a mark is per window', 'f.lost = f.replied = f.marked = 0;', 'f.lost = f.replied = 0;', HOST),
    (RH, 'a marked window without verdict goes again', 'if (!f.lost && !(f.marked && none && efs_iostats_now_us() < f.end_us))', 'if (!f.lost)', HOST),
    (RH, 'a verdict ends a marked window', '!(f.marked && none &&', '!(f.marked &&', HOST),
    (RH, 'the budget ends the asking', '&& none && efs_iostats_now_us() < f.end_us))', '&& none))', HOST),
    (RH, 'a staying mark logs once', 'if (!f.marked || !f.mark_logged)', 'if (1)', HOST),
    (RH, 'a leader cut after a mark still logs', 'if (!f.marked || !f.mark_logged)', 'if (!f.mark_logged)', HOST),
    (RH, 'only the session lookup', 'return clen > 1 && cmd[1] == HOST_SESS_GET;', 'return clen > 1;', HOST),
    (RH, 'only the one-byte policy read', 'return clen == 1;', 'return 1;', HOST),
    (RH, 'forwarded reads are listed', 'case EFS_MSG_INODE_APPEND_HOLDERS:\n        return 1;', 'case EFS_MSG_INODE_APPEND_HOLDERS:\n        return 0;', HOST),
    (RH, 'a create without identity keeps the wait', 'return reqlen == sizeof(struct efs_msg_inode_create) + EFS_OPID_WIRE_LEN;', 'return 1;', HOST),
    (RH, 'a setattr without identity keeps the wait', 'return reqlen == sizeof(struct efs_msg_inode_setattr) + EFS_OPID_WIRE_LEN;', 'return reqlen >= sizeof(struct efs_msg_inode_setattr);', HOST),
    (RH, 'a waiting flock carries its identity', ' || reqlen == flock + EFS_FLOCK_WAIT_EXTRA_LEN;', ';', HOST),
    (RH, 'an append without session keeps the wait', 'sizeof(struct efs_msg_inode_append) + EFS_SESS_WIRE_LEN + 8u;', 'sizeof(struct efs_msg_inode_append);', HOST),
    (RH, 'other requests keep the wait', '    }\n    return 0;\n}\n\n/* The exchange of one forward', '    }\n    return 1;\n}\n\n/* The exchange of one forward', HOST),
    (RH, 'a marked member is not asked', 'if (marked >> rid & 1u) /* arming would refuse */\n            return -1;', ';', HOST),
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
]


def main():
    tree = Path(sys.argv[1]).resolve()
    work = Path(tempfile.mkdtemp(prefix='efs-k205-mutants-', dir=os.environ.get('TMPDIR'))) / 'tree'
    for d in ('src', 'include', 'tests'):
        shutil.copytree(tree / d, work / d)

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

    for cmd in (VIEW, HOST, POOL, PICK, BEAT):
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
