#!/usr/bin/env python3
"""Stage 2 readiness shake-out: every 2 s, the listening sockets of this user's processes that name /tmp/efs-stage2.
Usage: portwatch.py DRIVER_PID LOG [confined]. Logs each (protocol, port, command) once. A TCP or UDP listener on 17430-17435
or 27432/27433 is a VIOLATION and the driver gets SIGTERM; with `confined` (a group with a port option) so is a TCP listener
outside 19300-19399. It only detects: it sees what is listening at a sample."""
import os
import re
import signal
import subprocess
import sys
import time

LIVE = {*range(17430, 17436), 27432, 27433}


def ours(pid):
    try:
        cmd = open(f'/proc/{pid}/cmdline', 'rb').read().decode(errors='replace')
        return '/tmp/efs-stage2' in cmd + os.readlink(f'/proc/{pid}/cwd')
    except OSError:
        return False


def judge(proto, port, confined):
    if port in LIVE or (confined and proto == 'tcp' and not 19300 <= port <= 19399):
        return 'VIOLATION'
    return 'ok'


def main():
    assert [judge('tcp', 40000, False), judge('tcp', 40000, True), judge('tcp', 19300, True), judge('udp', 40000, True),
            judge('udp', 17430, False), judge('tcp', 17431, False), judge('tcp', 27433, False)] == [
        'ok', 'VIOLATION', 'ok', 'ok', 'VIOLATION', 'VIOLATION', 'VIOLATION']
    driver, log, confined = int(sys.argv[1]), sys.argv[2], sys.argv[3:] == ['confined']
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
                        verdict = judge(proto, port, confined)
                        f.write(f'{time.strftime("%T")} {verdict} {proto} {cols[4]} {comm} pid {pid}\n')
                        if verdict == 'VIOLATION' and not stopped:
                            os.kill(driver, signal.SIGTERM)
                            stopped = True
            time.sleep(2)
        f.write(f'# driver gone after {rounds} samples, {len(seen)} listeners seen, stopped by watch: {stopped}\n')


if __name__ == '__main__':
    main()
