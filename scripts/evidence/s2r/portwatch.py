#!/usr/bin/env python3
"""Stage 2 readiness shake-out: every 2 s, the listening sockets of this user's processes that name /tmp/efs-stage2.
Usage: portwatch.py DRIVER_PID LOG. Logs each (protocol, port, command) once. A TCP listener outside 19300-19399, or a UDP
socket on 17430 or a live-cluster port, is logged as VIOLATION and the driver gets SIGTERM; other UDP sockets are only logged."""
import os
import re
import signal
import subprocess
import sys
import time

LIVE = {17430, 17432, 17433, 17434, 17435, 27432, 27433}


def ours(pid):
    try:
        cmd = open(f'/proc/{pid}/cmdline', 'rb').read().decode(errors='replace')
        return '/tmp/efs-stage2' in cmd + os.readlink(f'/proc/{pid}/cwd')
    except OSError:
        return False


def judge(proto, port):
    if proto == 'tcp':
        return 'ok' if 19300 <= port <= 19399 else 'VIOLATION'
    return 'VIOLATION' if port in LIVE else 'ok' if 19300 <= port <= 19399 else 'udp-outside'


def main():
    assert [judge('tcp', 19300), judge('tcp', 19400), judge('udp', 17430), judge('udp', 40000)] == [
        'ok', 'VIOLATION', 'VIOLATION', 'udp-outside']
    driver, log = int(sys.argv[1]), sys.argv[2]
    seen, rounds, stopped = set(), 0, False
    with open(log, 'a', buffering=1) as f:
        while os.path.isdir(f'/proc/{driver}'):
            rounds += 1
            for line in subprocess.run(['ss', '-H', '-tulnp'], capture_output=True, text=True).stdout.splitlines():
                cols = line.split()
                proto, port = cols[0], int(cols[4].rsplit(':', 1)[1])
                for comm, pid in re.findall(r'\("([^"]+)",pid=(\d+)', line):
                    if (proto, port, comm) not in seen and ours(pid):
                        seen.add((proto, port, comm))
                        verdict = judge(proto, port)
                        f.write(f'{time.strftime("%T")} {verdict} {proto} {cols[4]} {comm} pid {pid}\n')
                        if verdict == 'VIOLATION' and not stopped:
                            os.kill(driver, signal.SIGTERM)
                            stopped = True
            time.sleep(2)
        f.write(f'# driver gone after {rounds} samples, {len(seen)} listeners seen, stopped by watch: {stopped}\n')


if __name__ == '__main__':
    main()
