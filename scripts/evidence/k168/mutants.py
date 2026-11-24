#!/usr/bin/env python3
"""K168 mutants of the hint rules in src/server/raft_host.c. Each must be killed by
tests/test_k168_hint_down.py (live, four formed efsd; the zeroed-hint rule is a source check).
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
    # the pool cooldown and the heartbeat mark each suffice after a SIGKILL; the stop test (SIGSTOP: dials succeed) needs the heartbeat
    'hint ignores the peer pool cooldown': ('return found && (down || server_peer_is_down(host, port));', 'return found && down;'),
    'hint sites name the lowest hosting member again': ('static int host_hint_peer(struct efs_raft_host *h, const uint8_t *groups, int ng)\n{\n    int rid;\n',
                                                         'static int host_hint_peer(struct efs_raft_host *h, const uint8_t *groups, int ng)\n{\n    return host_pick_peer(h, groups, ng, -1);\n    int rid;\n'),
    'a failed forward leaves hint 0 (submit)': ('    rep->leader_hint = -1; /* K168: no hint, not node 1 (a zeroed hint names member 0) */\n', ''),
    'a failed forward leaves hint 0 (remote cmd)': ('    rep->leader_hint = -1; /* K168: a failed forward carries no hint, never member 0 */\n', ''),
}


def build():
    subprocess.run(['make', '-j8', 'efsd'], cwd=tree, check=True, capture_output=True)


def run_test():
    return subprocess.run([sys.executable, str(tree / 'tests/test_k168_hint_down.py'), str(tree)],
                          capture_output=True, text=True).returncode


survived = []
try:
    for name, (a, b) in MUTANTS.items():
        assert a in orig, name
        f.write_text(orig.replace(a, b, 1))
        build()
        rc = run_test()
        print('%-48s %s' % (name, 'killed' if rc else 'SURVIVED'), flush=True)
        if not rc:
            survived.append(name)
finally:
    f.write_text(orig)
    build()
print('unmutated test rc=%d' % run_test())
sys.exit(1 if survived else 0)
