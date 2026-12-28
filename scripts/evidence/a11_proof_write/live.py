#!/usr/bin/env python3
"""Own one proof phase on the checked-out four-host fixture."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import runpy
import time

PREFIX = "7255fc82bc37"
ROOT = f"/tmp/efs/logs/{PREFIX}/a11_proof_write_1218"
BIN = "/tmp/efs/bin"
PLAIN = f"{BIN}/{PREFIX}-a11w-plain"


def send(c, local, remote):
    encoded = base64.b64encode(local.read_bytes()).decode()
    c.run(f"printf %s {encoded} | base64 -d > {remote}")


def stage(client, raw):
    runner = Path(__file__).parent
    for path in ("bench.py", "instrument.py", "diag-build.sh"):
        send(client, runner / path, f"{ROOT}/{path}")
    check = client.run(f"""
set -e
for i in $(seq 1 600); do test -s {ROOT}/build.rc && break; sleep 1; done
if test "$(cat {ROOT}/build.rc)" != 0; then tail -60 {ROOT}/build.log; exit 1; fi
if ! test -e {ROOT}/diag-build.rc; then
    screen -dmS a11_proof_write_diag bash {ROOT}/diag-build.sh
fi
for i in $(seq 1 240); do test -s {ROOT}/diag-build.rc && break; sleep 1; done
if test "$(cat {ROOT}/diag-build.rc)" != 0; then tail -60 {ROOT}/diag-build.log; exit 1; fi
sha256sum {BIN}/{PREFIX}-a11w-*/*
""", timeout=900)
    (raw / "builds.sha256").write_text(check + "\n")


def start_member(member, store, logs, ip, seed, transport, port, script_name):
    listen = ip if ip == seed else f"--join {seed} --listen {ip}"
    member.run(f"""
set -e
slot=$(dirname {store})
findmnt -nM "$slot"
test -w "$slot"
test -z "$(find "$slot" -mindepth 1 -maxdepth 1 -print -quit)"
test -z "$(ss -ltnH 'sport = :{port}')"
mkdir -p {logs} {PLAIN}
test ! -e {logs}/owned-store
mkdir {store}
printf '%s\n' {store} > {logs}/owned-store
src=$HOME/efs/src/{PREFIX}-a11w-plain/efsd
if test -e {PLAIN}/efsd; then cmp "$src" {PLAIN}/efsd; else install "$src" {PLAIN}/efsd; fi
sha256sum {PLAIN}/efsd
screen -dmS {script_name} bash -c 'export EFS_TRANSPORT={transport} EFS_RDMA_DEV=mlx5_2 EFS_STORE_ROOT={store}; exec {PLAIN}/efsd {listen} {store} --quota 256G --discovery-port 0 > {logs}/member.log 2>&1'
for i in $(seq 1 25); do test -n "$(ss -ltnH 'sport = :{port}')" && exit 0; sleep 1; done
tail -40 {logs}/member.log
exit 1
""")


def stop_member(member, store, port, script_name, logs):
    member.run(f"""
set -e
test -r {logs}/owned-store || exit 0
test "$(cat {logs}/owned-store)" = {store}
if screen -ls | grep -q '[0-9][.]{script_name}[[:space:]]'; then screen -S {script_name} -X quit; fi
for i in $(seq 1 30); do test -z "$(ss -ltnH 'sport = :{port}')" && break; sleep 1; done
test -z "$(ss -ltnH 'sport = :{port}')"
if test -e {store}; then
    test "$(realpath {store})" = {store}
    "$HOME/bin/edelete" --force --delete {store}
    test ! -e {store}
fi
""")


def matrix(client, members, raw, transport, phases, group, attempt):
    port = 24711 if transport == "tcp" else 24712
    subnet = "10.1.223" if transport == "tcp" else "172.16.223"
    slot = "09" if transport == "tcp" else "10"
    endpoints = [f"{subnet}.{suffix}:{port}" for suffix in (65, 66, 67)]
    run = f"a11_proof_write_{group}_{transport}_{attempt}"
    store = f"/data1/{slot}/{run}"
    mounts = f"/tmp/efs/mounts/{run}"
    logs = f"{ROOT}/{run}"
    server_screen = "a11_proof_write_srv"
    client_screen = "a11_proof_write_client"
    visited = []
    try:
        for member, endpoint in zip(members, endpoints):
            visited.append(member)
            start_member(member, store, logs, endpoint, endpoints[0], transport, port, server_screen)
        script = f"""
set -e
export EFS_RDMA_DEV=mlx5_2 EFS_TRANSPORT={transport}
trap 'echo $? > {logs}/suite.rc' EXIT
exec > {logs}/suite.log 2>&1
formed=no
for wait in $(seq 1 35); do
    for endpoint in {" ".join(endpoints)}; do
        status=$(timeout 5 {PLAIN}/efs-mgmt raft-status "$endpoint" 2>/dev/null) || continue
        printf '%s\n' "$status" | grep -Eq '^  group 0 hosted=1 role=LEADER ' || continue
        if result=$(timeout 15 {PLAIN}/efs-mgmt raft-mkfs "$endpoint" 2>&1); then
            printf '%s\n' "$result"
            formed=yes
            break 2
        fi
        printf '%s\n' "$result"
        printf '%s\n' "$result" | grep -q 'raft-mkfs rc=-15 ' || exit 1
    done
    sleep 1
done
test "$formed" = yes
for phase in {" ".join(phases)}; do
    timeout 7200 python3 {ROOT}/bench.py {transport} "$phase" {PREFIX} {BIN} {logs} {mounts} {" ".join(endpoints)}
done
"""
        client.run(f"set -e; mkdir {mounts} {logs}")
        encoded = base64.b64encode(script.encode()).decode()
        client.run(f"set -e; printf %s {encoded} | base64 -d > {logs}/suite.sh; screen -dmS {client_screen} bash {logs}/suite.sh")
        deadline = time.monotonic() + 14400
        last = ""
        while True:
            result = client.run(
                f"tail -5 {logs}/suite.log 2>/dev/null || true; "
                f"""test ! -s {logs}/suite.rc || printf '\nSUITE_RC %s\n' "$(cat {logs}/suite.rc)" """
            )
            if result != last:
                print(transport, result, flush=True)
                last = result
            if "SUITE_RC" in result:
                break
            if time.monotonic() > deadline:
                raise TimeoutError(f"{transport}: matrix deadline reached")
            time.sleep(25)
        for phase in phases:
            content = client.run(f"if test -f {logs}/{phase}.jsonl; then cat {logs}/{phase}.jsonl; fi")
            (raw / f"{transport}-{group}-{phase}.jsonl").write_text(content + "\n")
        if not result.rstrip().endswith("SUITE_RC 0"):
            full = client.run(f"tail -100 {logs}/suite.log")
            (raw / f"{transport}-{group}-failure.log").write_text(full + "\n")
            raise RuntimeError(f"{transport}: matrix failed: {result}")
    finally:
        client.run(f"""
set -e
if screen -ls | grep -q '[0-9][.]{client_screen}[[:space:]]'; then screen -S {client_screen} -X quit; fi
if test -d {mounts}; then
    for m in {mounts}/*; do
        test -d "$m" || continue
        if mountpoint -q "$m"; then fusermount3 -u "$m"; fi
        rmdir "$m"
    done
    rmdir {mounts}
fi
""")
        with ThreadPoolExecutor() as pool:
            tasks = [
                pool.submit(stop_member, member, store, port, server_screen, logs)
                for member in visited
            ]
            for task in tasks:
                task.result()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wrapper")
    ap.add_argument("helper", type=Path)
    ap.add_argument("raw", type=Path)
    ap.add_argument("group", choices=("first4", "first16", "diag16", "decision", "rest", "largest"))
    ap.add_argument("transports", nargs="+", choices=("tcp", "rdma"))
    ap.add_argument("--attempt", type=int, default=2)
    args = ap.parse_args()
    args.raw.mkdir(exist_ok=True)
    connection = runpy.run_path(str(args.helper))["Connection"]
    client = connection(args.wrapper, "fcstor004")
    members = [connection(args.wrapper, h) for h in ("fcstor011", "fcstor012", "fcstor013")]
    try:
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda c: c.run("hostname", 220), [client, *members]))
        stage(client, args.raw)
        phases = {"first4": ("first4", "diag"), "first16": ("first16",),
                  "diag16": ("diag16",), "decision": ("decision", "diag-decision"),
                  "rest": ("priority",), "largest": ("largest", "diag-largest")}[args.group]
        for transport in args.transports:
            matrix(client, members, args.raw, transport, phases, args.group, args.attempt)
    finally:
        for c in [client, *members]:
            c.close()


if __name__ == "__main__":
    main()
