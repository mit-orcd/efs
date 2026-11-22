#!/usr/bin/env python3
"""Real case/runner control plus deterministic observer failure boundaries."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT/'scripts/soak/concurrent_create_observer.py'
SUITE = ROOT/'tests/posix/posix_suite.py'


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


observer = load(SCRIPT, 'observer')
# Retain only the declared schema, including under Python optimization.
strict = observer.Summary()
extra = observer.State(0, 'unused').row
extra['unexpected_payload'] = 'must-not-be-retained'
strict.add(json.dumps(extra).encode())
assert strict.invalid == 1 and not strict.rows
optimized = "import runpy,json; m=runpy.run_path(%r); s=m['Summary'](); r=m['State'](0,'unused').row; r['unexpected_payload']='x'; s.add(json.dumps(r).encode()); s.add(b'{}');\nif s.rows or s.invalid != 2: raise RuntimeError('optimized validation bypass')" % str(SCRIPT)
subprocess.run([sys.executable, '-O', '-c', optimized], check=True, timeout=5)
with tempfile.TemporaryDirectory(prefix='cc-observer-') as temp:
    root = Path(temp)
    prepared = root/'prepared'
    manifest = observer.prepare(SUITE, prepared)
    assert manifest['original_suite_sha256'] == hashlib.sha256(SUITE.read_bytes()).hexdigest()
    assert manifest['observed_suite_sha256'] == hashlib.sha256((prepared/'posix_suite.py').read_bytes()).hexdigest()
    assert manifest['observer_sha256'] == hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    assert manifest['timeout_s'] == 15 and manifest['diagnostic_only'] is True
    restored = (prepared/'posix_suite.py').read_text().replace(observer.BOOTSTRAP, '')
    assert restored == SUITE.read_text()  # includes the case and full watchdog
    try:
        observer.prepare(SUITE, prepared)
        raise AssertionError('overwrite accepted')
    except FileExistsError:
        pass
    wrong = root/'wrong.py'; wrong.write_text('pass\n')
    try:
        observer.prepare(wrong, root/'wrong')
        raise AssertionError('unknown source accepted')
    except ValueError:
        pass

    # Each meaningful unreviewed edit must fail before creating a destination.
    # Keep the whole-file guard: even edits outside the target case need review.
    source = SUITE.read_text()
    mutations = {
        'threads': ('range(8)]', 'range(7)]'),
        'files': ('for j in range(20):', 'for j in range(19):'),
        'payload': ('"t%d-%d" % (i, j)), b"x")', '"t%d-%d" % (i, j)), b"y")'),
        'buffering': ('def wr(path, data):\n    with open(path, "wb") as f:', 'def wr(path, data):\n    with open(path, "wb", buffering=0) as f:'),
        'worker-group': ('start_new_session=True, env=child_env)', 'start_new_session=False, env=child_env)'),
        'deadline': ('now - start >= timeout:', 'now - start >= timeout + 30:'),
        'cleanup': ('shutil.rmtree(base, ignore_errors=True)', 'pass  # no cleanup'),
        'other-case': ('names = ["f%d" % i for i in range(50)]', 'names = ["f%d" % i for i in range(49)]'),
    }
    for name, (old, new) in mutations.items():
        assert source.count(old) == 1, name
        wrong.write_text(source.replace(old, new))
        destination = root/('rejected-' + name)
        try:
            observer.prepare(wrong, destination)
            raise AssertionError('unreviewed %s accepted' % name)
        except ValueError as exc:
            assert 'unreviewed suite' in str(exc), name
        assert not destination.exists(), name
    print('PASS: manifest hashes and 8 provenance rejection controls')

    quiet = load(SUITE, 'quiet_suite')
    original_wr = quiet.wr
    with patch.dict(os.environ):
        os.environ.pop('EFS_CONCURRENT_OBSERVER_SOCKET', None)
        observer.install(vars(quiet))
    assert quiet.wr is original_wr and 'open' not in vars(quiet)

    # Run the actual case, preserving wr's buffering/context semantics.
    records = []
    def capture(self, phase):
        self.row.update(seq=self.row['seq'] + 1, phase=phase, mono_ns=time.monotonic_ns())
        records.append(json.loads(json.dumps(self.row)))
    suite = load(SUITE, 'observed_suite')
    with patch.dict(os.environ, EFS_CONCURRENT_OBSERVER_SOCKET=str(root/'unused')):
        observer.install(vars(suite))
    fn = dict(suite.TESTS)[observer.CASE]
    with patch.object(observer.State, 'emit', capture):
        directory = root/'direct'; directory.mkdir()
        fn(str(directory))
    assert sorted(p.name for p in directory.iterdir()) == sorted('t%d-%d' % (i,j) for i in range(8) for j in range(20))
    assert all(p.read_bytes() == b'x' for p in directory.iterdir())
    summary = observer.Summary()
    for row in records:
        summary.add(json.dumps(row).encode())
    assert summary.invalid == 0 and len(records) == 1124
    assert summary.rows[8]['phase'] == 'case:end'
    assert summary.rows[8]['operations']['listdir'][0] == 1
    for worker in range(8):
        row = summary.rows[worker]
        assert row['completed'] == 20
        assert all(row['operations'][op][:2] == [20, 0] for op in observer.OPS[:3])

    # Open/write/exit exceptions keep their original identity. A failed write
    # still closes, and a close failure never increments successful wr count.
    class FakeFile:
        def __init__(self, fail): self.fail, self.closed = fail, False
        def __enter__(self): return self
        def write(self, data):
            if self.fail == 'buffered-write': raise failure
            return len(data)
        def __exit__(self, *args):
            self.closed = True
            if self.fail == 'context-exit': raise failure
            return False
    for op in observer.OPS[:3]:
        failure = OSError(5, 'injected ' + op)
        native = load(SUITE, 'fault_suite')
        file = FakeFile(op)
        def fake_open(*args, **kwargs):
            if op == 'open': raise failure
            return file
        native.open = fake_open
        with patch.dict(os.environ, EFS_CONCURRENT_OBSERVER_SOCKET='unused'):
            observer.install(vars(native))
        records.clear()
        with patch.object(observer.State, 'emit', capture):
            try:
                native.wr('/unused/t0-0', b'x')
                raise AssertionError('exception suppressed')
            except OSError as exc:
                assert exc is failure
        assert any(r['phase'] == op + ':error' for r in records)
        assert records[-1]['completed'] == 0
        assert file.closed == (op != 'open')

    # An in-flight call is visible before completion, without counting it.
    state = observer.State(0, 'unused')
    records.clear()
    def inside():
        assert records[-1]['phase'] == 'context-exit:begin'
        assert records[-1]['operations']['context-exit'][0] == 0
    with patch.object(observer.State, 'emit', capture):
        state.call('context-exit', inside)
    assert records[-1]['operations']['context-exit'][0] == 1

    # Missing/full datagram sinks do not turn the workload into blocking I/O.
    start = time.monotonic()
    observer.State(0, str(root/'missing')).emit('ready')
    # Unix datagram queue capacity varies by host. Inject EAGAIN instead of
    # assuming a fixed number of sends fills the kernel's configured queue.
    state = observer.State(0, str(root/'full'))
    with patch.object(socket.socket, 'sendto', side_effect=BlockingIOError(11, 'queue full')):
        state.emit('ready')
    assert state.row['dropped'] == 1
    assert time.monotonic() - start < 2
    for data in (b'{}', b'null', b'[]', b'x'*2049, b'bad'):
        summary.add(data)
    assert summary.invalid == 5
    before = len(summary.rows)
    for _ in range(1300): summary.add(b'bad')
    assert summary.ignored and len(summary.rows) == before
    assert summary.received == 1200 and summary.invalid <= 1200 and summary.ignored <= 1200

    # Real subprocess suite + bounded collector; no EFS mount or binaries.
    address = str(root/'events.sock'); output = root/'summary.json'
    collector = subprocess.Popen([sys.executable, str(SCRIPT), 'collect', address, str(output), '--seconds', '3'], stdout=subprocess.PIPE, text=True)
    try:
        assert collector.stdout.readline().strip() == 'READY'
        mount = root/'native'; mount.mkdir()
        tsv = root/'native.tsv'
        env = dict(os.environ, EFS_CONCURRENT_OBSERVER_SOCKET=address)
        command = [sys.executable, str(prepared/'posix_suite.py'), str(mount), '--filter', observer.CASE, '--jobs', '1', '--timeout-s', '15', '--results', str(tsv)]
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stdout + result.stderr
        assert observer.CASE + '\tPASS\t' in tsv.read_text()
        collector.wait(timeout=5)
        actual = json.loads(output.read_text())
        assert actual['received'] > 0 and actual['invalid'] == 0
        assert len(actual['workers']) <= 9 and not Path(address).exists()
        interrupted_socket = str(root/'interrupted.sock')
        interrupted_output = root/'interrupted.json'
        interrupted = subprocess.Popen([sys.executable, str(SCRIPT), 'collect', interrupted_socket, str(interrupted_output), '--seconds', '30'], stdout=subprocess.PIPE, text=True)
        try:
            assert interrupted.stdout.readline().strip() == 'READY'
            interrupted.terminate()
            assert interrupted.wait(timeout=5) == 143
            assert not Path(interrupted_socket).exists()
            assert json.loads(interrupted_output.read_text())['received'] == 0
        finally:
            if interrupted.poll() is None:
                interrupted.kill(); interrupted.wait(timeout=5)
        # The original 15s gate still fires, using its existing hold hook.
        env.update(EFS_POSIX_HOLD='start', EFS_POSIX_HOLD_MATCH=observer.CASE, EFS_POSIX_HOLD_S='30')
        start = time.monotonic()
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=25)
        elapsed = time.monotonic() - start
        assert result.returncode == 1 and 15 <= elapsed < 23, (elapsed, result.stdout, result.stderr)
        assert observer.CASE + '\tFAIL\ttimeout after 15s' in tsv.read_text()
        assert not list(mount.iterdir()), 'owned native payload tree remains'
        print('PASS: actual 8x20 case; 1124 bounded events; errors and in-flight state; missing/full sinks; native runner PASS; original 15s watchdog FAIL as expected (%.3fs); native trees removed' % elapsed)
    finally:
        if collector.poll() is None:
            collector.terminate(); collector.wait(timeout=5)
