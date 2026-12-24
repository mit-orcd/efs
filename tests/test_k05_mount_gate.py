#!/usr/bin/env python3
"""A case whose EFS mount does not come up ends nonzero before any file call.

The K5 fence gate once went on after both mounts failed: it created, renamed and wrote files in the plain local
directories under the mount points (T4, docs/status/2026-11/t4-or-rerun-20261128.md). Here it runs against stub
binaries whose client mounts nothing, once exiting 1 and once exiting 0. The Mount helper of the Python cases
is checked with an efs-fuse that exits at once. No cluster, port or FUSE is used.
"""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as kd  # noqa: E402
from store_root import mount_path  # noqa: E402

if not sys.platform.startswith('linux'):   # the gate is a Linux script (findmnt, ss, GNU wc)
    print('mount failure: SKIP, Linux only')
    sys.exit(0)


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\n' + text + '\n')
    path.chmod(0o755)


with tempfile.TemporaryDirectory(prefix='efs-k05-mount-') as directory:
    work = Path(directory).resolve()
    script(work / 'bin/ss', 'exit 0')           # the port check: nothing listens
    script(work / 'bin/fusermount3', 'exit 1')  # nothing here is ever mounted
    env = dict(os.environ, PATH=f'{work / "bin"}:{os.environ["PATH"]}', K05_KEEP='1')
    runs = []
    for client_rc in (1, 0):
        rel = work / f'rel{client_rc}'
        script(rel / 'efsd', "[ \"$1\" = --init-cluster ] && exit 0\n"  # K498: the founding step returns
                             "echo listening; echo 'raft-host: formed: 3 members'; exec sleep 30")
        script(rel / 'efs-fuse', 'exit 1')
        # An answer every later check of the old gate accepted, so that it ran to its end at once.
        script(rel / 'efs-mgmt', "echo 'rc=0 status=0 epoch=2 state=1 epoch=1 state=1'")
        script(rel / 'scripts/client.sh', f'[ "$1" = stop ] && exit 0; echo "client: mount failed"; exit {client_rc}')
        posix = rel / 'tests/posix/posix_suite.py'
        posix.parent.mkdir(parents=True)
        posix.write_text(f'open({str(work / f"posix-ran{client_rc}")!r}, "w").close()\n')
        run = work / f'run{client_rc}'
        runs.append((client_rc, run, subprocess.Popen(
            ['bash', str(ROOT / 'scripts/evidence/k05/k05_session_fence_gate.sh'), str(rel), str(run), '18600'],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)))
    try:
        for client_rc, run, process in runs:
            output, _ = process.communicate(timeout=15)
            assert process.returncode == 1, (client_rc, process.returncode, output)
            assert f'GATE FAIL: {mount_path(run)}/mntA is not an EFS mount' in output, output
            assert 'CHECK mount-A FAIL' in output, output
            for later in ('mount-B', 'posix-core-A', 'fixtures-A', 'fence-A', 'fenced-', 'peer-B'):
                assert f'CHECK {later}' not in output, (later, output)
            assert not (work / f'posix-ran{client_rc}').exists(), output
            left = [str(p) for m in ('mntA', 'mntB') for p in (mount_path(run) / m).iterdir()]
            assert not left, ('file calls on an unmounted directory', left, output)
    finally:
        for _, _, process in runs:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()

    if mount_path(work) != work:   # a TMPDIR inside a run directory: the gate's mount points are outside `work`
        shutil.rmtree(mount_path(work))

    class NoCluster:
        dir, mnt, env = work / 'cluster', work / 'cluster/.m', None
        mount_logs, mounts, notes = [], [], []

        def ep(self, node):
            return 'unused'

    NoCluster.dir.mkdir()
    script(work / 'efs-fuse', 'echo refused; exit 1')
    kd.FUSE = work / 'efs-fuse'
    os.environ['PATH'] = env['PATH']
    try:
        kd.Mount(NoCluster(), 1, 'm')
    except AssertionError as e:
        assert 'EFS mount did not come up (efs-fuse exit 1)' in str(e) and 'refused' in str(e), e
    else:
        raise AssertionError('a Mount whose efs-fuse failed was returned to its caller')
    assert shutil.which('fusermount3') == str(work / 'bin/fusermount3')
print('mount failure: the K5 gate and the Mount helper end before any file call PASS')
