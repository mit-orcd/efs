#!/usr/bin/env python3
"""Separate attribution only: two 3s syscall samples of exactly three owned daemons.
Never signals a daemon. Tracer SIGINT detaches; baseline must run untraced first.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--fixture', type=Path, required=True)
p.add_argument('--measurement', type=Path, required=True)
p.add_argument('--executable', type=Path, required=True)
p.add_argument('--out', type=Path, required=True)
a = p.parse_args()
a.out.mkdir(exist_ok=False)
start = None
limit = time.monotonic() + 240


def temperatures():
    rows = {}
    for hw in Path('/sys/class/hwmon').glob('hwmon*'):
        try:
            name = (hw/'name').read_text().strip()
            if name != 'nvme':
                continue
            for f in hw.glob('temp*'):
                if f.name.endswith(('_input', '_max', '_crit', '_label')):
                    rows[str(f)] = f.read_text().strip()
        except OSError:
            pass
    return rows


def owned():
    matches = []
    stores = {str(a.fixture/'cluster'/f'n{n}') for n in (1, 2, 3)}
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():
            continue
        try:
            cmd = (proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
            args = [x.decode() for x in cmd]
            if args and args[0] == str(a.executable) and stores.intersection(args):
                if proc.stat().st_uid != os.getuid():
                    raise RuntimeError('unexpected owner')
                matches.append(int(proc.name))
        except (OSError, UnicodeDecodeError):
            continue
    if len(matches) != 3:
        raise RuntimeError(f'expected exactly 3 owned daemons, found {matches}')
    return sorted(matches)

with (a.out/'events.jsonl').open('w') as events:
    def event(**row):
        events.write(json.dumps(dict(monotonic=time.monotonic(), unix=time.time(), **row))+'\n')
        events.flush()
    while time.monotonic() < limit:
        if a.measurement.exists():
            for line in a.measurement.read_text().splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get('event') == 'workload-start':
                    start = row['monotonic']
                    break
        if start is not None:
            break
        time.sleep(.25)
    if start is None:
        raise TimeoutError('no workload-start within 240s')
    for label, when in (('early', 20), ('late', 100)):
        while time.monotonic() < start+when:
            event(event='temperature', values=temperatures())
            time.sleep(min(5, max(0, start+when-time.monotonic())))
        pids = owned()  # revalidate exact executable, stores and uid each window
        command = ['strace', '-f', '-qq', '-ttt', '-T', '-yy', '-s', '8',
                   '-e', 'trace=fdatasync,fsync,syncfs,pwrite64,pread64',
                   '-o', str(a.out/(label+'.strace'))]
        for pid in pids:
            command += ['-p', str(pid)]
        event(event='trace-start', label=label, pids=pids, command=command)
        with (a.out/(label+'.stderr')).open('w') as err:
            tracer = subprocess.Popen(command, stdout=err, stderr=err)
            try:
                time.sleep(3)
            finally:
                if tracer.poll() is None:
                    tracer.send_signal(signal.SIGINT)  # detach tracer, never signal tracees
                try:
                    rc = tracer.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    tracer.kill()
                    rc = tracer.wait(timeout=5)
            event(event='trace-end', label=label, rc=rc, values=temperatures())
