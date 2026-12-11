#!/usr/bin/env python3
"""scripts/efs-build.sh --dry-run: one build per group, the right copies, an
unknown host refused. Reaches no host (ssh on PATH is a stub that fails).

Usage: python3 tests/test_efs_build.py"""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
if subprocess.run(['git', '-C', str(root), 'rev-parse', '--verify', '-q', 'HEAD'], capture_output=True).returncode:
    # efs-build.sh builds a Git commit from the coordinator checkout; host trees come from git archive
    print('SKIP: efs-build.sh needs a Git checkout (this tree has no .git)')
    raise SystemExit(0)
with tempfile.TemporaryDirectory() as tmp:
    stub = Path(tmp) / 'ssh'
    stub.write_text('#!/bin/sh\nexit 99\n')
    stub.chmod(0o755)
    env = dict(os.environ, PATH=tmp + os.pathsep + os.environ['PATH'], EFS_ORCD=str(stub))

    def run(*args):
        return subprocess.run([str(root / 'scripts/efs-build.sh'), '--dry-run', 'HEAD'] + list(args),
                              env=env, capture_output=True, text=True)

    r = run('xefs2', 'xefs3', 'fcstor004', 'fcstor005', 'node9900', 'intel2', 'xefs2')
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()[1:]
    builds = [l.split()[2] for l in lines if l.startswith('build on ')]
    assert builds == ['xefs1', 'fcstor003', 'intel1'], builds
    copies = [l.split(':')[0] for l in lines if l.startswith('copy ')]
    assert copies == [
        'copy xefs1 -> xefs2 via this Mac',
        'copy xefs1 -> xefs3 via this Mac',
        'copy fcstor003 -> fcstor004 via the shared home',
        'copy fcstor003 -> fcstor005 via the shared home',
        'copy fcstor003 -> node9900 via this Mac',
        'copy intel1 -> intel2 via this Mac',
    ], copies

    r = run('xefs2', 'nohost')
    assert r.returncode == 2 and 'unknown host nohost' in r.stderr and not r.stdout, (r.stdout, r.stderr)

    # Holds: the tracker is a stub curl. Another session's hold on a target refuses; one's own does not.
    held = '[{"host":"xefs3","title":"K1 run","session_id":"other"},{"host":"xefs1","title":"mine","session_id":"me"}]'
    curl = Path(tmp) / 'curl'
    curl.write_text("#!/bin/sh\necho '%s'\n" % held)
    curl.chmod(0o755)
    env['EFS_SESSION_ID'] = 'me'
    r = run('xefs1', 'xefs2')
    assert r.returncode == 0, r.stderr
    r = run('xefs2', 'xefs3')
    assert r.returncode == 2 and 'xefs3 is held by K1 run (other)' in r.stderr, r.stderr
    curl.write_text('#!/bin/sh\nexit 7\n')
    r = run('xefs2')
    assert r.returncode == 2 and 'tracker does not answer' in r.stderr, r.stderr
    del env['EFS_SESSION_ID']
    r = subprocess.run([str(root / 'scripts/efs-build.sh'), 'HEAD', 'xefs2'], env=env, capture_output=True, text=True)
    assert r.returncode == 2 and 'EFS_SESSION_ID' in r.stderr, r.stderr

# Every build host has a row of its own, in the same group.
rows = {f[0]: f for f in (l.split() for l in (root / 'scripts/build-groups.tsv').read_text().splitlines())
        if f and not f[0].startswith('#')}
for name, f in rows.items():
    assert len(f) == 8 and rows[f[2]][1] == f[1] and rows[f[2]][2] == f[2], f
print('PASS: efs-build.sh dry run and build-groups.tsv')
