#!/usr/bin/env python3
"""Exercise published K365 on disposable TCP fault fixtures."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import runpy

from live import BIN, PLAIN, PREFIX, ROOT, send, stop_member


def stage(client, raw):
    source = Path(__file__).parent
    for name in ("fault_client.py", "fault-build.sh"):
        send(client, source / name, f"{ROOT}/{name}")
    text = client.run(f"""
set -e
if ! test -e {ROOT}/fault-build.rc; then
    screen -dmS a11_proof_fault_build bash {ROOT}/fault-build.sh
fi
for i in $(seq 1 300); do test -s {ROOT}/fault-build.rc && break; sleep 1; done
if test "$(cat {ROOT}/fault-build.rc)" != 0; then tail -80 {ROOT}/fault-build.log; exit 1; fi
sha256sum {BIN}/{PREFIX}-a11w-fault/efsd
""", timeout=350)
    (raw / "fault-build.sha256").write_text(text + "\n")



def stage_followup(client, raw):
    source = Path(__file__).parent
    for name in ("fault_client.py", "followup-build.sh", "variants.py", "instrument.py", "protection_census.py"):
        send(client, source / name, f"{ROOT}/{name}")
    text = client.run(f"""
set -e
if ! test -e {ROOT}/followup-build.rc; then
    screen -dmS a11_proof_write_followup_build bash {ROOT}/followup-build.sh
fi
for i in $(seq 1 360); do test -s {ROOT}/followup-build.rc && break; sleep 1; done
if test "$(cat {ROOT}/followup-build.rc)" != 0; then tail -80 {ROOT}/followup-build.log; exit 1; fi
tail -6 {ROOT}/followup-build.log
""", timeout=410)
    (raw / "followup-build.sha256").write_text(text + "\n")

def scenario(client, members, raw, flavor, case, uncapped=False):
    refuse = case == "failed-publication"
    port = (24715 if refuse else 24716) + (2 if flavor == "gate16" else 0)
    slot = "09"
    if uncapped:
        port = 24719 + ("plain", "k365", "gate16").index(flavor)
    label = f"{flavor}-{case}" + ("-uncapped" if uncapped else "")
    if uncapped:
        label += "-census"
    category = "uncapped" if uncapped else "diag"
    trace = "A11_PIECE" if flavor == "plain" else "A11_EARLY"
    tag = "a11_proof_write_" + label
    eps = [f"10.1.223.{i}:{port}" for i in (65, 66, 67)]
    store = f"/data1/{slot}/{tag}"
    logs = f"{ROOT}/{tag}"
    mounts = f"/tmp/efs/mounts/{tag}"
    gate = f"{logs}/refuse"
    server_bin = f"{BIN}/{PREFIX}-a11w-fault/efsd" if refuse else f"{PLAIN}/efsd"
    original = f"$HOME/efs/src/{PREFIX}-a11w-k365/efsd"
    visited = []
    try:
        for member, endpoint in zip(members, eps):
            listen = endpoint if endpoint == eps[0] else f"--join {eps[0]} --listen {endpoint}"
            extra = f"EFS_FAULT_REPORT_REFUSE_FILE={gate}" if refuse else ""
            deploy = (f'mkdir -p "$(dirname {server_bin})"; '
                      f'if test -e {server_bin}; then cmp "{original}" {server_bin}; '
                      f'else install "{original}" {server_bin}; fi') if refuse else ""
            visited.append(member)
            member.run(f"""
set -e
slot=/data1/{slot}
findmnt -nM "$slot"
test -w "$slot"
test -z "$(find "$slot" -mindepth 1 -maxdepth 1 -print -quit)"
test -z "$(ss -ltnH 'sport = :{port}')"
mkdir {logs}
mkdir {store}
printf '%s\n' {store} > {logs}/owned-store
{deploy}
screen -dmS a11_proof_fault_srv bash -c 'export EFS_TRANSPORT=tcp EFS_STORE_ROOT={store} {extra}; exec {server_bin} {listen} {store} --quota 32G --discovery-port 0 > {logs}/member.log 2>&1'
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
screen -dmS a11_proof_fault_writer bash -c 'exec {BIN}/{PREFIX}-a11w-{flavor}-{category}/efs-fuse {" ".join(eps)} {mounts}/writer -f > {logs}/writer.log 2>&1'
for i in $(seq 1 35); do mountpoint -q {mounts}/writer && break; sleep 1; done
mountpoint -q {mounts}/writer
screen -dmS a11_proof_fault_work bash -c 'timeout 180 python3 {ROOT}/fault_client.py {mounts}/writer {logs} {case} write > {logs}/write.log 2>&1; echo $? > {logs}/write.rc'
for i in $(seq 1 20); do test -s {logs}/inode && break; sleep 1; done
cat {logs}/inode
""", timeout=150)
        inode = client.run(f"cat {logs}/inode").strip()
        if not inode.isdecimal():
            raise RuntimeError("missing inode assigned to the dedicated test file")
        if refuse:
            for member in members:
                member.run(f"printf '%s\n' '{inode} 1 once' > {gate}")
        client.run(f"""
set -e
touch {logs}/armed
for i in $(seq 1 20); do test -f {logs}/pause && grep -q '{trace} ino={inode} ' {logs}/writer.log && exit 0; sleep 1; done
tail -30 {logs}/writer.log
exit 1
""")
        if not refuse:
            members[2].run(f"""
set -e
screen -S a11_proof_fault_srv -X quit
for i in $(seq 1 25); do test -z "$(ss -ltnH 'sport = :{port}')" && exit 0; sleep 1; done
exit 1
""")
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
screen -dmS a11_proof_fault_reader bash -c 'exec {PLAIN}/efs-fuse {" ".join(survivors)} {mounts}/reader -f > {logs}/reader.log 2>&1'
for i in $(seq 1 35); do mountpoint -q {mounts}/reader && break; sleep 1; done
mountpoint -q {mounts}/reader
screen -dmS a11_proof_fault_verify bash -c 'timeout 110 python3 {ROOT}/fault_client.py {mounts}/reader {logs} {case} verify > {logs}/verify.log 2>&1; echo $? > {logs}/verify.rc'
for i in $(seq 1 115); do test -s {logs}/verify.rc && break; sleep 1; done
cat {logs}/verify.log
test "$(cat {logs}/verify.rc)" = 0
grep -c 'degraded acknowledgement, fragment' {logs}/writer.log || true
""", timeout=175)
        refused = [
            member.run(f"grep 'host-fault: report record ino={inode} ci=1 refused' {logs}/member.log || true")
            for member in members
        ]
        if refuse and not any(refused):
            raise ValueError("no confirmed injected REPORT refusal")
        if not refuse and int(observed.splitlines()[-1]) == 0:
            raise ValueError("no degraded acknowledgements observed while member was down")
        if uncapped:
            counts = client.run(f"""
set -e
for i in $(seq 1 30); do
    if grep -q 'A11_DEGRADED_TOTAL ' {logs}/writer.log; then break; fi
    sleep 1
done
grep 'A11_DEGRADED_TOTAL ' {logs}/writer.log
EFS_TRANSPORT=tcp timeout 20 {PLAIN}/efs-mgmt status {eps[0]} || true
""", timeout=70)
            if counts.count("A11_DEGRADED_TOTAL ") != 1:
                raise RuntimeError("expected one uncapped degraded acknowledgement counter")
            observed += "\n" + counts
            (raw / f"{label}-status.log").write_text(observed + "\n")
            objects = json.loads(client.run(
                f"python3 {ROOT}/protection_census.py {PLAIN}/efs-mgmt {inode} 3072 {' '.join(survivors)}",
                timeout=160,
            ))
            ranks = [f"{int(inode):020d}"[i:i + 4] for i in range(0, 20, 4)]
            directory = "/".join(ranks)
            paths = {}
            for rank, member in enumerate(members, 1):
                root = f"{store}/data/exports/1/{directory}"
                files = member.run(f"if test -d {root}; then find {root} -type f -printf '%f\\n'; fi")
                paths[rank] = set(files.splitlines())
            missing_stripes = missing_chunks = 0
            for ci, stripe_objects in objects.items():
                chunk_missing = False
                for generation, nodes in stripe_objects:
                    if len(set(nodes)) != 3 or set(nodes) != {1, 2, 3}:
                        raise ValueError(f"unexpected role-placement mapping {ci}: {nodes}")
                    missing = sum(f"{ci}.{role}.{generation}" not in paths[rank]
                                  for role, rank in enumerate(nodes))
                    if missing > 1:
                        raise ValueError(f"multiple absent fragments for {ci}/{generation}")
                    missing_stripes += bool(missing)
                    chunk_missing |= bool(missing)
                missing_chunks += chunk_missing
            evidence = {
                "objects": objects, "files": {rank: sorted(items) for rank, items in paths.items()},
                "degraded_object_stripes": missing_stripes, "degraded_logical_chunks": missing_chunks,
            }
            (raw / f"{label}-physical.json").write_text(json.dumps(evidence))
            observed += f"\nEND_PHYSICAL {missing_stripes} stripes / {missing_chunks} chunks"
        (raw / f"{label}.log").write_text("\n".join([outcome, observed, *refused]) + "\n")
    finally:
        client.run(f"""
set -e
for job in a11_proof_fault_work a11_proof_fault_verify; do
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
            list(pool.map(lambda m: stop_member(m, store, port, "a11_proof_fault_srv", logs), visited))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wrapper")
    ap.add_argument("helper", type=Path)
    ap.add_argument("raw", type=Path)
    ap.add_argument("--uncapped", action="store_true")
    args = ap.parse_args()
    args.raw.mkdir(exist_ok=True)
    connection = runpy.run_path(str(args.helper))["Connection"]
    client = connection(args.wrapper, "fcstor004")
    members = [connection(args.wrapper, h) for h in ("fcstor011", "fcstor012", "fcstor013")]
    try:
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda c: c.run("hostname", 220), [client, *members]))
        if args.uncapped:
            stage_followup(client, args.raw)
            for flavor in ("plain", "k365", "gate16"):
                scenario(client, members, args.raw, flavor, "stopped-member", uncapped=True)
        else:
            stage(client, args.raw)
            for flavor in ("k365", "gate16"):
                for case in ("failed-publication", "stopped-member"):
                    scenario(client, members, args.raw, flavor, case)
    finally:
        for c in [client, *members]:
            c.close()


if __name__ == "__main__":
    main()
