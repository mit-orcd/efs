#!/usr/bin/env python3
"""D173. Three private members, cold restart, then a follower catches up."""
import argparse
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from k33_daemons import kv_digest, digest_verdict
from sanitize_env import cflags, libefs
from store_root import store_root

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests/live'))
from d173_cluster import Cluster  # noqa: E402

NODES = (1, 2, 3)
GROUPS = (0, 2)
BINARIES = ('efsd', 'efsd-meta', 'tests/faults/efsd', 'tests/faults/efsd-meta')


def not_run(why):
    print('NOTRUN', why, file=sys.stderr)
    raise SystemExit(77)


def check_binary(binary, full):
    if not __debug__:
        not_run('enable Python assertions for D173 checks')
    if binary not in BINARIES:
        raise ValueError(f'unsupported member binary {binary}')
    if full and binary.endswith('efsd-meta'):
        raise ValueError('a full member needs efsd')
    path = ROOT / binary
    if not path.is_file() or not os.access(path, os.X_OK):
        not_run(f'missing executable {path}')
    return path


def equal_counts(counts):
    assert len(counts) == 3 and len(set(counts)) == 1, f'row counts disagree: {counts}'


def copied_store_control(work):
    """All three members are stopped. Compare the three copies, then add one row to one copy."""
    probe = work / 'copy-rows'
    subprocess.run([os.environ.get('CC', 'cc'), *cflags(), '-Iinclude', 'tests/live/d173_copy_rows.c',
                    str(libefs()), '-pthread', '-lm', '-ldl', '-libverbs', '-o', probe], cwd=ROOT, check=True)

    def counts(i, *opts):
        return tuple(map(int, subprocess.check_output([probe, *opts], cwd=work / f'negative-{i}').split()))

    for i in NODES:
        shutil.copytree(work / f'n{i}/mdraft/kv', work / f'negative-{i}/kv-copy', symlinks=True)
    before = [counts(i) for i in NODES]
    equal_counts(before)
    changed = counts(3, '--extra-row')
    assert changed == (before[2][0] + 1, before[2][1]), (before, changed)
    try:
        equal_counts([before[0], before[1], changed])
    except AssertionError as error:
        print('Negative control detected one extra row on the copy:', error)
        return
    raise AssertionError('changed rows passed')


def free_endpoints(base):
    low, high = map(int, os.environ.get('EFS_EVIDENCE_PORTS', '1-65535').split('-'))
    if not 1 <= low <= base <= base + 2 <= high <= 65535:
        raise ValueError(f'ports {base}-{base+2} outside {low}-{high}')
    for port in range(base, base + 3):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', port))


class Cycle(Cluster):
    def __init__(self, work, base, *, binary='efsd', wrapper=False, full=False):
        if Path(store_root()) not in work.resolve(strict=True).parents:
            raise ValueError('test run must be inside EFS_STORE_ROOT')
        if wrapper and binary != 'efsd':
            raise ValueError('server.sh starts efsd')
        free_endpoints(base)
        self.work, self.base, self.members = work, base, {}
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
        self.env.update(EFS_TRANSPORT='tcp', TMPDIR=str(work))
        self.binary = check_binary(binary, full)
        self.wrapper = wrapper
        self.full = full
        self.names = {}

    def launch(self, i):
        directory = self.work / f'n{i}'
        directory.mkdir(exist_ok=True)
        opts = ['--discovery-port', '0']
        if not self.full:
            opts.append('--metadata-only')
        first = i == 1 and not (directory / 'mdraft/identity.bin').exists()
        if self.wrapper:
            script = ROOT / 'scripts/server.sh'
            if first:
                subprocess.run([script, 'init', self.ep(i), directory, *opts], env=self.env, cwd=ROOT,
                               check=True, timeout=60)
            seed = [] if i == 1 else [self.ep(1)]
            subprocess.run([script, self.ep(i), directory, *seed, *opts], env=self.env, cwd=ROOT,
                           check=True, timeout=100)
            self.members[i] = int((directory / 'log/efsd.pid').read_text())
        else:
            if first:
                subprocess.run([self.binary, '--init-cluster', self.ep(i), directory, *opts],
                               env=self.env, check=True, timeout=60)
            argv = [self.ep(i)] if i == 1 else ['--join', self.ep(1), '--listen', self.ep(i)]
            with (self.work / f'n{i}.log').open('a') as log:
                self.members[i] = subprocess.Popen([self.binary, *argv, directory, *opts], env=self.env,
                                                   stdout=log, stderr=subprocess.STDOUT)
        self.listening(i)

    def bring_up(self):
        for i in NODES:
            self.launch(i)
        self.ready()
        # Leaders can be visible before group 2 applies SALT. Check the actual
        # membership keys here, separately from the first-election sampler.
        self.wait('matching membership rows on all voters', self.membership_applied)
        print('Both membership records applied on all three members', flush=True)

    def membership_applied(self):
        hashes = set()
        # Membership is kind 55, prefixed by the two-byte anchor shard.
        for g, anchor in ((0, 1), (2, 2)):
            for i in NODES:
                digest = kv_digest(self, i, g, kind=55)
                if not digest or not digest['listed']:
                    return False
                assert len(digest['listed']) == 1 and not digest['more'], digest
                key, value_hash = digest['listed'][0]
                assert bytes.fromhex(key) == bytes([0, anchor, 55]), (i, g, key)
                hashes.add(value_hash)
        assert len(hashes) == 1, hashes
        return True

    def ready(self):
        def formed():
            views = []
            for i in NODES:
                rc, out = self.mgmt('raft-status', self.ep(i))
                if rc or 'root=1 ' not in out:
                    return False
                leaders = dict(re.findall(r'group([02])=node([1-3])\b', out))
                if len(leaders) != 2:
                    return False
                for g in GROUPS:
                    if not re.search(rf'group {g} hosted=1 .* voters=0x7 joint=0 retired=0', out):
                        return False
                views.append(leaders)
            return views[0] if views[0] == views[1] == views[2] else False
        view = self.wait('both groups with three voters and agreed leaders', formed)
        if self.wrapper and not self.full:
            def ready_status():
                rc, out = self.mgmt('status', self.ep(1))
                ready = ('group 0 ready, group 2 ready' in out or 'leaders elected' in out.lower()
                         or 'formation complete, all membership records stored' in out.lower())
                if rc == 0 and 'Fragments: metadata only' in out and ready:
                    print('Both groups ready', flush=True)
                    return True
            self.wait('metadata status ready', ready_status)
        return view

    def stop_members(self, ids=NODES):
        processes = {i: self.members[i] for i in ids if i in self.members}
        if self.wrapper:
            stops = {i: subprocess.Popen([ROOT / 'scripts/server.sh', 'stop', self.work / f'n{i}'],
                                         env=self.env, cwd=ROOT) for i in processes}
        else:
            stops = processes
            for p in processes.values():
                if p.poll() is None:
                    p.terminate()
        results = {i: p.wait(timeout=100) for i, p in stops.items()}
        for i in processes:
            del self.members[i]
        for i, p in processes.items():
            pid = p if self.wrapper else p.pid
            root = self.work / f'n{i}'
            if not self.full:
                root /= 'mdraft'
            record = (root / 'log/efsd.exit').read_text().splitlines()
            required = {f'pid={pid}', 'outcome=orderly', 'metadata_persist=done'}
            if self.full:
                required.update(('put_sync=done', 'reclaim_journal=done', 'usage_flush=done'))
            assert results[i] == 0 and required <= set(record), record
            print('orderly stop', i, pid, flush=True)

    def same_rows(self):
        for g in GROUPS:
            def compare():
                ds = {i: kv_digest(self, i, g) for i in NODES}
                if any(not d or d['applied'] != d['commit'] for d in ds.values()):
                    return False
                verdict, why = digest_verdict(ds)
                if verdict == 'wait':
                    return False
                equal_counts([d['keys'] for d in ds.values()])
                assert verdict == 'same' and ds[1]['keys'] > 0, (g, why, ds)
                print('group', g, 'applied', ds[1]['applied'], 'rows', ds[1]['keys'], flush=True)
                return True
            self.wait(f'group {g} row agreement', compare)

    def inode(self, parent, name, mode=None):
        args = ['raft-create', parent, name, mode] if mode else ['raft-lookup', parent, name]
        end = time.monotonic() + 60
        i = 1
        while True:
            rc, out = self.mgmt(args[0], self.ep(i), *args[1:])
            found = re.search(r'status=0 .*?ino=([1-9]\d*)', out)
            if not rc and found:
                return int(found[1])
            hint = re.search(r'primary=([1-3])\b', out)
            assert time.monotonic() < end, (args, rc, out)
            i = int(hint[1]) if hint and int(hint[1]) in self.members else i % len(self.members) + 1
            time.sleep(.2)

    def populate(self, prefix):
        dirs = {}
        for j in range(64):
            name = f'{prefix}-{j}'
            ino = self.inode(1, name, '040755')
            self.names[1, name] = ino
            dirs[ino & 1] = ino
            if len(dirs) == 2:
                break
        assert len(dirs) == 2, dirs
        for parent in dirs.values():
            self.names[parent, 'file'] = self.inode(parent, 'file', '0100644')

    def verify(self):
        for (parent, name), ino in self.names.items():
            assert self.inode(parent, name) == ino, (parent, name, ino)
        self.same_rows()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--base', type=int, default=24640)
    ap.add_argument('--binary', choices=BINARIES, default='efsd')
    ap.add_argument('--full', action='store_true', help='start ordinary storage members')
    ap.add_argument('--wrapper', action='store_true')
    args = ap.parse_args()
    if args.wrapper and args.binary != 'efsd':
        ap.error('server.sh starts efsd')
    os.environ['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='cycle-', dir=store_root()))
    print('kept', work, flush=True)
    c = Cycle(work, args.base, binary=args.binary, wrapper=args.wrapper, full=args.full)
    try:
        c.bring_up()
        c.populate('before')
        c.verify()
        c.stop_members()
        c.bring_up()
        c.verify()
        print('D173 cold restart verified', flush=True)
        c.stop_members([3])
        c.populate('away')
        c.launch(3)
        c.ready()
        c.verify()
        print('D173 rejoin verified', flush=True)
    finally:
        c.stop_members()
    copied_store_control(work)
    print('D173 restart and rejoin PASS', len(c.names), 'stable names')


if __name__ == '__main__':
    main()
