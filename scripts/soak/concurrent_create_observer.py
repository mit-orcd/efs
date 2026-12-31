#!/usr/bin/env python3
"""Prepare/collect an opt-in observer of the unchanged 8x20 POSIX case.

Does not launch workloads. Collector retains nine cumulative rows, never paths
or payloads. The original suite owns its 15s watchdog and process cleanup.
"""
import argparse
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import signal
import threading
import time

CASE = 'concurrent_creates_same_dir'
# Reviewed from 1273a4d26 through 165218a331432cc0e1ef45f961e72f446e245b4d.
# Only other cases gained phase markers; case/worker/watchdog/cleanup reviewed
# in docs/evidence/concurrent-create-provenance-20261122.md. Keep fail-closed.
# 2026-11-29: re-pinned for link_of_symlink's failure message (K158).
# Dec 18: efs_wait_content judging rule changed (K342); workload/watchdog/cleanup unchanged, reviewed by the coordinator.
# K279 adds opt-in worker and parent timing. The eight writers, 15 s watchdog and cleanup are unchanged.
SUITE_SHA256 = '31b7ea4f31c73c03bf95d0d2a2e3b5b309bd6b361a0ae7942ca944b4fcda5b70'
OPS = ('open', 'buffered-write', 'context-exit', 'listdir')
GUARD = 'if __name__ == "__main__":\n'
BOOTSTRAP = '''if len(sys.argv) > 2 and sys.argv[1:3] == ["--worker", "concurrent_creates_same_dir"]:
    from concurrent_create_observer import install
    install(globals())

'''


class State:
    def __init__(self, worker, address):
        self.address = address
        self.row = dict(worker=worker, seq=0, completed=0, dropped=0,
                        phase='ready', mono_ns=0,
                        operations={op: [0, 0, 0, 0] for op in OPS})

    def emit(self, phase):
        self.row.update(seq=self.row['seq'] + 1, phase=phase,
                        mono_ns=time.monotonic_ns())
        try:
            data = json.dumps(self.row, separators=(',', ':')).encode('ascii')
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                sender.setblocking(False)
                sender.sendto(data, self.address)
        except OSError:
            self.row['dropped'] += 1

    def call(self, op, fn, *args):
        self.emit(op + ':begin')
        start = time.monotonic_ns()
        error = 0
        try:
            return fn(*args)
        except BaseException:
            error = 1
            raise
        finally:
            elapsed = time.monotonic_ns() - start
            row = self.row['operations'][op]
            row[0] += 1
            row[1] += error
            row[2] += elapsed
            row[3] = max(row[3], elapsed)
            self.emit(op + (':error' if error else ':end'))


class ObservedFile:
    def __init__(self, file, state):
        self.file, self.state = file, state

    def __enter__(self):
        self.file.__enter__()
        return self

    def write(self, data):
        return self.state.call('buffered-write', self.file.write, data)

    def __exit__(self, *args):
        return self.state.call('context-exit', self.file.__exit__, *args)


def install(namespace):
    """Wrap only this worker's wr/open/listdir; never patch process-wide modules."""
    address = os.environ.get('EFS_CONCURRENT_OBSERVER_SOCKET')
    if not address:
        return
    original_wr = namespace['wr']
    original_open = namespace.get('open', open)
    original_os = namespace['os']
    local = threading.local()
    states = [State(i, address) for i in range(9)]

    def observed_open(*args, **kwargs):
        state = getattr(local, 'state', None)
        if state is None or state.row['worker'] == 8:
            return original_open(*args, **kwargs)
        file = state.call('open', lambda: original_open(*args, **kwargs))
        return ObservedFile(file, state)

    def observed_wr(path, data):
        match = re.fullmatch(r't([0-7])-([0-9]|1[0-9])', os.path.basename(path))
        if match is None:
            return original_wr(path, data)
        state = states[int(match[1])]
        local.state = state
        try:
            result = original_wr(path, data)
            state.row['completed'] += 1
            state.emit('wr:end')
            return result
        finally:
            local.state = None

    class OsView:
        def __getattr__(self, name):
            return getattr(original_os, name)

        def listdir(self, *args):
            state = getattr(local, 'state', None)
            if state is states[8]:
                return state.call('listdir', original_os.listdir, *args)
            return original_os.listdir(*args)

    def decorate(fn):
        @functools.wraps(fn)
        def observed_case(directory):
            local.state = states[8]
            states[8].emit('case:begin')
            try:
                result = fn(directory)
            except BaseException:
                states[8].emit('case:error')
                raise
            else:
                states[8].emit('case:end')
                return result
            finally:
                local.state = None
        return observed_case

    namespace['wr'], namespace['open'], namespace['os'] = observed_wr, observed_open, OsView()
    namespace['TESTS'] = [(name, decorate(fn) if name == CASE else fn)
                          for name, fn in namespace['TESTS']]


class Summary:
    def __init__(self):
        self.rows = {}
        self.received = self.invalid = self.ignored = 0

    def add(self, data):
        if self.received == 1200:
            self.ignored = min(1200, self.ignored + 1)
            return
        self.received += 1
        def require(condition):
            if not condition:
                raise ValueError('invalid aggregate')
        try:
            require(isinstance(data, bytes) and len(data) <= 2048)
            row = json.loads(data)
            require(type(row) is dict and set(row) == {
                'worker', 'seq', 'completed', 'dropped', 'phase', 'mono_ns', 'operations'})
            worker = row['worker']
            phases = {op + ':' + edge for op in OPS for edge in ('begin', 'end', 'error')}
            phases |= {'ready', 'wr:end', 'case:begin', 'case:end', 'case:error'}
            require(type(worker) is int and 0 <= worker <= 8)
            require(type(row['phase']) is str and row['phase'] in phases)
            for field, bound in (('seq', 150), ('completed', 20), ('dropped', 150), ('mono_ns', 2**63)):
                require(type(row[field]) is int and 0 <= row[field] <= bound)
            require(type(row['operations']) is dict and set(row['operations']) == set(OPS))
            for counts in row['operations'].values():
                require(type(counts) is list and len(counts) == 4 and all(type(n) is int for n in counts))
                count, errors, total, maximum = counts
                require(0 <= errors <= count <= 20 and 0 <= maximum <= total <= 60 * 10**9)
                require(total <= count * maximum)
            old = self.rows.get(worker)
            if old:
                require(row['seq'] > old['seq'] and row['mono_ns'] >= old['mono_ns'])
                require(row['completed'] >= old['completed'] and row['dropped'] >= old['dropped'])
                for op in OPS:
                    require(all(a >= b for a, b in zip(row['operations'][op], old['operations'][op])))
            self.rows[worker] = row
        except (ValueError, KeyError, TypeError):
            self.invalid += 1

    def result(self):
        return dict(received=self.received, invalid=self.invalid, ignored=self.ignored,
                    workers=self.rows, columns=['completed_calls', 'errors', 'total_ns', 'max_ns'],
                    interpretation='Last received cumulative rows are lower bounds; datagrams may be lost. '
                    'Begin without end is not proof of a stuck syscall. Thread times overlap. '
                    'context-exit includes buffered flush and close; not EFS internal phase attribution. '
                    'Use original suite TSV for the 15s verdict; listdir checks count, not contents.')


def prepare(suite, destination):
    data = Path(suite).read_bytes()
    if hashlib.sha256(data).hexdigest() != SUITE_SHA256:
        raise ValueError('unreviewed suite: review workload/watchdog before updating pinned hash')
    text = data.decode()
    if text.count(GUARD) != 1:
        raise ValueError('ambiguous suite entry point')
    destination = Path(destination)
    destination.mkdir()  # refusal on rerun; never overwrite an active observer
    prepared = (text.replace(GUARD, BOOTSTRAP + GUARD)).encode()
    observer = Path(__file__).read_bytes()
    (destination/'posix_suite.py').write_bytes(prepared)
    (destination/'concurrent_create_observer.py').write_bytes(observer)
    manifest = dict(original_suite_sha256=SUITE_SHA256,
                    observed_suite_sha256=hashlib.sha256(prepared).hexdigest(),
                    observer_sha256=hashlib.sha256(observer).hexdigest(), case=CASE,
                    timeout_s=15, diagnostic_only=True)
    (destination/'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return manifest


def collect(address, output, seconds):
    if not 1 <= seconds <= 30:
        raise ValueError('collector duration must be 1..30 seconds')
    summary = Summary()
    # Exclusive output first; do not erase another owner's socket or result.
    with open(output, 'x') as result:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
            receiver.bind(address)
            try:
                receiver.settimeout(.05)
                print('READY', flush=True)
                deadline = time.monotonic() + seconds
                while time.monotonic() < deadline:
                    try:
                        summary.add(receiver.recv(2049))
                    except socket.timeout:
                        pass
            finally:
                Path(address).unlink(missing_ok=True)
                json.dump(summary.result(), result, indent=2)
                result.write('\n')
    return summary.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    prep = sub.add_parser('prepare')
    prep.add_argument('suite'); prep.add_argument('destination')
    coll = sub.add_parser('collect')
    coll.add_argument('socket'); coll.add_argument('output')
    coll.add_argument('--seconds', type=float, default=25)
    args = parser.parse_args()
    if args.command == 'prepare':
        print(json.dumps(prepare(args.suite, args.destination), indent=2))
    else:
        def interrupted(signum, frame):
            raise SystemExit(128 + signum)
        signal.signal(signal.SIGTERM, interrupted)
        collect(args.socket, args.output, args.seconds)


if __name__ == '__main__':
    main()
