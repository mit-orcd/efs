#!/usr/bin/env python3
"""Exercise the exact #606 largest-piece writer on disposable TCP fixtures."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import runpy

from live import BIN, PLAIN, PREFIX, ROOT, send, stop_member


def stage(client, raw):
    send(client, Path(__file__).with_name("fault_client.py"), f"{ROOT}/fault_client.py")
    writer = client.run(f"sha256sum {BIN}/{PREFIX}-a11w-largest-diag/efs-fuse")
    if not writer.startswith("1fb80d0b5f85f3fca0dae1f76aa7640e596906e57c7cccff5a5117a92a451f8a "):
        raise RuntimeError("fault writer differs from the exact #606 largest-piece diagnostic")
    (raw / "fault-writer.sha256").write_text(writer + "\n")


def scenario(client, members, raw, case):
    refuse = case == "failed-publication"
    port = 24733 if refuse else 24734
    label = f"largest-{case}"
    tag = "a11_mixed_" + label
    eps = [f"10.1.223.{i}:{port}" for i in (65, 66, 67)]
    store = f"/data1/09/{tag}"
    logs = f"{ROOT}/{tag}"
    mounts = f"/tmp/efs/mounts/{tag}"
    gate = f"{logs}/refuse"
    server_bin = f"{BIN}/{PREFIX}-a11w-fault/efsd" if refuse else f"{PLAIN}/efsd"
    expected_server = ("272f0014136464faa832fafe705d2311aa659b9ff43694e8e2c73f0ff36a1439" if refuse
                       else "2a5ca73cb32b9cfdccbaa5ec3db1b6629727ed094d968a069a9b573c28c9b6d9")
    visited = []
    try:
        for member, endpoint in zip(members, eps):
            listen = endpoint if endpoint == eps[0] else f"--join {eps[0]} --listen {endpoint}"
            extra = f"EFS_FAULT_REPORT_REFUSE_FILE={gate}" if refuse else ""
            visited.append(member)
            member.run(f"""
set -e
slot=/data1/09
findmnt -nM "$slot"
test -w "$slot"
test -z "$(find "$slot" -mindepth 1 -maxdepth 1 -print -quit)"
test -z "$(ss -ltnH 'sport = :{port}')"
mkdir {logs}
mkdir {store}
printf '%s\n' {store} > {logs}/owned-store
printf '%s  %s\n' {expected_server} {server_bin} | sha256sum -c -
screen -dmS a11_mixed_fault_srv bash -c 'export EFS_TRANSPORT=tcp EFS_STORE_ROOT={store} {extra}; exec {server_bin} {listen} {store} --quota 32G --discovery-port 0 > {logs}/member.log 2>&1'
for i in $(seq 1 25); do test -n "$(ss -ltnH 'sport = :{port}')" && exit 0; sleep 1; done
exit 1
""")
        client.run(f"""
set -e
mkdir {mounts} {logs}
mkdir {mounts}/writer {mounts}/reader
export EFS_TRANSPORT=tcp
formed=no
for i in $(seq 1 30); do
    for endpoint in {" ".join(eps)}; do
        status=$(timeout 5 {PLAIN}/efs-mgmt raft-status "$endpoint" 2>/dev/null) || continue
        printf '%s\n' "$status" | grep -Eq '^  group 0 hosted=1 role=LEADER ' || continue
        if result=$(timeout 25 {PLAIN}/efs-mgmt raft-mkfs "$endpoint" 2>&1); then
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
screen -dmS a11_mixed_fault_writer bash -c 'exec {BIN}/{PREFIX}-a11w-largest-diag/efs-fuse {" ".join(eps)} {mounts}/writer -f > {logs}/writer.log 2>&1'
for i in $(seq 1 35); do mountpoint -q {mounts}/writer && break; sleep 1; done
mountpoint -q {mounts}/writer
screen -dmS a11_mixed_fault_work bash -c 'timeout 180 python3 {ROOT}/fault_client.py {mounts}/writer {logs} {case} write > {logs}/write.log 2>&1; echo $? > {logs}/write.rc'
for i in $(seq 1 20); do test -s {logs}/inode && break; sleep 1; done
cat {logs}/inode
""", timeout=150)
        inode = client.run(f"cat {logs}/inode").strip()
        if not inode.isdecimal():
            raise RuntimeError("missing inode assigned to the dedicated test file")
        if refuse:
            for member in members:
                member.run(f"printf '%s\n' '{inode} 1 once' > {gate}")
        early = client.run(f"""
set -e
touch {logs}/armed
for i in $(seq 1 20); do if test -f {logs}/pause && grep -m1 'A11_EARLY ino={inode} ' {logs}/writer.log; then exit 0; fi; sleep 1; done
tail -30 {logs}/writer.log
exit 1
""")
        if not refuse:
            stopped = members[2].run(f"""
set -e
screen -S a11_mixed_fault_srv -X quit
for i in $(seq 1 25); do if test -z "$(ss -ltnH 'sport = :{port}')"; then printf 'fcstor013 stopped with port %s closed\n' {port}; exit 0; fi; sleep 1; done
exit 1
""")
        else:
            stopped = ""
        (raw / f"{label}-latch.log").write_text(early + "\n" + stopped + "\n")
        client.run(f"touch {logs}/resume")
        outcome = client.run(f"""
set -e
for i in $(seq 1 110); do test -s {logs}/write.rc && break; sleep 1; done
cat {logs}/write.log
test "$(cat {logs}/write.rc)" = 0
fusermount3 -u {mounts}/writer
""", timeout=125)
        survivors = eps if refuse else eps[:2]
        observed = client.run(f"""
set -e
export EFS_TRANSPORT=tcp
screen -dmS a11_mixed_fault_reader bash -c 'exec {PLAIN}/efs-fuse {" ".join(survivors)} {mounts}/reader -f > {logs}/reader.log 2>&1'
for i in $(seq 1 35); do mountpoint -q {mounts}/reader && break; sleep 1; done
mountpoint -q {mounts}/reader
screen -dmS a11_mixed_fault_verify bash -c 'timeout 110 python3 {ROOT}/fault_client.py {mounts}/reader {logs} {case} verify > {logs}/verify.log 2>&1; echo $? > {logs}/verify.rc'
for i in $(seq 1 115); do test -s {logs}/verify.rc && break; sleep 1; done
cat {logs}/verify.log
test "$(cat {logs}/verify.rc)" = 0
grep -c 'degraded acknowledgement, fragment' {logs}/writer.log || true
""", timeout=175)
        refused = [
            member.run(f"grep 'host-fault: report record ino={inode} ci=1 refused' {logs}/member.log || true")
            for member in members
        ]
        if refuse and sum(len(log.splitlines()) for log in refused) != 1:
            raise ValueError("expected exactly one injected REPORT refusal")
        if not refuse and int(observed.splitlines()[-1]) == 0:
            raise ValueError("no degraded acknowledgements observed while member was down")
        (raw / f"{label}.log").write_text("\n".join([outcome, observed, *refused]) + "\n")
    finally:
        client.run(f"""
set -e
for job in a11_mixed_fault_work a11_mixed_fault_verify; do
    if screen -ls | grep -q "[0-9][.]$job[[:space:]]"; then screen -S "$job" -X quit; fi
done
if test -d {mounts}; then
    for m in {mounts}/writer {mounts}/reader; do
        if mountpoint -q "$m"; then fusermount3 -u "$m"; fi
        rmdir "$m"
    done
    rmdir {mounts}
fi
""")
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda m: stop_member(m, store, port, "a11_mixed_fault_srv", logs), visited))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wrapper")
    ap.add_argument("helper", type=Path)
    ap.add_argument("raw", type=Path)
    args = ap.parse_args()
    args.raw.mkdir(exist_ok=True)
    connection = runpy.run_path(str(args.helper))["Connection"]
    client = connection(args.wrapper, "fcstor004")
    members = [connection(args.wrapper, h) for h in ("fcstor011", "fcstor012", "fcstor013")]
    try:
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda c: c.run("hostname", 220), [client, *members]))
        stage(client, args.raw)
        for case in ("failed-publication", "stopped-member"):
            scenario(client, members, args.raw, case)
    finally:
        for c in [client, *members]:
            c.close()


if __name__ == "__main__":
    main()
