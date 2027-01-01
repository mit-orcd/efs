#!/usr/bin/env python3
"""Preview one worker-resumption replay. --stage builds on fcstor003 without starting any host."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
STORAGE = HERE.parent / 'ior-storage'
PROBE = HERE / 'probe' if (HERE / 'probe').is_dir() else HERE
BASE = 'bd78922e2910d8ed92222a2a8098fef2683a5f7a'
SERVERS = ['fcstor007', 'fcstor008', 'fcstor005']
CLIENT = 'fcstor003'
PLANS = {'a01': '', 'a02': '', 'r01': 'base give help', 'r03': 'help warm fair narrow wide',
         'r05': 'base clean cue cueread relay relread roomy',
         'p01': 'prod prod2 cueread base', 'p02': 'prod'}
HARNESS = 'scripts/evidence/ior/ior_scaling.py'
MANIFEST = ['efsd', 'efs-fuse', 'efs-mgmt', 'efs-bench', 'read-phase', HARNESS]


def layout(tag, prefix, variants, mixed):
    name = prefix + '-' + tag
    full = tag.startswith('a')
    root = name + ('-prod-build' if full else '-base-build')
    plan = dict(builds={}, after=None, legs=[], placements={}, writers={}, settings={},
                reps=3, mixed=mixed, name=name, build=root)
    for variant in ([''] if full else variants):
        for tr in ('rdma', 'tcp'):
            leg = f'128-{tr}-alt857' + ('-' + variant if variant else '') + ('-ib' if tr == 'tcp' else '')
            plan['legs'].append(leg)
            if variant:
                plan['builds'][leg] = f'{name}-{variant}-build'
            plan['placements'][leg] = dict.fromkeys(SERVERS, 9)
            plan['writers'][leg] = {}
    if tag in ('p01', 'p02'):
        reused = {'prod': 'a01-prod', 'prod2': 'a02-prod', 'base': 'r05-base', 'cueread': 'r05-cueread'}
        for leg in plan['legs']:
            plan['builds'][leg] = f"{prefix}-{reused[leg.split('-')[3]]}-build"
        plan['build'] = plan['builds'][plan['legs'][0]]
    return plan


def patches(variant):
    if variant in ('prod', 'base'):
        return []
    root = HERE / 'experiments'
    names = (root / (variant + '.series')).read_text().splitlines()
    if not names or not all(re.fullmatch(r'[a-zA-Z0-9_-][\w.-]*\.patch', s) for s in names):
        raise ValueError(f'invalid series for {variant}')
    return [root / s for s in names]


def build(directory, archive, rev, variant, extra_tests):
    directory.mkdir(mode=0o700)
    diag = variant != 'prod'
    make = ['make', '-j3'] + (['EFS_PUT_PHASE_DIAGNOSTICS=1'] if diag else [])
    env = dict(os.environ, EFS_GIT_BRANCH='astra/ior-write-path-20261231', EFS_GIT_ID=rev[:12],
               EFS_GIT_DESCRIBE=rev[:12], EFS_FUSE_PREFIX=str(Path.home()/'efs/libfuse/3.18.3'),
               TMPDIR=str(directory.resolve()))
    with (directory/'build.log').open('x') as log:
        def run(*cmd, **opts):
            sp.run(cmd, cwd=directory, env=env, check=True, stdout=log, stderr=sp.STDOUT, **opts)
        print('Source', rev, file=log, flush=True)
        run('tar', '-xf', archive)
        for patch in patches(variant):
            run('sha256sum', patch)
            with patch.open('rb') as stream:
                run('patch', '-p1', '--batch', '--fuzz=0', stdin=stream)
        run('cc', '-O2', '-std=gnu11', '-Isrc/client', 'scripts/soak/put_phase_read.c', '-o', 'read-phase')
        run('timeout', '450', *make, 'libefs.a')
        tests = [] if variant in ('base', 'prod') else ['test_put_pool_budget']
        if variant in ('give', 'help', 'fair', 'wide', 'roomy', 'extra'):
            tests.append('test_k171_ticket_wait')
        if variant in ('give', 'help'):
            tests += ['test_k531_superseded_puts', 'test_stage3_h_correlation']
        if variant in ('clean','cueread','relread'):
            tests += ['test_k401_prefetch', 'test_get_pool_budget', 'test_get_pool_startup', 'test_k559_read_retry', 'test_rdcache_steal']
        for test in dict.fromkeys(tests + extra_tests):
            run('timeout', '180', sys.executable, '-B', 'tests/'+test+'.py')
            if 'NOTRUN' in (directory/'build.log').read_text(errors='replace'):
                raise RuntimeError(test + ' reported NOTRUN')
        # The driver saves these build inputs next to the event log.
        plain = b'# Uninstrumented production build\n'
        (directory/'instrument.py').write_bytes(plain)
        (directory/'probe.py').write_bytes((PROBE/'resume.py').read_bytes() if diag else plain)
        digest = sp.check_output(['sha256sum', 'src/client/write.c', 'src/client/read.c',
                                  'src/client/put_ticket_owner.c'], cwd=directory)
        (directory/'expected.sha256').write_bytes(digest)
        if diag:
            run('sha256sum', PROBE/'resume.py')
            run(sys.executable, '-B', PROBE/'resume.py')
        run('sha256sum', 'include/efs/common.h', 'src/client/client_internal.h', 'src/client/write.c',
            'src/client/read.c', 'src/client/put_ticket_owner.c')
        run('timeout', '540', *make, *MANIFEST[:4])
        run('./efs-bench', '--meta-fill', 'check')
        digest = sp.check_output(['sha256sum', *MANIFEST], cwd=directory)
        (directory/'binary.sha256').write_bytes(digest)
        run('sha256sum', '-c', 'binary.sha256')
    (directory/'build.exit').write_text('0\n')


def preflight():
    host = socket.gethostname().split('.')[0].split('-')[0]
    mount = Path('/tmp/efs/mounts/astra2-f3')
    scratch = Path.home()/'orcd/scratch/efs'
    if (not __debug__ or host != CLIENT or Path.home() != Path('/home/erbmi1') or not os.geteuid()
            or not scratch.samefile(Path.cwd()) or any(k.startswith('EFS_') for k in os.environ)):
        raise RuntimeError('use fcstor003 scratch as erbmi1, assertions on, no EFS_* overrides')
    if (mount.resolve() != mount or not mount.is_dir() or mount.is_mount() or
            mount.stat().st_uid != os.getuid() or not os.access(mount, os.W_OK) or any(mount.iterdir())):
        raise RuntimeError(f'unsafe mount point {mount}')
    if '4: ACTIVE' not in Path('/sys/class/infiniband/mlx5_2/ports/1/state').read_text():
        raise RuntimeError('mlx5_2 is not active')
    return scratch


def checkpoint(folder):
    plan = json.loads((folder/'options.json').read_text())
    assert folder.name == plan['name']
    for h in [*SERVERS, CLIENT]:
        assert (folder/h/'run.exit').read_text().strip() == '0', h
        assert (folder/(h+'.steps')).read_text().splitlines()[-1] == 'done', h
    events = [json.loads(line) for line in (folder/CLIENT/'events.jsonl').read_text().splitlines()]
    assert [e['completed'] for e in events if 'completed' in e] == plan['legs']
    assert not any('failure' in e or 'invalid' in e or e.get('rc') or e.get('detached') is False
                   for e in events)
    for leg in plan['legs']:
        for h in SERVERS:
            d = folder/h/leg
            assert (d/'member.exit').read_text().strip() == '0', d
            with (d/'member.log').open('rb') as f:
                f.seek(max(0, os.fstat(f.fileno()).st_size-16384))
                assert b'shutdown: outcome=orderly rc=0' in f.read(), d
        rows = [e for e in events if e['tag'] == leg]
        assert sum(bool(e.get('success')) for e in rows) == plan['reps'], leg
        assert sum('mixed_ok' in e for e in rows) == plan['mixed'], leg
        assert sum('verify' in e for e in rows) == plan['reps'] * (1 if plan['builds'] else 2), leg
    print('Checkpoint passed', folder)


def stage(plan, rev, repo, variants, tests):
    scratch = preflight()
    os.umask(0o077)
    dest = scratch / plan['name']
    dest.mkdir(mode=0o700)
    paired = dest.name.endswith(('-p01', '-p02'))
    if paired:
        for name in dict.fromkeys(plan['builds'].values()):
            source = scratch / name
            if (source/'build.exit').read_text().strip() != '0':
                raise RuntimeError('replay a01, a02 and r05 with this prefix first')
            sp.run(['sha256sum', '-c', 'binary.sha256'], cwd=source, check=True)
    else:
        archive = dest / 'source.tar'
        sp.run(['git', '-C', repo, 'archive', '-o', archive, rev, 'Makefile', 'deps', 'src', 'include',
                'scripts', 'tests'], check=True)
        with archive.open('rb') as src:
            if sp.check_output(['git', 'get-tar-commit-id'], stdin=src, text=True).strip() != rev:
                raise RuntimeError('archive revision mismatch')
        (dest/'source.sha256').write_bytes(sp.check_output(['sha256sum', archive.name], cwd=dest))
        for v in dict.fromkeys(['base', *variants] if variants else ['prod']):
            sp.run(['sha256sum', '-c', 'source.sha256'], cwd=dest, check=True)
            build(scratch / (dest.name+'-'+v+'-build'), archive, rev, v, tests)
    for h in [*SERVERS, CLIENT]:
        (dest/h).mkdir(mode=0o700)
        (dest/(h+'.steps')).touch(exist_ok=False)
    for source in [STORAGE/'config.py', STORAGE/'device.py', HERE/'server.py',
                   HERE.parent/'ior-rpc-split/mixed.py']:
        shutil.copyfile(source, dest/source.name)
    driver = STORAGE/'driver.py' if variants else HERE/'full_driver.py'
    shutil.copyfile(HERE/'pair_driver.py' if paired else driver, dest/'driver.py')
    (dest/'options.json').write_text(json.dumps(plan, indent=2)+'\n')
    (dest/'settings.py').write_text(''.join(f'{k}={v!r}\n' for k, v in plan.items()))
    print('Staged', dest)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('tag', choices=PLANS)
    p.add_argument('prefix', help='fresh prefix beginning astra2-f3-')
    p.add_argument('--rev', help='full Git commit, required for a02')
    p.add_argument('--variant', action='append', help='diagnostic variant in launch order, repeatable')
    p.add_argument('--mixed', type=int, choices=(1, 2, 3))
    p.add_argument('--test', action='append', default=[], help='extra focused test, omit .py')
    p.add_argument('--repo', type=Path, default=HERE.parents[3])
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--stage', action='store_true')
    mode.add_argument('--check', action='store_true', help='check a finished replay on fcstor003')
    a = p.parse_args()
    if not re.fullmatch('astra2-f3-[a-z0-9-]{1,16}', a.prefix):
        p.error('invalid prefix')
    if a.check:
        return checkpoint(preflight() / (a.prefix+'-'+a.tag))
    rev = a.rev or (BASE if a.tag != 'a02' else '')
    variants = a.variant or PLANS[a.tag].split()
    mixed = a.mixed or (1 if a.tag in ('a01', 'a02', 'r01') else 3)
    if not re.fullmatch('[0-9a-f]{40}', rev):
        p.error('expected full revision')
    if (a.tag.startswith('a') and (variants or mixed != 1)) or (a.tag.startswith('r') and not variants):
        p.error('production needs one mixed run and no variant, diagnostics need variants')
    if a.tag in ('p01', 'p02') and (a.variant or a.rev or a.test or mixed != 3):
        p.error('paired checks reuse existing binaries and a fixed order')
    if len(set(variants)) != len(variants) or any(not re.fullmatch('[a-z0-9]{1,16}', v)
                                                  or (a.tag not in ('p01', 'p02') and v in ('prod', 'prod2')) for v in variants):
        p.error('expected distinct diagnostic names')
    if any(not re.fullmatch('test_[a-zA-Z0-9_]+', t) for t in a.test):
        p.error('invalid test name')
    plan = layout(a.tag, a.prefix, variants, mixed)
    print(json.dumps(dict(revision=rev if a.tag not in ('p01', 'p02') else 'reused', **plan), indent=2))
    if a.stage:
        stage(plan, rev, a.repo.resolve(), variants, a.test)


if __name__ == '__main__':
    main()
