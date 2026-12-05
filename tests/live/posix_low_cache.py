#!/usr/bin/env python3
"""Alpha 1.0 low-cache POSIX gate on four fresh, owned TCP clusters."""
import argparse
import collections
from contextlib import suppress
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k

MIB = 1 << 20
KEYS = ('EFS_CLIENT_META_MB', 'EFS_DCACHE_BYTES', 'EFS_DCACHE_HARD_BYTES',
        'EFS_DCACHE_DRAIN_BYTES', 'EFS_DCACHE_READ_BYTES')
DEFAULT = dict(zip(KEYS, (256, 128 * MIB, 256 * MIB, 64 * MIB, 64 * MIB)))
META_LOW = {KEYS[0]: 16}
DATA_LOW = dict(zip(KEYS[1:], (MIB, 32 * MIB, 32 * MIB, 32 * MIB)))
PROFILES = {'default': {}, 'metadata-low': META_LOW, 'buffers-low': DATA_LOW,
            'combined-low': dict(META_LOW, **DATA_LOW)}
COUNTS = {'basic-a': 224, 'basic-b': 224, 'peer': 72, 'prepare': 27, 'verify': 27,
          'identity': 29, 'root': 62}
MOUNTS = ('fixture-hot', 'fixture-peer', 'fixture-rewrite', 'fixture-cold', 'main-a0', 'main-b0', 'main-a1', 'main-b1',
          'identity', 'persistence-prepare', 'persistence-verify', 'root-first', 'root-peer', 'root-cold')
STATUSES = {'PASS', 'FAIL', 'SKIP', 'NOTRUN'}
RANK = {'PASS': 0, 'NOTRUN': 1, 'INCOMPLETE': 2, 'FAIL': 3}


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def hash_file(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(MIB), b''):
            h.update(block)
    return h.hexdigest()


def settings(text):
    lines = [line.split('\t') for line in text.splitlines() if not line.startswith('#')]
    values = {}
    for fields in lines:
        if fields[0] in KEYS:
            if len(fields) != 5 or fields[0] in values:
                raise ValueError(f'invalid effective setting: {fields}')
            values[fields[0]] = int(fields[1])
    if values.keys() != DEFAULT.keys():
        raise ValueError('effective cache settings missing')
    return values


def pressure(text, expected):
    total = sum(expected[key] for key in KEYS[2:])
    stamp = r'^(?:\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z )?'
    rows = re.findall(stamp + r'stage-evict: pass cand=\d+ evicted=(\d+)', text, re.M)
    tabs = re.findall(stamp + r'stage-evict: tabs .*? dropped=(\d+)', text, re.M)
    buf = re.findall(stamp + r'dcache-pressure .*?\blimit=(\d+) .*?'
                     r'\bfailed=(body|high-water|metadata)[ \t]*$', text, re.M)
    return {'rows_evicted': sum(map(int, rows)), 'tabs_dropped': sum(map(int, tabs)),
            'body_pressure': sum(int(limit) == total and kind != 'metadata' for limit, kind in buf),
            'other_pressure': sum(int(limit) != total or kind == 'metadata' for limit, kind in buf)}


def suite_rows(path, expected):
    if path.suffix == '.json':
        receipt = json.loads(path.read_text())
        complete = receipt.get('complete') is True
        rows = receipt['rows']
    else:
        lines = path.read_text().splitlines()
        complete = lines[-1:] == ['# complete']
        rows = list(csv.DictReader((line for line in lines if line and not line.startswith('#')),
                                   delimiter='\t'))
    names = [row.get('test', row.get('case')) for row in rows]
    counts = collections.Counter(row['result'] for row in rows)
    if (not complete or len(names) != expected or None in names or len(set(names)) != expected
            or counts.keys() - STATUSES):
        raise ValueError(f'incomplete or invalid suite receipt: {path}')
    return dict(counts)


def verdict(profile, report):
    reasons = []
    if any(result.get('FAIL', 0) for result in report['suites'].values()):
        reasons.append(('FAIL', 'one or more stock cases failed'))
    if report['failed_steps']:
        reasons.append(('FAIL', 'one or more fixture or runner steps failed'))
    if report['closure'] is not True:
        reasons.append(('FAIL', 'owned run did not close cleanly'))
    observed = report['mount_settings']
    caps = dict(DEFAULT, **PROFILES[profile])
    for name in MOUNTS:
        before = observed.get(name + '-before', {})
        after = observed.get(name + '-after', {})
        if (before != after or before.get('values') != caps or
                not before.get('pid') or not before.get('start_ticks')):
            reasons.append(('INCOMPLETE', f'unverified settings or process incarnation: {name}'))
    if report['bad_settings']:
        reasons.append(('INCOMPLETE', 'effective settings missing or differ from the requested profile'))
    if report['suites'].keys() != COUNTS.keys():
        reasons.append(('INCOMPLETE', 'full suite inventory missing'))
    if any(result.get('SKIP', 0) or result.get('NOTRUN', 0) for result in report['suites'].values()):
        reasons.append(('INCOMPLETE', 'suite has unqualified cases'))
    if report['background_failed']:
        reasons.append(('FAIL', 'a background transaction failed'))
    if not report['background_complete']:
        reasons.append(('INCOMPLETE', 'background completion or work not demonstrated'))
    proof = report['pressure']
    if profile != 'default':
        identity = observed.get('fixture-hot-before', {})
        capture = report.get('pressure_source', {})
        if (capture.get('pid') != identity.get('pid') or
                capture.get('start_ticks') != identity.get('start_ticks') or
                capture.get('end', 0) <= capture.get('start', 0)):
            reasons.append(('INCOMPLETE', 'pressure sample is not joined to the writer lifetime'))
    if profile in ('metadata-low', 'combined-low') and not (
            proof.get('rows_evicted', 0) or proof.get('tabs_dropped', 0)):
        reasons.append(('INCOMPLETE', 'no observed metadata eviction'))
    if profile in ('buffers-low', 'combined-low') and not proof.get('body_pressure', 0):
        reasons.append(('INCOMPLETE', 'no observed body admission pressure or high-water drain'))
    return max((level for level, _ in reasons), key=RANK.get, default='PASS'), reasons


def start_ticks(pid, procfs=Path('/proc')):
    try:
        stat = (procfs / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()
        return None if stat[0] == 'Z' else int(stat[19])
    except (OSError, IndexError, ValueError):
        return None


def remaining_resources(work, procfs=Path('/proc')):
    prefix = str(work) + '/'
    mounts = sorted(line.split()[1] for line in (procfs / 'mounts').read_text().splitlines()
                    if line.split()[1].startswith(prefix))
    children = []
    for proc in procfs.iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            argv = (proc / 'cmdline').read_bytes().decode(errors='replace').split(chr(0))
        except OSError:
            continue
        if any(arg.startswith(prefix) for arg in argv) and start_ticks(int(proc.name), procfs) is not None:
            children.append(int(proc.name))
    return mounts, sorted(children)


class Round:
    def __init__(self, profile, work, out, uid):
        self.profile, self.work, self.out, self.uid = profile, work, out, uid
        self.out.mkdir()
        self.work.mkdir()
        (self.work / 'scratch').mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(('EFS_', 'POSIX_', 'LD_'))}
        self.env.update(EFS_TRANSPORT='tcp', TMPDIR=str(self.work / 'scratch'))
        self.client_env = dict(self.env, EFS_STAGE_DBG='1', EFS_BUF_BUDGET_TRACE='1',
                               **{key: str(value) for key, value in PROFILES[profile].items()})
        self.expected = dict(DEFAULT, **PROFILES[profile])
        self.cluster = k.Cluster(work, 'cluster', (1, 2, 3), self.env)
        self.owned, self.jobs = [], []
        self.report = dict(profile=profile, expected_settings=self.expected, suites={},
                           mount_settings={}, bad_settings=[], failed_steps=[], pressure={},
                           background_complete=False, background_failed=False, closure=False)

    def own(self, proc, role):
        self.owned.append((proc, start_ticks(proc.pid), role))

    def mount(self, node, name, *, path_name=None):
        mount = k.Mount(self.cluster, node, name, self.client_env, path_name=path_name,
                        options=('-o', 'allow_other,nosuid,nodev'))
        self.own(mount.p, name)
        # Force initialization of lazy body/reclaim accounting before reading effective values.
        warm = mount.path / ('.low-cache-warm-' + name)
        with warm.open('xb') as stream:
            stream.write(b'cache setting probe')
            stream.flush()
            os.fsync(stream.fileno())
        warm.unlink()
        self.check_settings(mount, 'before')
        return mount

    def check_settings(self, mount, phase):
        label = f'{mount.logp.stem}-{phase}'
        try:
            receipt = subprocess.run([str(ROOT / 'efs-mgmt'), 'settings', '--mount', str(mount.path)],
                                     env=self.env, capture_output=True, text=True, timeout=30)
            (self.out / f'{label}.settings').write_text(receipt.stdout + receipt.stderr)
            if receipt.returncode:
                raise ValueError(f'settings exit {receipt.returncode}')
            values = settings(receipt.stdout)
            expected_ticks = next(ticks for proc, ticks, _ in self.owned if proc is mount.p)
            if expected_ticks is None or start_ticks(mount.p.pid) != expected_ticks:
                raise ValueError('settings read is not joined to the owned mount process')
            mounts = [line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines()
                      if line.split()[4] == str(mount.path)]
            if len(mounts) != 1:
                raise ValueError('owned mount has no unique mountinfo identity')
            info = mounts[0]
            separator = info.index('-')
            options = set(info[5].split(',')) | set(info[separator + 3].split(','))
            if not {'allow_other', 'nosuid', 'nodev', 'user_id=0'} <= options:
                raise ValueError(f'unexpected mount options: {sorted(options)}')
            self.report['mount_settings'][label] = dict(pid=mount.p.pid, start_ticks=expected_ticks,
                                                        mountinfo=info, values=values)
            if values != self.expected:
                raise ValueError(f'expected {self.expected}, observed {values}')
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            self.report['bad_settings'].append(f'{label}: {exc}')

    def stop_mount(self, mount):
        self.check_settings(mount, 'after')
        mount.close()
        if mount.p.returncode or mount.mounted():
            raise RuntimeError(f'unclean stop for {mount.path}')

    def launch(self, name, args, *, unprivileged=False):
        cmd = [sys.executable, *map(str, args)]
        actor_env = dict(self.env)
        as_user = {}
        if unprivileged:
            as_user = dict(user=self.uid.pw_uid, group=self.uid.pw_gid, extra_groups=[])
            actor_env.update(HOME=self.uid.pw_dir, USER=self.uid.pw_name)
        path = self.out / f'{name}.log'
        with path.open('x') as log:
            proc = subprocess.Popen(cmd, cwd=ROOT, env=actor_env, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True, **as_user)
        self.jobs.append(proc)
        self.own(proc, name)
        save(self.out / f'{name}.launch.json', dict(argv=cmd, pid=proc.pid, start_ticks=start_ticks(proc.pid),
                                                  uid=self.uid.pw_uid if unprivileged else 0))
        return proc, time.monotonic()

    @staticmethod
    def stop_job(proc):
        if proc.poll() is not None:
            return
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)

    def collect(self, name, job, *, limit=1200, expected=(0,)):
        proc, start = job
        try:
            rc = proc.wait(timeout=max(0, start + limit - time.monotonic()))
        except subprocess.TimeoutExpired:
            self.stop_job(proc)
            self.report['failed_steps'].append(f'{name}: outer {limit}s timeout')
            return
        if rc not in expected:
            self.report['failed_steps'].append(f'{name}: exit {rc}')

    def step(self, name, args, *, unprivileged=False, expected=(0,)):
        self.collect(name, self.launch(name, args, unprivileged=unprivileged), expected=expected)

    def fixture(self):
        hot = self.mount(1, 'fixture-hot')
        peer = self.mount(2, 'fixture-peer')
        fixture = ROOT / 'tests/live/posix_cache_fixture.py'
        start = hot.logp.stat().st_size
        self.step('fixture-setup', [fixture, 'setup', hot.path, peer.path])
        end = hot.logp.stat().st_size
        ticks = next(ticks for proc, ticks, _ in self.owned if proc is hot.p)
        if ticks is not None and start_ticks(hot.p.pid) == ticks:
            self.report['pressure_source'] = dict(log=hot.logp.name, pid=hot.p.pid,
                                                 start_ticks=ticks, start=start, end=end)
            with hot.logp.open('rb') as log:
                log.seek(start)
                sample = log.read(end - start).decode(errors='replace')
            (self.out / 'fixture-pressure.log').write_text(sample)
            self.report['pressure'] = pressure(sample, self.expected)
        self.stop_mount(hot)
        writer = self.mount(1, 'fixture-rewrite')
        self.step('fixture-mutations', [fixture, 'mutate', writer.path, peer.path])
        self.stop_mount(writer)
        self.stop_mount(peer)
        cold = self.mount(3, 'fixture-cold')
        self.step('fixture-cold-bytes', [fixture, 'verify', cold.path, cold.path])
        self.stop_mount(cold)

    def protected_output(self, name):
        target = self.out / 'basic-worker'
        if not target.exists():
            target.mkdir()
            os.chown(target, self.uid.pw_uid, self.uid.pw_gid)
        return target / name

    def suites(self):
        paths = {}
        tests = ROOT / 'tests/posix'
        a0 = self.mount(1, 'main-a0')
        b0 = self.mount(2, 'main-b0')
        a1 = self.mount(2, 'main-a1')
        b1 = self.mount(1, 'main-b1')
        stock_dir = 'stock-posix'
        provision = a0.path / stock_dir
        provision.mkdir(mode=0o750)
        os.chown(provision, self.uid.pw_uid, self.uid.pw_gid)
        start = time.time()
        bg = []
        payload = ROOT / 'scripts/soak/workload.py'
        for n, left, right in ((0, a0, b0), (1, a1, b1)):
            directory = self.protected_output(f'background-{n}')
            directory.mkdir()
            os.chown(directory, self.uid.pw_uid, self.uid.pw_gid)
            save(directory / 'lease.json', {'valid_until': start + 1500, 'allow_write': True})
            bg.append((directory, self.launch(f'background-{n}',
                      [payload, 'run', left.path / stock_dir, right.path / stock_dir, f'background-{n}',
                       directory / 'result', start, 1200], unprivileged=True)))
        basics = []
        for label, mount in (('basic-a', a0), ('basic-b', a1)):
            paths[label] = self.protected_output(f'{label}.tsv')
            basics.append((label, self.launch(label, [tests / 'posix_suite.py', mount.path / stock_dir,
                           '--suite', 'all', '--jobs', '1', '--timeout-s', '15', '--keep',
                           '--tag', label, '--results', paths[label]], unprivileged=True)))
        root = self.mount(3, 'identity')
        helper = self.out / 'identity-probe'
        subprocess.run(['cc', '-O2', str(tests / 'identity_probe.c'), '-o', str(helper)],
                       check=True, env=self.env, timeout=60)
        paths['identity'] = self.out / 'identity.json'
        identity = self.launch('identity', [tests / 'posix_identity.py', root.path, helper,
                               '--results', paths['identity'], '--tag', 'identity'])
        paths['peer'] = self.protected_output('peer.tsv')
        self.step('peer', [tests / 'posix_2client.py', '--local', a0.path / stock_dir, b0.path / stock_dir,
                           '--parent', 'low-cache-peer', '--keep', '--results', paths['peer']],
                  unprivileged=True, expected=(0, 1))
        for phase in ('prepare', 'verify'):
            # The stock symlink oracle stores the absolute mount path on prepare.
            # Keep it stable while preserving separate logs and effective-setting receipts.
            mounted = self.mount(1, 'persistence-' + phase, path_name='persistence')
            paths[phase] = self.protected_output(f'{phase}.tsv')
            self.step(phase, [tests / 'posix_persist.py', mounted.path / stock_dir, '--phase', phase,
                              '--timeout-s', '60', '--tag', 'persistence', '--keep',
                              '--results', paths[phase]], unprivileged=True, expected=(0, 1))
            self.stop_mount(mounted)
            if phase == 'prepare':
                mounted.path.rmdir()
        for label, job in basics:
            self.collect(label, job, expected=(0, 1))
        self.collect('identity', identity, expected=(0, 1))
        self.stop_mount(root)
        for directory, _ in bg:
            (directory / 'drain.request').touch()
        for directory, job in bg:
            self.collect(directory.name, job, limit=1500)
        states = [json.loads((directory / 'result/status.json').read_text()) for directory, _ in bg]
        self.report['background'] = states
        self.report['background_failed'] = any(state['stats'].get('fail', 0) for state in states)
        self.report['background_complete'] = all(
            state['status'].startswith(('STOPPED', 'COMPLETE')) and state['stats'].get('transactions', 0)
            for state in states)
        for mount in (a0, b0, a1, b1):
            self.stop_mount(mount)
        first = self.mount(1, 'root-first')
        other = self.mount(2, 'root-peer')
        root_out = self.out / 'root'
        root_cmd = [tests / 'posix_root.py']
        self.step('root-initial', [*root_cmd, first.path, helper, '--tag', 'root', '--evidence',
                                   root_out, '--peer', other.path], expected=(0, 1))
        self.stop_mount(first)
        cold = self.mount(1, 'root-cold')
        self.step('root-cold', [*root_cmd, cold.path, helper, '--tag', 'root', '--evidence',
                                root_out, '--after-remount'], expected=(0, 1))
        self.stop_mount(cold)
        self.stop_mount(other)
        paths['root'] = root_out / 'results.json'
        for label, path in paths.items():
            try:
                self.report['suites'][label] = suite_rows(path, COUNTS[label])
            except (OSError, ValueError, KeyError) as exc:
                self.report.setdefault('receipt_errors', []).append(str(exc))
                # An unfinished suite cannot pass. Preserve any genuine FAIL rows it did emit.
                if path.is_file():
                    try:
                        if path.suffix == '.json':
                            failed = any(r.get('result') == 'FAIL' for r in json.loads(path.read_text())['rows'])
                        else:
                            failed = any(line.split('\t')[1:2] == ['FAIL']
                                         for line in path.read_text().splitlines())
                    except (OSError, ValueError, KeyError):
                        failed = False
                    if failed:
                        self.report['failed_steps'].append(f'{label}: FAIL in incomplete receipt')

    def close(self):
        for proc in self.jobs:
            try:
                self.stop_job(proc)
            except (OSError, subprocess.TimeoutExpired) as exc:
                self.report['failed_steps'].append(f'cleanup pid {proc.pid}: {exc}')
        try:
            self.cluster.stop_all()
        finally:
            mounts, residual_pids = remaining_resources(self.work)
            living = [role for proc, ticks, role in self.owned
                      if proc.poll() is None or (ticks is not None and start_ticks(proc.pid) == ticks)]
            product = {role: proc.poll() for proc, _, role in self.owned if proc not in self.jobs}
            for logfile in self.cluster.dir.glob('*.log'):
                shutil.copyfile(logfile, self.out / logfile.name)
            self.report['closure_detail'] = dict(mounts=mounts, living=living, residual_pids=residual_pids,
                                                  product_exits=product, notes=self.cluster.notes)
            self.report['closure'] = not (mounts or living or residual_pids or self.cluster.notes or any(product.values()))

    def run(self):
        try:
            for node in (1, 2, 3):
                proc = self.cluster.start(node, join=1 if node != 1 else None, quota='2G')
                self.own(proc, f'node{node}')
            self.cluster.wait_members([1, 2, 3], 3)
            self.cluster.wait_log(1, r'raft-host: formed: 3 members')
            k.place_leaders(self.cluster, 1, groups=(0,))
            k.place_leaders(self.cluster, 2, groups=(2,))
            self.report['leader_placement'] = self.cluster.leader_placement(1)
            self.fixture()
            self.suites()
        except BaseException as exc:
            self.report['failed_steps'].append(repr(exc))
            if not isinstance(exc, Exception):
                raise
        finally:
            try:
                self.close()
            finally:
                self.report['verdict'], self.report['reasons'] = verdict(self.profile, self.report)
                save(self.out / 'result.json', self.report)
        return self.report['verdict']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', required=True, help='full commit of the normal build')
    parser.add_argument('--work', type=Path, required=True, help='fresh scratch directory under /tmp')
    parser.add_argument('--out', type=Path, required=True, help='fresh evidence directory outside Git')
    parser.add_argument('--as-user', required=True, help='real unprivileged user for basic, peer and persistence')
    args = parser.parse_args(argv)
    work, out = args.work.resolve(), args.out.resolve()
    if (not re.fullmatch('[0-9a-f]{40}', args.candidate) or not work.is_relative_to('/tmp')
            or out.is_relative_to(ROOT) or not re.fullmatch(r'/[A-Za-z0-9_./-]+', str(work))
            or work.is_relative_to(out) or out.is_relative_to(work)):
        parser.error('use a full source hash, simple /tmp scratch path and separate evidence outside Git')
    out.mkdir(mode=0o755)
    out.chmod(0o755)
    try:
        uid = pwd.getpwnam(args.as_user)
        if os.geteuid() != 0 or uid.pw_uid == 0 or not Path('/dev/fuse').exists():
            raise ValueError('root orchestration, a non-root actor and /dev/fuse are required')
        access = subprocess.run(
            [sys.executable, '-c', 'import os,sys; sys.exit(not all(os.access(x, os.X_OK) for x in sys.argv[1:]))',
             str(ROOT), str(out), str(work.parent)], timeout=15, user=uid.pw_uid,
            group=uid.pw_gid, extra_groups=[])
        if access.returncode:
            raise ValueError('unprivileged actor cannot traverse source, evidence or scratch ancestors')
        if (ROOT / '.git').exists():
            head = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip()
            if head != args.candidate or subprocess.check_output(
                    ['git', '-C', str(ROOT), 'status', '--porcelain', '--untracked-files=no'], text=True).strip():
                raise ValueError('a clean exact candidate source is required')
        binaries = {}
        for name in ('efsd', 'efs-fuse', 'efs-mgmt'):
            binary = ROOT / name
            version = subprocess.check_output([str(binary), '--version'], text=True, timeout=20).strip()
            if args.candidate[:9] not in version:
                raise ValueError(f'{name} does not identify the frozen candidate: {version}')
            binaries[name] = dict(version=version, sha256=hash_file(binary))
        save(out / 'build.json', dict(source=args.candidate, binaries=binaries, kernel=platform.uname(),
                                      actor=uid.pw_uid, actor_gid=uid.pw_gid, actor_groups=[],
                                      topology='3-member private TCP loopback', quota='2 GiB per member'))
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        save(out / 'gate.json', dict(verdict='NOTRUN', reason=str(exc)))
        print(f'NOTRUN: {exc}')
        return 3

    def stop(signum, _frame):
        raise SystemExit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, stop)
    work.mkdir()
    # The controller is root. Only the unprivileged case output directory is writable by the actor.
    for directory in (work, out):
        directory.chmod(0o755)
    results = {}
    k.EFSD = ROOT / 'efsd'
    for profile in PROFILES:
        actor_scratch = work / profile
        runner = Round(profile, actor_scratch, out / profile, uid)
        runner.work.chmod(0o755)
        runner.out.chmod(0o755)
        (runner.work / 'scratch').chmod(0o1777)
        results[profile] = runner.run()
        save(out / 'gate.json', dict(verdict='INCOMPLETE', profiles=results))
        print(f'{profile}: {results[profile]}', flush=True)
        if not runner.report['closure']:
            break
    final = max(results.values(), key=RANK.get)
    save(out / 'gate.json', dict(verdict=final, profiles=results))
    receipts = sorted(path for path in out.rglob('*') if path.is_file() and not path.is_symlink())
    with (out / 'SHA256SUMS').open('x') as manifest:
        for path in receipts:
            print(f'{hash_file(path)}  {path.relative_to(out)}', file=manifest)
    print(f'{final}: low-cache POSIX gate')
    return {'PASS': 0, 'FAIL': 1, 'INCOMPLETE': 2, 'NOTRUN': 3}[final]


if __name__ == '__main__':
    raise SystemExit(main())
