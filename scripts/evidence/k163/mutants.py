#!/usr/bin/env python3
"""K163 mutants of the sess_rpc stale-hint fix (src/mgmt/efs_mgmt.c). Each mutant must be
killed by tests/test_k163_stale_hint.py. Run on a build host in a scratch copy of the
tree, never in a checkout you want to keep: python3 mutants.py TREE (needs make, efs-mgmt
buildable with EFS_FUSE_PREFIX in the environment). Exit 0 when every mutant is killed."""
import subprocess, sys
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
src = tree / 'src/mgmt/efs_mgmt.c'
orig = src.read_text()
MUTANTS = {
    'reseed keeps the dead target': (
        'ambiguous submitted command. */\n            snprintf(target,sizeof(target),"%s",host);target_port=port;',
        'ambiguous submitted command. */'),
    'fallback also for the seed': (
        'if(target_port==port && !strcmp(target,host)){', 'if(0){'),
    'no fallback, IO as before': (
        'goto reseed;', 'out->rc=EFS_ERR_IO;return out->rc;'),
}


def build():
    subprocess.run(['make', '-j8', 'efs-mgmt'], cwd=tree, check=True, capture_output=True)


def run_test():
    return subprocess.run([sys.executable, str(tree / 'tests/test_k163_stale_hint.py'), str(tree)],
                          capture_output=True, text=True).returncode


survived = []
try:
    for name, (a, b) in MUTANTS.items():
        assert orig.count(a) == 1, name
        src.write_text(orig.replace(a, b))
        build()
        rc = run_test()
        print('%-34s %s' % (name, 'killed' if rc else 'SURVIVED'), flush=True)
        if not rc:
            survived.append(name)
finally:
    src.write_text(orig)
    build()
print('unmutated test rc=%d' % run_test())
sys.exit(1 if survived else 0)
