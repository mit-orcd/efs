#!/usr/bin/env python3
"""Fixed remaining U3 fcstor010 phases. No arbitrary commands or foreign cleanup."""
import argparse
import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import tarfile
import time
import linux_rename_gate as gate

LIVE = [
    ['python3', 'tests/test_k121_late_truncate.py', 'slow'],
    ['python3', 'tests/test_k121_late_truncate.py', 'fenced'],
    ['python3', 'tests/test_k121_late_truncate.py', 'overwrite'],
    ['python3', 'tests/test_k121_late_truncate.py', 'session'],
    ['python3', 'tests/test_k121_fwd.py'],
    ['python3', 'tests/test_k121_pin_recovery.py'],
    ['python3', 'tests/test_k121_dup_entry.py'],
    ['python3', 'tests/test_k121_late_entry.py'],
    ['python3', 'tests/test_k121_unlink_link.py'],
    ['python3', 'tests/test_k121_decision_rows.py'],
    ['python3', 'tests/test_k121_client_refresh.py'],
    ['python3', 'tests/test_k126_victim.py'],
    ['python3', 'tests/test_k126_client_refresh.py', 'unlink'],
    ['python3', 'tests/test_k126_client_refresh.py', 'rename'],
]


def live(out, env):
    budgets = {}
    for line in (gate.SRC / 'tests/budgets.tsv').read_text().splitlines():
        if not line or line.startswith('#'):
            continue
        f = line.split('\t')
        if len(f) >= 7 and f[0] != 'command':
            budgets[f[0]] = float(f[1])
    results = []
    for index, cmd in enumerate(LIVE):
        key = ' '.join(cmd)
        assert key in budgets, key
        case = out / ('case-%02d' % index)
        case.mkdir()
        gate.snapshot(case, 'before')
        bound = budgets[key]
        result = gate.run(case, 'test', ['timeout', '-k', '10s', '%gs' % bound] + cmd,
                          env, int(bound) + 20)
        result['declared_budget_s'] = bound
        text = (case / 'test.log').read_text(errors='replace')
        result['notrun_lines'] = [x for x in text.splitlines() if 'NOTRUN' in x]
        gate.save(case / 'verdict.json', result)
        results.append(result)
        gate.save(out / 'results.json', results)
        gate.snapshot(case, 'after')
        if result['rc'] != 0 or result['notrun_lines']:
            raise RuntimeError('live gate did not qualify; original bound/evidence retained')


def timings(out, env):
    results = []
    for index in range(1, 4):
        case = out / ('run-%d' % index)
        case.mkdir()
        gate.snapshot(case, 'before')
        # Bounded observation, not an added test sleep or altered deadline.
        with (case / 'all-user-top.log').open('xb') as log:
            monitor = subprocess.Popen(['timeout', '110s', 'top', '-b', '-c', '-w', '512', '-d', '1'],
                                       stdout=log, stderr=subprocess.STDOUT)
            try:
                result = gate.test_run(case, env)
            finally:
                if monitor.poll() is None:
                    status = Path('/proc/%d/status' % monitor.pid).read_text()
                    assert '\nPPid:\t%d\n' % os.getpid() in status
                    monitor.terminate()
                monitor.wait(timeout=15)
        gate.snapshot(case, 'after')
        results.append(result)
        gate.save(out / 'results.json', results)
        if result['verdict'] != 'PASS':
            raise RuntimeError('timing run failed; no budget change or unchanged repeat')
    gate.save(out / 'timing-summary.json', {'elapsed_s': [x['elapsed_s'] for x in results],
              'note': 'Gate-runtime observations only; inspect monitor for external overlap. Not a lower-cost benchmark.'})


def sanitizer(out, env, mode):
    build = Path('/tmp/efs-U3-20261119-' + mode)
    build.mkdir(exist_ok=False)
    archive = gate.ART / 'source.tar'
    assert gate.digest(archive) == 'f7b5379a8c649d5e00725b6a9b01183349345fb1b000129ff807fcd73195ce69'
    with tarfile.open(archive) as source:
        for member in source.getmembers():
            target = (build / member.name).resolve()
            assert build in target.parents and not member.isdev()
            if member.issym() or member.islnk():
                assert build in (target.parent / member.linkname).resolve().parents
        source.extractall(build)
    flags = '-fsanitize=thread' if mode == 'tsan' else '-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic'
    link = '-lpthread -lm -ldl -libverbs ' + ('-fsanitize=thread' if mode == 'tsan' else '-fsanitize=address,undefined')
    cmd = ['make', '-C', str(build), '-j6', 'CC=gcc', 'EXTRA_DEFS=' + flags, 'LDFLAGS=' + link, 'test-bins']
    built = gate.run(out, 'build', cmd, env, 900)
    if built['rc'] != 0:
        raise RuntimeError('sanitized product build failed; not a test pass')
    gate.save(out / 'binary-identities.json', {p: gate.digest(build / p) for p in ['efsd', 'efs-fuse', 'tests/faults/efsd', 'libefs.a']})
    # Use the existing complete product lists. Prebuilt fresh trees avoid
    # make clean and its rm -rf path; explicit logdir preserves PASS logs too.
    env = dict(env, EFS_SAN_BUILD=str(build), EFS_SAN_LOGDIR=str(out / 'reports'), EFS_SAN_JOBS='6')
    checked = gate.run(out, 'sanitizer', ['bash', 'tests/sanitizer_check.sh', mode], env, 3600)
    gate.save(out / 'verdict.json', checked)
    if checked['rc'] != 0:
        raise RuntimeError('sanitizer failed or NOTRUN; retain exact verdict')


def prerequisites(out, env):
    """Use standard gates' own probes before building unsupported products.

    A deliberately absent EFS_SAN_BUILD makes a supported runtime stop at
    the build prerequisite, rather than invoking the script's copy/clean
    fallback. Only rc3 from the standard probe is classified NOTRUN. If the
    runtime works, the existing fresh-tree asan/tsan phase is still required.
    """
    results = {}
    for mode in ['asan', 'tsan']:
        case = out / mode
        case.mkdir()
        build = Path('/tmp/efs-U3-20261119-' + mode)
        assert not build.exists()
        settings = dict(env, EFS_SAN_BUILD=str(build),
                        EFS_SAN_LOGDIR=str(case / 'reports'))
        result = gate.run(case, 'standard-gate',
                          ['bash', 'tests/sanitizer_check.sh', mode], settings, 60)
        text = (case / 'standard-gate.log').read_text(errors='replace')
        if result['rc'] == 3 and 'NOTRUN:' in text:
            result['verdict'] = 'NOTRUN runtime prerequisite; no product coverage'
        elif result['rc'] == 1 and 'has no built efsd/efs-fuse/libefs.a' in text:
            result['verdict'] = 'runtime available; fresh sanitized product phase required'
        else:
            result['verdict'] = 'FAIL unexpected prerequisite result; inspect raw evidence'
        result['probe_sha256'] = {str(p.relative_to(case)): gate.digest(p)
                                  for p in (case / 'reports').glob('probe*') if p.is_file()}
        gate.save(case / 'verdict.json', result)
        results[mode] = result
    # The standard leak gate returns before copying/building without its
    # tool. A present Valgrind requires a separate owned build method.
    case = out / 'leak'
    case.mkdir()
    if shutil.which('valgrind') is None:
        result = gate.run(case, 'standard-gate', ['bash', 'tests/leak_check.sh'], env, 60)
        result['verdict'] = 'NOTRUN tool prerequisite' if result['rc'] == 3 else 'FAIL unexpected result'
    else:
        result = {'verdict': 'Valgrind available; full owned leak build still required'}
    gate.save(case / 'verdict.json', result)
    results['leak'] = result
    gate.save(out / 'results.json', results)


def settings_defaults(out, env):
    env = dict(env)
    env.pop('EFS_TRANSPORT', None)
    # Same catalogue bound; only the erroneous driver override is removed.
    result = gate.run(out, 'test', ['timeout', '-k', '10s', '10s',
                      'python3', 'tests/test_settings_listing.py'], env, 30)
    gate.save(out / 'verdict.json', result)
    if result['rc'] != 0 or 'NOTRUN' in (out / 'test.log').read_text():
        raise RuntimeError('settings-default check did not qualify')


def leak(out, env):
    version = gate.run(out, 'valgrind-version', ['valgrind', '--version'], env, 30)
    if version['rc'] != 0:
        raise RuntimeError('Valgrind prerequisite failed; inspect retained evidence')
    build = Path('/tmp/efs-U3-20261119-leak')
    build.mkdir(exist_ok=False)
    archive = gate.ART / 'source.tar'
    assert gate.digest(archive) == 'f7b5379a8c649d5e00725b6a9b01183349345fb1b000129ff807fcd73195ce69'
    with tarfile.open(archive) as source:
        for member in source.getmembers():
            target = (build / member.name).resolve()
            assert build in target.parents and not member.isdev()
            if member.issym() or member.islnk():
                assert build in (target.parent / member.linkname).resolve().parents
        source.extractall(build)
    script = build / 'tests/leak_check.sh'
    assert gate.digest(script) == gate.digest(gate.SRC / 'tests/leak_check.sh')
    text = script.read_text()
    marker = "default_list() {\ncat <<'EOF'\n"
    assert text.count(marker) == 1
    complete_list = text.split(marker, 1)[1].split('\nEOF\n}', 1)[0] + '\n'
    listing = out / 'complete-default-list.txt'
    listing.write_text(complete_list)
    # Exactly the script's complete default list, no filtering. Prebuilding
    # a fresh archive avoids make clean on a copied populated build tree.
    built = gate.run(out, 'build', ['make', '-C', str(build), '-j6',
                     'EXTRA_DEFS=-march=x86-64-v3 -mtune=generic', 'test-bins'], env, 900)
    if built['rc'] != 0:
        raise RuntimeError('memcheck build failed; no leak coverage')
    gate.save(out / 'identities.json', {'complete_list_sha256': gate.digest(listing),
              'script_sha256': gate.digest(script),
              'binary_sha256': {str(p.relative_to(build)): gate.digest(p)
                                for p in [build / 'libefs.a', build / 'efsd', build / 'efs-fuse']}})
    settings = dict(env, EFS_LEAK_LIST=str(listing), EFS_LEAK_LOGDIR=str(out / 'reports'))
    settings.pop('EFS_LEAK_ONLY', None)
    checked = gate.run(out, 'leak-gate', ['bash', str(script)], settings, 3600)
    gate.save(out / 'verdict.json', checked)
    if checked['rc'] != 0:
        raise RuntimeError('full leak gate failed; preserve all reports')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=['live', 'timings', 'asan', 'tsan',
                                          'prerequisites', 'settings-defaults', 'leak'], required=True)
    args = parser.parse_args()
    assert socket.gethostname().split('.')[0] == 'fcstor010'
    owner = json.loads(gate.LOCK.read_text())
    assert owner['nonce'] == gate.NONCE and owner['source'] == str(gate.SRC)
    assert gate.digest(gate.SRC / 'src/server/raft_host.c') == gate.HOST_HASH
    assert gate.digest(gate.SRC / 'src/meta/meta_apply/pins.c') == gate.PINS_HASH
    out = gate.ART / ('fixed-' + args.phase)
    out.mkdir(exist_ok=False)
    gate.save(out / 'plan-identity.json', {'script_sha256': gate.digest(Path(__file__)),
              'helper_sha256': gate.digest(Path(gate.__file__)), 'production_commit': gate.COMMIT})
    env = dict(os.environ, TMPDIR=str(gate.TEMP), EFS_TRANSPORT='tcp',
               EFS_FUSE_PREFIX=str(gate.TEMP / 'fuse-prefix'), EFS_GIT_ID=gate.COMMIT,
               EFS_GIT_BRANCH='u3-lower-cost-guard', EFS_GIT_DESCRIBE='U3-1ed0943fca35')
    gate.snapshot(out, 'before')
    if args.phase == 'live':
        live(out, env)
    elif args.phase == 'timings':
        timings(out, env)
    elif args.phase == 'prerequisites':
        prerequisites(out, env)
    elif args.phase == 'settings-defaults':
        settings_defaults(out, env)
    elif args.phase == 'leak':
        leak(out, env)
    else:
        sanitizer(out, env, args.phase)
    gate.snapshot(out, 'after')
    (out / 'complete.txt').write_text('completed; inspect individual evidence and limits\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
