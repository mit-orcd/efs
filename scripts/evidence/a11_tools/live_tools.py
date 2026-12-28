#!/usr/bin/env python3
"""Own one proof phase on the checked-out four-host fixture."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import runpy
import re
import subprocess
import time
import urllib.request

BIN = "/tmp/efs/bin"


def send(connection, local, remote):
    encoded = base64.b64encode(local.read_bytes()).decode()
    connection.run(f"printf %s {encoded} | base64 -d > {remote}")


def stage(client, args, root):
    runner = Path(__file__).parent
    client.run(f"set -e; mkdir -p $(dirname {root}); mkdir {root}")
    for name in ("bench.py", "tools_bench.py", "inputs.py", "instrument_io.py",
                 "variants.py", "k365.diff", "build_tools.sh", "read_tools.py"):
        send(client, runner / name, f"{root}/{name}")
    for name in ("part-a.diff", "a11_buffered_probe.c"):
        send(client, runner / "read-provenance" / name, f"{root}/{name}")
    with args.archive.open("rb") as archive:
        subprocess.run([args.wrapper, "fcstor004", f"set -o noclobber; cat > {root}/source.tar.gz"],
                       stdin=archive, check=True, timeout=240)
    client.run(f"""
set -e
for tool in cp dd tar sync; do "$tool" --version | head -1; done > {root}/versions.log
test "$(grep -Ec 'GNU|coreutils' {root}/versions.log)" -eq 4
screen -dmS a11_tools_build bash {root}/build_tools.sh {args.base} {root}
""")
    for _ in range(90):
        state = client.run(f"if test -s {root}/build.rc; then cat {root}/build.rc; fi")
        if state.strip():
            if state.strip() != "0":
                log = client.run(f"tail -120 {root}/build.log")
                (args.raw / "build-failed.log").write_text(log + "\n")
                raise RuntimeError(f"client build failed: {state}")
            break
        time.sleep(10)
    else:
        raise TimeoutError("private build did not finish")
    for filename in ("builds.sha256", "versions.log"):
        (args.raw / filename).write_text(client.run(f"cat {root}/{filename}") + "\n")
    client.run(f"""
screen -dmS a11_tools_inputs bash -c 'set -e; trap "echo \\$? > {root}/inputs.rc" EXIT; exec > {root}/inputs.log 2>&1; python3 {root}/inputs.py {root}/inputs; python3 {root}/read_tools.py prepare {root}/read-input {root}/read-manifest.json'
""")
    for _ in range(120):
        state = client.run(f"if test -s {root}/inputs.rc; then cat {root}/inputs.rc; fi")
        if state.strip():
            if state.strip() != "0":
                raise RuntimeError(client.run(f"cat {root}/inputs.log"))
            break
        time.sleep(3)
    else:
        raise TimeoutError("private input generation did not finish")
    (args.raw / "input-manifest.json").write_text(client.run(f"cat {root}/inputs/manifest.json"))
    (args.raw / "read-manifest.json").write_text(client.run(f"cat {root}/read-manifest.json"))


def start_member(member, store, logs, ip, seed, transport, port, script_name, plain, source, digest):
    listen = ip if ip == seed else f"--join {seed} --listen {ip}"
    member.run(f"""
set -e
slot=$(dirname {store})
findmnt -nM "$slot"
test -w "$slot"
test -z "$(ls -A "$slot")"
test -z "$(ss -ltnH 'sport = :{port}')"
mkdir -p {logs} {plain}
test ! -e {logs}/owned-store
mkdir {store}
printf '%s\n' {store} > {logs}/owned-store
if test -e {plain}/efsd; then cmp {source} {plain}/efsd; else install {source} {plain}/efsd; fi
printf '%s  %s\n' {digest} {plain}/efsd | sha256sum -c -
screen -dmS {script_name} bash -c 'export EFS_TRANSPORT={transport} EFS_RDMA_DEV=mlx5_2 EFS_STORE_ROOT={store}; exec {plain}/efsd {listen} {store} --quota 256G --discovery-port 0 > {logs}/member.log 2>&1'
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


def matrix(client, members, args, transport, root, plain, source, digest):
    port = 24741 if transport == "tcp" else 24742
    subnet = "10.1.223" if transport == "tcp" else "172.16.223"
    slot = "09" if transport == "tcp" else "10"
    endpoints = [f"{subnet}.{suffix}:{port}" for suffix in (65, 66, 67)]
    run = f"a11_tools_{transport}_{args.attempt}"
    store = f"/data1/{slot}/{run}"
    mounts = f"/tmp/efs/mounts/{run}"
    logs = f"{root}/{run}"
    server_screen = "a11_tools_srv"
    client_screen = "a11_tools_client"
    visited = []
    try:
        for member, endpoint in zip(members, endpoints):
            visited.append(member)
            start_member(member, store, logs, endpoint, endpoints[0], transport, port, server_screen, plain, source, digest)
        script = f"""
set -e
export EFS_RDMA_DEV=mlx5_2 EFS_TRANSPORT={transport}
trap 'echo $? > {logs}/suite.rc' EXIT
exec > {logs}/suite.log 2>&1
formed=no
for wait in $(seq 1 35); do
    for endpoint in {" ".join(endpoints)}; do
        status=$(timeout 5 {plain}/efs-mgmt raft-status "$endpoint" 2>/dev/null) || continue
        printf '%s\n' "$status" | grep -Eq '^  group 0 hosted=1 role=LEADER ' || continue
        if result=$(timeout 15 {plain}/efs-mgmt raft-mkfs "$endpoint" 2>&1); then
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
timeout 10800 python3 {root}/tools_bench.py --transport {transport} --source {root}/inputs \
    --mounts {mounts}/client --logs {logs}/arms --mgmt {plain}/efs-mgmt \
    --timed {plain}/efs-fuse {plain.removesuffix("-plain")}-gate16/efs-fuse {plain.removesuffix("-plain")}-largest/efs-fuse \
    --diag {plain}-diag/efs-fuse {plain.removesuffix("-plain")}-gate16-diag/efs-fuse {plain.removesuffix("-plain")}-largest-diag/efs-fuse \
    --cells {" ".join(args.cells)} -- {" ".join(endpoints)}
timeout 180 python3 {root}/read_tools.py seed-export {root}/read-input {mounts}/read-seed \
    {plain}/efs-fuse {logs}/read-seed.log {run}-read-source {" ".join(endpoints)}
timeout 7200 python3 {root}/read_tools.py measure --transport {transport} --source {run}-read-source \
    --manifest {root}/read-manifest.json --mounts {mounts}/read-client --output {logs}/read-arms \
    --mgmt {plain}/efs-mgmt --timed {plain}/efs-fuse {plain.removesuffix("-plain")}-part-a/efs-fuse \
    --diag {plain}-hist/efs-fuse {plain.removesuffix("-plain")}-part-a-hist/efs-fuse -- {" ".join(endpoints)}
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
        content = client.run(f"if test -f {logs}/arms/tools.jsonl; then cat {logs}/arms/tools.jsonl; fi")
        (args.raw / f"{transport}-tools.jsonl").write_text(content + "\n")
        for local, name in (("read-tools.jsonl", "read-tools.jsonl"), ("read-versions.json", "versions.json")):
            result_path = f"{logs}/read-arms/{name}"
            content = client.run(f"if test -f {result_path}; then cat {result_path}; fi")
            if content.strip():
                (args.raw / f"{transport}-{local}").write_text(content + "\n")
        if not result.rstrip().endswith("SUITE_RC 0"):
            full = client.run(f"tail -100 {logs}/suite.log")
            (args.raw / f"{transport}-failure.log").write_text(full + "\n")
            raise RuntimeError(f"{transport}: matrix failed: {result}")
    finally:
        try:
            client.run(f"""
set -e
if screen -ls | grep -q '[0-9][.]{client_screen}[[:space:]]'; then screen -S {client_screen} -X quit; fi
if test -d {mounts}; then
    for m in {mounts}/client {mounts}/read-client {mounts}/read-seed; do
        test -d "$m" || continue
        for leaf in "$m"/*; do
            test -d "$leaf" || continue
            if mountpoint -q "$leaf"; then fusermount3 -u "$leaf"; fi
            rmdir "$leaf"
        done
        if mountpoint -q "$m"; then fusermount3 -u "$m"; fi
        rmdir "$m"
    done
    rmdir {mounts}
fi
""")
        finally:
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
    ap.add_argument("session_id")
    ap.add_argument("base")
    ap.add_argument("archive", type=Path)
    ap.add_argument("transports", nargs="+", choices=("tcp", "rdma"))
    ap.add_argument("--attempt", type=int, default=1)
    ap.add_argument("--reuse-stage", type=int, metavar="ATTEMPT",
                    help="reuse a completed, hash-verified private build and input stage")
    ap.add_argument("--cells", nargs="+", default=("cp", "cp-fsync", "cp-mount", "cp-mount-fsync",
                    "dd-64K", "dd-64K-fsync", "dd-100K", "dd-100K-fsync", "dd-1M", "dd-1M-fsync", "tar"))
    args = ap.parse_args()
    if not re.fullmatch(r"[a-f0-9]{40}", args.base):
        ap.error("expected the pinned 40-hex base")
    hosts = ("fcstor004", "fcstor011", "fcstor012", "fcstor013")
    with urllib.request.urlopen("http://127.0.0.1:8765/api/held", timeout=10) as response:
        held = json.load(response)
    owned = {row["host"] for row in held if row["session_id"] == args.session_id
             and row["agent"] == "sol-frag" and row["purpose"].startswith("A11-TOOLS")}
    if not set(hosts) <= owned:
        ap.error(f"missing named A11-TOOLS tracker reservations: {sorted(set(hosts) - owned)}")
    args.raw.mkdir(exist_ok=True)
    short = args.base[:12]
    stage_attempt = args.reuse_stage if args.reuse_stage is not None else args.attempt
    root = f"/tmp/efs/logs/{short}/a11_tools_1218_{stage_attempt}"
    plain = f"{BIN}/{short}-a11tools-plain"
    source = f"$HOME/efs/src/{short}-a11tools-plain/efsd"
    connection = runpy.run_path(str(args.helper))["Connection"]
    client = connection(args.wrapper, "fcstor004")
    members = [connection(args.wrapper, h) for h in ("fcstor011", "fcstor012", "fcstor013")]
    try:
        with ThreadPoolExecutor() as pool:
            observed = list(pool.map(lambda c: c.run("hostname", 220), [client, *members]))
        if tuple(name.strip().split(".")[0] for name in observed) != hosts:
            raise RuntimeError(f"unexpected host identity: {observed}")
        preflight = {}
        for host, connection in zip(hosts, [client, *members]):
            evidence = []
            if "rdma" in args.transports:
                rdma = connection.run("cat /sys/class/infiniband/mlx5_2/ports/1/state")
                if not rdma.rstrip().endswith("ACTIVE"):
                    raise RuntimeError(f"mlx5_2 inactive on {host}")
                evidence.append(rdma)
            if host != "fcstor004":
                for transport in args.transports:
                    slot = "/data1/09" if transport == "tcp" else "/data1/10"
                    evidence.append(connection.run(f'set -e; findmnt -nM {slot}; test -w {slot}; test -z "$(ls -A {slot})"'))
            preflight[host] = evidence
        receipt = "fixture-preflight.json" if args.reuse_stage is None else f"fixture-preflight-{args.attempt}.json"
        (args.raw / receipt).write_text(json.dumps(preflight, indent=2) + "\n")
        if args.reuse_stage is None:
            stage(client, args, root)
        else:
            proof = client.run(f"""
set -e
test "$(cat {root}/build.rc)" = 0
test "$(cat {root}/inputs.rc)" = 0
sha256sum -c {root}/builds.sha256
""")
            (args.raw / "reused-builds-verification.txt").write_text(proof + "\n")
        digest = client.run(f"sha256sum {plain}/efsd").split()[0]
        for transport in args.transports:
            matrix(client, members, args, transport, root, plain, source, digest)
    finally:
        for c in [client, *members]:
            c.close()


if __name__ == "__main__":
    main()
