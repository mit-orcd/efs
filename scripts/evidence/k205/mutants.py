#!/usr/bin/env python3
"""python3 mutants.py <tree>

K205: every branch condition of the forward cut, broken one at a time in a copy of <tree>, must fail the unit test
named for it (and the same for the K204 shrink that finishes a publication). Build <tree> first. Linux, where the tests
pass unmodified (that is checked first). Output: one line per mutant, `killed`, `SURVIVED` or `NOCOMPILE` (which proves nothing); exit 1 unless every mutant is
killed and every mutation text is found exactly once.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

GV, RH, PP = 'src/server/group_view.c', 'src/server/raft_host.c', 'src/server/peer_pool.c'
VIEW = ('{cc} -std=gnu11 -O1 -Wall -Wextra -Wno-unused-function -Wno-deprecated-declarations -pthread -Iinclude '
        '-Isrc/server tests/test_group_view.c src/server/group_view.c -o gv.bin && ./gv.bin test_leader_wait')
HOST = 'python3 tests/test_host_read_deadline.py'
POOL = 'python3 tests/test_peer_pool_deadline.py'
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
    (GV, 'arm refuses after a move', 'moved = v.has && leader_moved(w, v.leader, v.term);', 'moved = 0;', VIEW),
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
    (RH, 'a lost copy is sent again', 'if (!f.lost)\n            return', 'if (1)\n            return', HOST),
    (RH, 'old preference dropped after a cut', '        prefer_rid = -1;\n        efs_telemetry_log(0, "raft-host: forward-cut', '        efs_telemetry_log(0, "raft-host: forward-cut', HOST),
    (RH, 'uncut errors pass through', 'return f.cut && rc', 'return rc', HOST),
    (RH, 'a verdict after a cut passes', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY)', '1', HOST),
    (RH, 'no reply after a cut is IO', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY)', '(rc == EFS_ERR_NOT_PRIMARY)', HOST),
    (RH, 'NOT_PRIMARY after a cut is IO', '(!f.replied || rc == EFS_ERR_NOT_PRIMARY)', '(!f.replied)', HOST),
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

    for cmd in (VIEW, HOST, POOL, REUSE, SWEEP, PUB):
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
