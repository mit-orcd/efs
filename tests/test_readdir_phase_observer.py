#!/usr/bin/env python3
"""Native control: observe both suite threads without replacing filesystem calls."""
import importlib.util
import os
from pathlib import Path
import runpy
import socket
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
OBSERVER = ROOT / 'scripts/soak/readdir_steps_sitecustomize.py'


def main():
    old_env = os.environ.pop('EFS_POSIX_PHASE_SOCKET', None)
    old_profile = threading.getprofile()
    assert old_profile is None, 'run in a fresh Python process'
    try:
        runpy.run_path(str(OBSERVER))
        assert threading.getprofile() is None, 'normal suite must remain unobserved'
        with tempfile.TemporaryDirectory(prefix='efs-rd-phase-') as temp:
            address = str(Path(temp) / 'phase.sock')
            os.environ['EFS_POSIX_PHASE_SOCKET'] = address
            sentinel = lambda frame, event, arg: None
            threading.setprofile(sentinel)
            runpy.run_path(str(OBSERVER))
            assert threading.getprofile() is sentinel, 'preserve existing thread profiler'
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
