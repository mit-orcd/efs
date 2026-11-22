#!/usr/bin/env python3
"""Native control: observe both suite threads without replacing filesystem calls."""
import importlib.util
import os
from pathlib import Path
import runpy
import socket
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
OBSERVER = ROOT / 'scripts/soak/readdir_steps_sitecustomize.py'
sys.path.insert(0, str(ROOT / 'scripts/soak'))
from readdir_phase_summary import Summary, Collector


def check_summary():
    def message(op='writer.open', count=10, errors=0, total=100, maximum=20):
        return ('readdirop op=%s count=%d errors=%d total_ns=%d max_ns=%d' %
                (op, count, errors, total, maximum)).encode()
    summary = Summary()
    summary.add(message(count=20))  # Lost earlier datagram is allowed.
    summary.add(message(count=20))  # Duplicate cumulative sample is harmless.
    before = summary.result()['operations']
    bad = [b'x' * 513, b'\xff', message(op='foreign'), message(count=50),
           message(errors=11), message(total=91 * 10**9), message(total=1),
           message(total=300), message(count=10),
           b'readdirop op=writer.open count=10 errors=0 total_ns=10 total_ns=10']
    for data in bad:
        summary.add(data)
    assert summary.invalid == len(bad)
    assert summary.result()['operations'] == before
    # Returned receipts cannot mutate the parser, and floods retain bounded state.
    before['writer.open']['count'] = 999
    assert summary.operations['writer.open']['count'] == 20
    for _ in range(1000):
        summary.add(b'invalid')
    assert summary.received == 128 and summary.overflow
    assert summary.invalid <= 128 and len(summary.operations) == 1


def check_collector():
    with Collector() as collector:
        address = collector.address
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b'readdirop op=reader.listdir count=40 errors=0 total_ns=400 max_ns=10', address)
        try:
            collector.result()
        except RuntimeError:
            pass
        else:
            raise AssertionError('live receipt must be refused')
    result = collector.result()
    assert result['operations']['reader.listdir']['count'] == 40
    assert result['receive_error'] is None
    assert not Path(address).parent.exists()
    # Error paths close the owned receiver as well as normal completion.
    try:
        with Collector() as collector:
            address = collector.address
            raise ValueError('simulated launcher failure')
    except ValueError:
        pass
    assert not collector.thread.is_alive()
    assert not Path(address).parent.exists()


# threading.getprofile() exists from Python 3.12; the hook attribute is older.
def thread_profile():
    return getattr(threading, 'getprofile', lambda: threading._profile_hook)()


def main():
    check_summary()
    check_collector()
    old_env = os.environ.pop('EFS_POSIX_PHASE_SOCKET', None)
    old_profile = thread_profile()
    assert old_profile is None, 'run in a fresh Python process'
    try:
        runpy.run_path(str(OBSERVER))
        assert thread_profile() is None, 'normal suite must remain unobserved'
        with tempfile.TemporaryDirectory(prefix='efs-rd-phase-') as temp:
            address = str(Path(temp) / 'phase.sock')
            os.environ['EFS_POSIX_PHASE_SOCKET'] = address
            sentinel = lambda frame, event, arg: None
            threading.setprofile(sentinel)
            runpy.run_path(str(OBSERVER))
            assert thread_profile() is sentinel, 'preserve existing thread profiler'
            threading.setprofile(None)
            received = []
            stopped = threading.Event()
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
                receiver.bind(address)
                receiver.settimeout(0.1)

                def collect():
                    while not stopped.is_set():
                        try:
                            received.append(receiver.recv(1024).decode())
                        except socket.timeout:
                            continue

                collector = threading.Thread(target=collect)
                collector.start()  # collector must not inherit our suite observer
                try:
                    runpy.run_path(str(OBSERVER))
                    spec = importlib.util.spec_from_file_location('posix_suite', ROOT / 'tests/posix/posix_suite.py')
                    suite = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(suite)
                    case_dir = Path(temp) / 'case'
                    case_dir.mkdir()
                    suite.concurrent_write_and_readdir(str(case_dir))
                    # Drain queued datagrams before stopping the collector.
                    for _ in range(20):
                        if len(received) == 16:
                            break
                        stopped.wait(0.01)
                finally:
                    threading.setprofile(None)
                    stopped.set()
                    collector.join(timeout=1)
                    assert not collector.is_alive()
            summary = Summary()
            for line in received:
                summary.add(line.encode())
            assert summary.invalid == 0
            assert all(row['count'] == 40 for row in summary.operations.values())
            assert len(summary.operations) == 4
            rows = {}
            for line in received:
                fields = dict(item.split('=', 1) for item in line.split()[1:])
                rows.setdefault(fields['op'], []).append(int(fields['count']))
                assert int(fields['errors']) == 0
                assert int(fields['total_ns']) >= int(fields['max_ns']) >= 0
            assert rows == {op: [10, 20, 30, 40] for op in
                            ('writer.open', 'writer.write', 'writer.__exit__', 'reader.listdir')}, rows
            assert len(list(case_dir.iterdir())) == 41
        print('PASS: both threads,40 operations/phase,setup excluded,disabled mode,profiler preservation; fixtures removed')
    finally:
        threading.setprofile(old_profile)
        if old_env is None:
            os.environ.pop('EFS_POSIX_PHASE_SOCKET', None)
        else:
            os.environ['EFS_POSIX_PHASE_SOCKET'] = old_env


if __name__ == '__main__':
    main()
