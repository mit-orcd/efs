#!/usr/bin/env python3
"""Stage 2 readiness shake-out: every 2 s, the listening sockets of this user's processes that name /tmp/efs-stage2.
Usage: portwatch.py DRIVER_PID LOG [confined|loopback]. Logs each (protocol, address, command) once. A TCP or UDP listener on
17430-17435 or 27432/27433 is a VIOLATION and the driver gets SIGTERM; with `confined` (a group with a port option) so is a
TCP listener outside 19300-19399; with `loopback` (group G) so is any listener off 127.0.0.0/8 and ::1, except an efsd's
wildcard UDP socket on an ephemeral port (test_k33_autoid's discovery). It only detects: it sees what is listening at a sample."""
import os
import re
import signal
import subprocess
import sys
import time

LIVE = {*range(17430, 17436), 27432, 27433}


def ours(pid):
    try:  # the environment too: a test's process may name no path of ours, but it inherits the run's TMPDIR
        text = ''.join(open(f'/proc/{pid}/{n}', 'rb').read().decode(errors='replace') for n in ('cmdline', 'environ'))
        return '/tmp/efs-stage2' in text + os.readlink(f'/proc/{pid}/cwd')
    except OSError:
        return False


def judge(proto, local, comm, mode):
    host, port = local.rsplit(':', 1)
    port = int(port)
    if port in LIVE or (mode == 'confined' and proto == 'tcp' and not 19300 <= port <= 19399):
        return 'VIOLATION'
    if mode == 'loopback' and not (host.startswith('127.') or host == '[::1]'):
        if not (proto == 'udp' and host == '0.0.0.0' and comm == 'efsd' and 32768 <= port <= 60999):
            return 'VIOLATION'
    return 'ok'


def main():
    for want, *case in (('ok', 'tcp', '0.0.0.0:40000', 'efsd', ''), ('VIOLATION', 'tcp', '127.0.0.1:40000', 'efsd', 'confined'),
                        ('ok', 'tcp', '127.0.0.1:19300', 'efsd', 'confined'), ('ok', 'udp', '0.0.0.0:40000', 'efsd', 'confined'),
                        ('VIOLATION', 'udp', '0.0.0.0:17430', 'efsd', ''), ('VIOLATION', 'tcp', '127.0.0.1:17431', 'efsd', ''),
                        ('VIOLATION', 'tcp', '127.0.0.1:27433', 'efsd', 'loopback'), ('ok', 'tcp', '127.0.0.2:40000', 'efsd', 'loopback'),
                        ('ok', 'tcp', '[::1]:40000', 'x', 'loopback'), ('VIOLATION', 'tcp', '0.0.0.0:40000', 'efsd', 'loopback'),
                        ('VIOLATION', 'tcp', '10.1.2.3:40000', 'x', 'loopback'), ('VIOLATION', 'tcp', '*:40000', 'x', 'loopback'),
                        ('ok', 'udp', '0.0.0.0:40000', 'efsd', 'loopback'), ('VIOLATION', 'udp', '0.0.0.0:40000', 'python3', 'loopback'),
                        ('VIOLATION', 'udp', '0.0.0.0:20000', 'efsd', 'loopback'), ('VIOLATION', 'udp', '10.1.2.3:40000', 'efsd', 'loopback')):
        assert judge(*case) == want, (want, case)
    driver, log, mode = int(sys.argv[1]), sys.argv[2], ''.join(sys.argv[3:])
    assert mode in ('', 'confined', 'loopback'), mode
    seen, rounds, stopped = set(), 0, False
    with open(log, 'a', buffering=1) as f:
        while os.path.isdir(f'/proc/{driver}'):
            rounds += 1
            for line in subprocess.run(['ss', '-H', '-tulnp'], capture_output=True, text=True).stdout.splitlines():
                cols = line.split()
                proto, local = cols[0], cols[4]
                for comm, pid in re.findall(r'\("([^"]+)",pid=(\d+)', line):
                    if (proto, local, comm) not in seen and ours(pid):
                        seen.add((proto, local, comm))
                        verdict = judge(proto, local, comm, mode)
                        f.write(f'{time.strftime("%T")} {verdict} {proto} {cols[4]} {comm} pid {pid}\n')
                        if verdict == 'VIOLATION' and not stopped:
                            os.kill(driver, signal.SIGTERM)
                            stopped = True
            time.sleep(2)
        f.write(f'# driver gone after {rounds} samples, {len(seen)} listeners seen, stopped by watch: {stopped}\n')


if __name__ == '__main__':
    main()
