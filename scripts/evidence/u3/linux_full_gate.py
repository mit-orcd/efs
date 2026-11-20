#!/usr/bin/env python3
"""Run the existing complete code gate on U3's reserved fcstor010 tree.

No arbitrary commands, test filtering, deadline overrides or foreign cleanup.
Keep the runner's full output, including failures and host limitations.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import linux_rename_gate as gate


def main():
    assert socket.gethostname().split('.')[0] == 'fcstor010'
    owner = json.loads(gate.LOCK.read_text())
    assert owner['nonce'] == gate.NONCE and owner['source'] == str(gate.SRC)
    assert gate.digest(gate.SRC / 'src/server/raft_host.c') == gate.HOST_HASH
    assert gate.digest(gate.SRC / 'src/meta/meta_apply/pins.c') == gate.PINS_HASH
    out = gate.ART / 'fixed-complete-gate'
    out.mkdir(exist_ok=False)
    gate.snapshot(out, 'before')
    # Refuse to overwrite an earlier runner's output. The failed make test
    # evidence is separately retained in fixed-full-test and stays untouched.
    names = ['build.log', 'build.failed', 'enum.log', 'enum.failed', 'cmds.raw',
             'cmds.txt', 'summary.txt', 'progress.txt', 'timings.tsv']
    assert not any((gate.SRC / name).exists() for name in names)
    gate.save(out / 'plan-identity.json', {
        'script_sha256': gate.digest(Path(__file__)),
        'helper_sha256': gate.digest(Path(gate.__file__)),
        'production_commit': gate.COMMIT,
        'runner_sha256': gate.digest(gate.SRC / 'scripts/make_test_summary.sh'),
        'catalogue_sha256': gate.digest(gate.SRC / 'tests/budgets.tsv'),
        'makefile_sha256': gate.digest(gate.SRC / 'Makefile')})
    env = dict(os.environ, TMPDIR=str(gate.TEMP),
               EFS_FUSE_PREFIX=str(gate.TEMP / 'fuse-prefix'),
               EFS_GIT_ID=gate.COMMIT, EFS_GIT_BRANCH='u3-lower-cost-guard',
               EFS_GIT_DESCRIBE='U3-1ed0943fca35', EFS_TEST_TARGET='test-all',
               EFS_TEST_JOBS='8', EFS_BUILD_JOBS='6')
    # Transport-specific fixtures set their own transport. The settings
    # provenance fixture must observe deployment defaults in its baseline.
    env.pop('EFS_TRANSPORT', None)
    with (out / 'all-user-top.log').open('xb') as log:
        monitor = subprocess.Popen(['timeout', '3610s', 'top', '-b', '-c',
                                    '-w', '512', '-d', '1'],
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            result = gate.run(out, 'complete-gate',
                              ['bash', 'scripts/make_test_summary.sh'], env, 3600)
        finally:
            if monitor.poll() is None:
                status = Path('/proc/%d/status' % monitor.pid).read_text()
                assert '\nPPid:\t%d\n' % os.getpid() in status
                monitor.terminate()
            monitor.wait(timeout=15)
            for name in names:
                source = gate.SRC / name
                if source.is_file():
                    shutil.copyfile(source, out / name)
    gate.save(out / 'verdict.json', result)
    gate.snapshot(out, 'after')
    # The runner preserves failing command logs in SRC/tmp. Retain them and
    # runtime trees for investigation; pruning is a separate checked step.
    return 0 if result['rc'] == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
