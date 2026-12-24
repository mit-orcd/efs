#!/usr/bin/env python3
"""Run private, distributed K753 trials using the tracker and ORCD wrapper."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

BOARD = "http://127.0.0.1:8765"
COORD = Path("/Users/mike/git/efs/.claude/coord-scripts")
HEAD, COUNT = sys.argv[1], int(sys.argv[2])
FIRST = int(sys.argv[3]) if len(sys.argv) > 3 else 1
SESSION = os.environ["CODEX_THREAD_ID"]
TAG = f"{HEAD[:12]}-sol-raft-753-01a2a398"
CLIENT = "fcstor004"
SERVERS = ("fcstor005", "fcstor010", "fcstor011")
BASE = f'$HOME/orcd/scratch/efs/{TAG}'
SCRIPT = f'{BASE}/source/scripts/evidence/k753/series.sh'


def local(*args):
    return subprocess.check_output(args, text=True).strip()


def remote(host, command):
    return local(str(COORD / "orcd"), host, command)


def invoke(host, role, run, i, seed, endpoint, placement):
    args = shlex.join((role, HEAD, run, str(i), seed, endpoint, placement))
    return remote(host, f'bash "{SCRIPT}" {args}')


def until(host, command, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        answer = remote(host, command)
        if answer:
            return answer
        time.sleep(3)
    raise TimeoutError(f"{host}: timed out checking {command}")


def release(host):
    data = json.dumps({"session_id": SESSION, "host": host})
    reply = json.loads(local("curl", "-fsS", "-H", "Content-Type: application/json",
                             "--data-binary", data, f"{BOARD}/api/release"))
    assert any(row["host"] == host for row in reply["released"]), reply
    print("Released", host, flush=True)


def capacity(host, addr, is_client):
    addr_prefix = shlex.quote(addr + "/")
    command = (
        f"test \"$(hostname -s)\" = {host}; "
        f"ip -4 -o addr show | grep -F {addr_prefix} >/dev/null; "
        f'test -d "{BASE}/source"; test -x "{BASE}/source/efsd"; '
        'nproc; cat /proc/loadavg; awk \'/^MemAvailable:/ {print $2}\' /proc/meminfo; '
    )
    if is_client:
        command += "test -c /dev/fuse; test -w /dev/fuse; test -d /tmp/efs/mounts; "
    else:
        command += "test \"$(findmnt -n -o TARGET -T /data1/01)\" = /data1/01; df -Pk /data1/01 | awk 'NR == 2 {print $4}'; "
    command += "command -v screen"
    lines = remote(host, "set -e; " + command).splitlines()
    print(f"{host} capacity: {lines}", flush=True)
    cpu, load, mem = int(lines[0]), float(lines[1].split()[0]), int(lines[2])
    if load >= cpu or mem < 8 * 1024 * 1024:
        raise RuntimeError(f"{host} lacks CPU or memory headroom")
    if not is_client and int(lines[3]) < (COUNT + 1) * 16 * 1024 * 1024:
        raise RuntimeError(f"{host} lacks space for retained member stores")


def one_trial(number, endpoints):
    run = f"run-{number:03}"
    seed = endpoints[0]
    placement = f"{(number - 1) % 3 + 1},{number % 3 + 1}"
    remote(CLIENT, f'mkdir "{BASE}/{run}" "{BASE}/{run}/nodes"')
    started = []
    client_active = False
    try:
        for i, (server, endpoint) in enumerate(zip(SERVERS, endpoints), 1):
            invoke(server, "member-start", run, i, seed, endpoint, placement)
            started.append((i, server, endpoint))
            if i == 1:
                until(server, f'grep -m1 -F "raft-host: up " "{BASE}/{run}/nodes/n{i}.log" 2>/dev/null || true', 30)
        invoke(CLIENT, "client-start", run, 0, seed, ",".join(endpoints), placement)
        client_active = True
        status = until(CLIENT, f'if test -f "{BASE}/{run}/client.rc"; then cat "{BASE}/{run}/client.rc"; fi', 910)
        logfile = f'{BASE}/{run}/workload.log'
        print(remote(CLIENT, f'grep -E "^(VERDICT|K753)" "{logfile}" || true'), flush=True)
        prefix = f"/tmp/efs/mounts/{TAG}-{run}/work/"
        mounts = remote(CLIENT, f"awk '$2 ~ \"^{prefix}\" {{print $2}}' /proc/mounts")
        if mounts:
            raise RuntimeError(f"active mounts under our run: {mounts}")
        client_active = False
        print(f"{run}: client rc={status}", flush=True)
        return int(status)
    finally:
        if client_active:
            raise RuntimeError(f"{run}: client cleanup is unconfirmed. Preserve host grants.")
        errors = []
        for i, server, endpoint in started:
            try:
                status = invoke(server, "member-stop", run, i, seed, endpoint, placement)
                print(f"{run}: {server} member rc={status}", flush=True)
            except subprocess.CalledProcessError as error:
                errors.append(f"{server}: {error}")
        if errors:
            raise RuntimeError(f"{run}: member cleanup is unconfirmed: {errors}. Preserve host grants.")


def main():
    grants = []
    preserve = False
    try:
        addresses = {}
        for host in (CLIENT, *SERVERS):
            receipt = json.loads(local(str(COORD / "checkout.sh"), SESSION, "sol-raft #753",
                                       "Private natural-election verification", host, "cluster"))
            grants.append(host)
            assert receipt["cluster"] is None and receipt["activity"] == "cluster", receipt
            addresses[host] = receipt["hosts"][0]["tcp_addr"]
            print(f"Granted {host}: {addresses[host]}", flush=True)
        for host, addr in addresses.items():
            capacity(host, addr, host == CLIENT)
        endpoints = [f"{addresses[host]}:{24530 + i}" for i, host in enumerate(SERVERS, 1)]
        print(f"head={HEAD} client={CLIENT} servers={endpoints}", flush=True)
        for number in range(FIRST, FIRST + COUNT):
            status = one_trial(number, endpoints)
            if status:
                return status
        return 0
    except RuntimeError as error:
        preserve = "Preserve host grants." in str(error)
        raise
    finally:
        if not preserve:
            for host in reversed(grants):
                release(host)


if __name__ == "__main__":
    sys.exit(main())
