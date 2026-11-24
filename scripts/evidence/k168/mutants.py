#!/usr/bin/env python3
"""K168 mutants of the hint rules in src/server/raft_host.c. Each must be killed by
tests/test_k168_hint_unit.py (real functions, stubs), tests/test_k168_hint_writers.py (source rule) or tests/test_k168_hint_down.py (live, four formed efsd).
Run on a build host in a scratch copy of the tree, never in a checkout you want to keep:
python3 mutants.py TREE (needs make, EFS_FUSE_PREFIX in the environment). Exit 0 when all are killed."""
import subprocess, sys
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
f = tree / 'src/server/raft_host.c'
orig = f.read_text()
MUTANTS = {
    'hint ignores every liveness signal': ('return found && (down || server_peer_is_down(host, port));', 'return 0;'),
    'hint ignores the heartbeat mark': ('down = h->s->nodes[i].down_until_ms != 0;', 'down = 0;'),
    # the live test cannot time the pool cooldown (the heartbeat mark alone suffices after a SIGKILL); the unit test feeds each input alone
    'hint ignores the peer pool cooldown': ('return found && (down || server_peer_is_down(host, port));', 'return found && down;'),
    'hint sites name the lowest hosting member again': ('static int host_hint_peer(struct efs_raft_host *h, const uint8_t *groups, int ng)\n{\n    int rid;\n',
                                                         'static int host_hint_peer(struct efs_raft_host *h, const uint8_t *groups, int ng)\n{\n    return host_pick_peer(h, groups, ng, -1);\n    int rid;\n'),
    'expiry path hints host_pick_peer again (B1)': ('out->leader_hint=host_hint_peer(h,both,2);return; /* K168: no h->mu, so no s->lock under it */',
                                                    'pthread_mutex_lock(&h->mu);int peer=host_pick_peer(h,both,2,-1);pthread_mutex_unlock(&h->mu);out->leader_hint=peer;return;'),
    'retired-group hint keeps a dead remembered leader (N1)': ('        out->leader_hint = host_hint_leader(h, group);\n        return;', '        out->leader_hint = host_fwd_leader_pick(h, group, -1);\n        return;'),
    'query path names a raw pick as primary_id again (round 2)': ('    int peer=capable ? -1 : host_hint_peer(h,both,2);\n    if (!capable) {', '    int peer=capable ? -1 : host_pick_peer(h,both,2,-1);\n    if (!capable) {'),
    'forward refusal stores a raw pick (round 3 sink)': ('        *leader_hint = host_hint_leader(h, group);\n    return 1;', '        *leader_hint = host_fwd_leader_pick(h, group, -1);\n    return 1;'),
    'raw pick kept in a hint variable (close append)': ('target=host_pick_peer(h,groups,2,-1);', 'hint=host_pick_peer(h,groups,2,-1);'),
    'the forward pick names this member (round 4)': ('ACQUIRE) || rid == h->raft_id || rid == skip)', 'ACQUIRE) || rid == skip)'),
    'a failed forward leaves hint 0 (submit)': ('    rep->leader_hint = -1; /* K168: no hint, not node 1 (a zeroed hint names member 0) */\n', ''),
    'a failed forward leaves hint 0 (remote cmd)': ('    rep->leader_hint = -1; /* K168: a failed forward carries no hint, never member 0 */\n', ''),
}


def build():
    subprocess.run(['make', '-j8', 'efsd'], cwd=tree, check=True, capture_output=True)


def run_test():
    """'unit' or 'live' when that test fails, else None; the unit test needs no build and goes first."""
    for name, tail in (('unit', ['tests/test_k168_hint_unit.py']), ('writers', ['tests/test_k168_hint_writers.py']), ('live', ['tests/test_k168_hint_down.py', str(tree)])):
        if subprocess.run([sys.executable, str(tree / tail[0])] + tail[1:], capture_output=True, text=True).returncode:
            return name
    return None


survived = []
try:
    for name, (a, b) in MUTANTS.items():
        assert a in orig, name
        f.write_text(orig.replace(a, b, 1))
        build()
        by = run_test()
        print('%-48s %s' % (name, 'killed by ' + by if by else 'SURVIVED'), flush=True)
        if not by:
            survived.append(name)
finally:
    f.write_text(orig)
    build()
print('unmutated tests failing: %s' % run_test())
sys.exit(1 if survived else 0)
