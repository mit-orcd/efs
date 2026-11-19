#!/usr/bin/env python3
"""Fixed U3 fcstor010 plan. No arbitrary commands, shell evaluation or foreign paths.

Only --describe runs locally. Remote phases require the U3 reservation and
exact archived source. Inputs, exits, variants and restored source are retained.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time

SRC = Path('/tmp/efs-U3-20261119-src')
ART = Path('/home/erbmi1/efs-artifacts/U3-20261119')
TEMP = Path('/tmp/efs-U3-20261119-tmp')
LOCK = Path('/tmp/efs-five-tasks-20261119-fcstor010.lock/owner.json')
COMMIT = '1ed0943fca3504056172ebc9fb0f1f2b33c5c2ef'
PINS_HASH = '31030c47e00b15760a4a695e5921d4f4bebb979b445cdac35a3e9f00e5c109e4'
HOST_HASH = '8aea6348678ed19aa223195f5735dca195ad9eb83ed034560f31b27a663d6741'
NONCE = 'U3-fcstor010-20261119-1ed0943fca35'
TEST = ['timeout', '90s', 'python3', 'tests/test_k126_rename_guard.py']


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def run(out, name, command, env, limit=600):
    started = time.monotonic()
    # GNU timeout bounds descendants of builds/gates too; the regression's
    # existing explicit 90s timeout stays unchanged.
    command = command if command[0] == 'timeout' else ['timeout', '-k', '10s', '%ds' % limit] + command
    save(out / (name + '-command.json'), command)
    try:
        with (out / (name + '.log')).open('xb') as log:
            p = subprocess.run(command, cwd=SRC, env=env, stdout=log,
                               stderr=subprocess.STDOUT, timeout=limit + 15)
        result = {'command': command, 'rc': p.returncode,
                  'elapsed_s': time.monotonic() - started}
    except subprocess.TimeoutExpired:
        result = {'command': command, 'rc': None, 'verdict': 'INCONCLUSIVE timeout',
                  'elapsed_s': time.monotonic() - started}
    save(out / (name + '-result.json'), result)
    return result


def snapshot(out, label):
    conflicts = []
    for root in [Path('/tmp'), Path('/tmp/efs')]:
        if not root.is_dir():
            continue
        for entry in root.iterdir():
            name = entry.name.lower()
            if entry == LOCK.parent:
                continue
            if any(x in name for x in ['efs-five', 'efs-six', 'investigation', 'reservation', 'efs-merge']) or (name.startswith('efs') and 'lock' in name):
                conflicts.append(str(entry))
    save(out / (label + '-reservations.json'), conflicts)
    if conflicts:
        raise RuntimeError('another reservation exists; inspect without changing it')
    for name, cmd in [('processes', ['ps', '-eo', 'user,pid,ppid,etime,args']),
                      ('mounts', ['findmnt', '-rn']), ('ports', ['ss', '-lntup']),
                      ('load', ['cat', '/proc/loadavg'])]:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (out / (label + '-' + name + '.log')).write_bytes(p.stdout)
        if p.returncode:
            raise RuntimeError('inventory failed: ' + name)
    ports = (out / (label + '-ports.log')).read_text()
    if re.search(r':(?:1743[2-5]|2743[23])\b', ports):
        raise RuntimeError('protected listener exists; do not use this host')
    text = (out / (label + '-processes.log')).read_text()
    # Any leftover or foreign EFS process or test/build is a reason to stop,
    # never permission to kill it. Status snapshots remain available.
    for line in text.splitlines()[1:]:
        fields = line.split(None, 4)
        if len(fields) < 5:
            continue
        args = fields[4]
        exe = Path(args.split()[0]).name
        if exe in ('efsd', 'efs-fuse', 'efs-bench', 'gcc', 'cc1', 'cc1plus', 'make'):
            raise RuntimeError('host not available: ' + line)
        if 'make_test_summary.sh' in args or 'sanitizer_check.sh' in args:
            raise RuntimeError('another gate is active: ' + line)
    mounts = (out / (label + '-mounts.log')).read_text()
    if any('fuse.efs' in line or str(SRC) in line for line in mounts.splitlines()):
        raise RuntimeError('EFS mount exists; inspect ownership before proceeding')


def state_verdict(out, result):
    text = (out / 'test.log').read_text(errors='replace')
    if result['rc'] == 0 and text.count('RESULT B: source and newer target intact') == 8 and 'NOTRUN' not in text:
        return 'PASS'
    if result['rc'] == 1 and 'all callers failed; all later overwrites fsynced' in text:
        if "FileNotFoundError:" in text and '/source\'' in text:
            return 'STATE_FAILURE source name removed'
        if 'failed rename moved source' in text or 'late rename destroyed acknowledged bytes' in text:
            return 'STATE_FAILURE protected data changed'
    return 'INCONCLUSIVE (not a state-based kill)'


def rename_variant(original, name):
    text = original.decode()
    start = text.index('void server_raft_host_rename_at(')
    end = text.index('\n}\n', start) + 3
    body = text[start:end]
    if name == 'plain-decision':
        old = 'host_txn_commit_ex(h, &t, &parts, coord, &hint, gd, gn)'
        new = 'host_txn_commit(h, &t, &parts, coord, &hint)'
    elif name == 'omit-foreign-pins':
        old, new = 'rc = host_ug_pin(h, &ug, &hint);', 'rc = EFS_OK;'
    else:
        raise ValueError(name)
    assert body.count(old) == 1
    return (text[:start] + body.replace(old, new, 1) + text[end:]).encode()


def test_run(out, env):
    result = run(out, 'test', TEST, env, 100)
    result['verdict'] = state_verdict(out, result)
    result['source_commit'] = COMMIT
    result['sha256'] = {p: digest(SRC / p) for p in
                        ['src/server/raft_host.c', 'src/meta/meta_apply/pins.c',
                         'tests/faults/efsd', 'efs-fuse', 'tests/test_k126_rename_guard.py']}
    save(out / 'verdict.json', result)
    return result


def mutants(out, env):
    paths = {'host': SRC / 'src/server/raft_host.c',
             'pins': SRC / 'src/meta/meta_apply/pins.c'}
    originals = {name: path.read_bytes() for name, path in paths.items()}
    assert hashlib.sha256(originals['host']).hexdigest() == HOST_HASH
    results = []
    for name in ['plain-decision', 'omit-foreign-pins', 'skip-decision-compare']:
        case = out / name
        case.mkdir()
        snapshot(case, 'before')
        for key, data in originals.items():
            (case / (key + '-original.c')).write_bytes(data)
        if name == 'skip-decision-compare':
            target = paths['pins']
            text = originals['pins'].decode()
            old = '    rc = efs_meta_pin_compare(kv, ino, &g->cmp);'
            assert text.count(old) == 1
            changed = text.replace(old, '    rc = EFS_OK;', 1).encode()
        else:
            target = paths['host']
            changed = rename_variant(originals['host'], name)
        (case / 'variant.c').write_bytes(changed)
        save(case / 'variant-identity.json', {'target': str(target), 'sha256': hashlib.sha256(changed).hexdigest()})
        try:
            target.write_bytes(changed)
            build = run(case, 'build', ['make', '-j6', 'tests/faults/efsd'], env)
            if build['rc'] != 0:
                raise RuntimeError('build failure is INCONCLUSIVE, never a kill')
            verdict = test_run(case, env)
            results.append({'name': name, **verdict})
        finally:
            for key, path in paths.items():
                path.write_bytes(originals[key])
            for key, path in paths.items():
                assert path.read_bytes() == originals[key]
            restored = run(case, 'restore-build', ['make', '-j6', 'tests/faults/efsd'], env)
            save(case / 'restored.json', {'build_rc': restored['rc'],
                 'host_sha256': digest(paths['host']), 'pins_sha256': digest(paths['pins']),
                 'binary_sha256': digest(SRC / 'tests/faults/efsd')})
            if restored['rc'] != 0:
                raise RuntimeError('restoration build failed; inspect before further work')
        snapshot(case, 'after')
        if not results[-1]['verdict'].startswith('STATE_FAILURE'):
            raise RuntimeError('mutant survived or is inconclusive; do not call it killed')
    save(out / 'results.json', results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--describe', action='store_true')
    parser.add_argument('--phase', choices=['mutants', 'full-test'])
    args = parser.parse_args()
    if args.describe:
        print(json.dumps({'host': 'fcstor010', 'source': str(SRC), 'evidence': str(ART),
                          'phases': ['mutants', 'full-test'], 'test_command': TEST,
                          'no_shell_evaluation': True, 'no_foreign_process_cleanup': True}, indent=2))
        return 0
    assert args.phase and socket.gethostname().split('.')[0] == 'fcstor010'
    owner = json.loads(LOCK.read_text())
    assert owner['nonce'] == NONCE and owner['source'] == str(SRC)
    assert digest(SRC / 'src/server/raft_host.c') == HOST_HASH
    assert digest(SRC / 'src/meta/meta_apply/pins.c') == PINS_HASH
    out = ART / ('fixed-' + args.phase)
    out.mkdir(exist_ok=False)
    save(out / 'plan-identity.json', {'script_sha256': digest(Path(__file__)), 'source_commit': COMMIT})
    env = dict(os.environ, TMPDIR=str(TEMP), EFS_TRANSPORT='tcp',
               EFS_FUSE_PREFIX=str(TEMP / 'fuse-prefix'), EFS_GIT_ID=COMMIT,
               EFS_GIT_BRANCH='u3-lower-cost-guard', EFS_GIT_DESCRIBE='U3-1ed0943fca35')
    snapshot(out, 'before')
    if args.phase == 'mutants':
        mutants(out, env)
    else:
        r = run(out, 'make-test', ['make', '-j6', 'test'], env, 1200)
        if r['rc'] != 0:
            raise RuntimeError('full make test failed; evidence retained')
    snapshot(out, 'after')
    (out / 'complete.txt').write_text('completed; inspect structured results and NOTRUN limits\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
