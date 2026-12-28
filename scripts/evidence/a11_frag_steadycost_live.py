#!/usr/bin/env python3
"""Measure pre-pack and settled allocation in consecutive private cohorts."""
import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import runpy
import time

BASE = "dcf100f2bae4"
RUN = "a11_frag_steadycost_1218"
PORT = 23814
LOG = f"/tmp/efs/logs/{BASE}/{RUN}"
BIN = f"/tmp/efs/bin/{BASE}"
STORE = f"/data1/09/{RUN}"
MOUNT = f"/tmp/efs/mounts/{RUN}"
HOSTS = ("fcstor011", "fcstor012", "fcstor013")
ENDPOINTS = tuple(f"10.1.223.{i}:{PORT}" for i in (65, 66, 67))
LENGTHS = (1, 4095, 4096, 4097, 16384, 23552, 115712)


def remote_file(connection, name, source):
    encoded = base64.b64encode(source).decode()
    connection.run(f"printf %s {encoded} | base64 -d > {LOG}/{name}")


def read_members(members):
    with ThreadPoolExecutor() as pool:
        return dict(zip(HOSTS, pool.map(
            lambda c: json.loads(c.run(f"python3 {LOG}/cohort.py scan")), members)))


def observe(members, client, manifest_file):
    mapping = json.loads(client.run(
        f"EFS_TRANSPORT=tcp EFS_MGMT_CHUNKS=64 python3 {LOG}/cohort.py map "
        f"{BIN}/efs-mgmt {manifest_file} {' '.join(ENDPOINTS)}"))
    scans = read_members(members)
    at_ns = int(client.run("python3 -c 'import time; print(time.monotonic_ns())'"))
    return {"at_ns": at_ns, "mapping": mapping, "members": scans}


def bytes_for(manifest, snap):
    ids = {str(row["inode"]) for row in manifest}
    ownership, full_weight, cohort_weight = Counter(), Counter(), Counter()
    for ino, row in snap["mapping"].items():
        ref = row["packed"]
        if ref:
            identity = tuple(ref[:3])
            ownership[identity] += 1
            full_weight[identity] += ref[4] + 72
            if ino in ids:
                cohort_weight[identity] += ref[4] + 72
    counts, roles = {}, Counter()
    result = {}
    for host, scan in snap["members"].items():
        originals = {ino: size for ino, size in scan["chunks"].items() if ino in ids}
        segments = {}
        for key, (allocated, count) in scan["segments"].items():
            sid, gen, group, role = map(int, key.split("/"))
            identity = (sid, gen, group)
            if identity not in cohort_weight:
                continue
            if count is not None:
                counts[identity] = count
            roles[identity, role] += 1
            segments[key] = allocated * cohort_weight[identity] / full_weight[identity]
        result[host] = {"originals": originals, "segments": segments}
    for identity in cohort_weight:
        if counts.get(identity) != ownership[identity]:
            raise ValueError(f"segment {identity} shared outside the axis or role zero absent")
        if any(roles[identity, role] != 1 for role in range(3)):
            raise ValueError(f"segment {identity} is missing a unique role")
    return result


def run_cohort(members, client, raw, length, all_seeded):
    print(f"starting cohort {length}", flush=True)
    before = read_members(members)
    mf = f"{LOG}/manifest-{length}.json"
    client.run(f"""
set -e
screen -dmS a11_frag_cost_seed bash -c 'timeout 90 python3 {LOG}/cohort.py seed {MOUNT} {length} > {mf} 2> {LOG}/{length}.err; echo $? > {LOG}/{length}.rc'
for i in $(seq 1 95); do test -s {LOG}/{length}.rc && break; sleep 1; done
cat {LOG}/{length}.err
test "$(cat {LOG}/{length}.rc)" = 0
""", timeout=120)
    manifest = json.loads(client.run(f"cat {mf}"))
    all_seeded.extend(manifest)
    all_manifest = f"{LOG}/all-through-{length}.json"
    remote_file(client, f"all-through-{length}.json", json.dumps(all_seeded).encode())
    cohort_ids = {str(row["inode"]) for row in manifest}
    expected_packed = length <= 16384
    history = []
    deadline = time.monotonic() + (220 if expected_packed else 10)
    stable = 0
    while True:
        frame = observe(members, client, all_manifest)
        history.append(frame)
        (raw / f"{length}.json").write_text(json.dumps({
            "length": length, "manifest": manifest, "before": before, "history": history
        }, indent=2))
        packed = all(frame["mapping"][ino]["packed"] for ino in cohort_ids)
        ordinary = all(not frame["mapping"][ino]["packed"] for ino in cohort_ids)
        if expected_packed and packed:
            allocated = bytes_for(manifest, frame)
            condition = all(not row["originals"] for row in allocated.values())
        elif not expected_packed and ordinary:
            allocated = bytes_for(manifest, frame)
            condition = all(
                len(row["originals"]) == 16 and set(row["originals"].values()) == {69632}
                for row in allocated.values())
        else:
            condition = False
        stable = stable + 1 if condition else 0
        if stable == 2:
            print(f"settled {length}", flush=True)
            return all_manifest
        if time.monotonic() >= deadline:
            raise TimeoutError(f"cohort {length} did not settle before its deadline")
        time.sleep(2)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wrapper")
    ap.add_argument("helper", type=Path)
    ap.add_argument("raw", type=Path)
    args = ap.parse_args()
    args.raw.mkdir(exist_ok=True)
    connection = runpy.run_path(str(args.helper))["Connection"]
    client = connection(args.wrapper, "fcstor004")
    members = [connection(args.wrapper, h) for h in HOSTS]
    source = Path(__file__).with_name("a11_frag_settled_cohort.py").read_bytes()
    visited = []
    try:
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda c: c.run("hostname", 240), [client, *members]))
        for member, endpoint in zip(members, ENDPOINTS):
            opts = endpoint if endpoint == ENDPOINTS[0] else f"--join {ENDPOINTS[0]} --listen {endpoint}"
            visited.append(member)
            member.run(f"""
set -e
slot=/data1/09
findmnt -nM "$slot"
test -w "$slot"
test -z "$(find "$slot" -mindepth 1 -maxdepth 1 -print -quit)"
test -z "$(ss -ltnH 'sport = :{PORT}')"
printf '%s\n' '56d6e7b6df1cc234cc0f5f55541253a066e81fc6c7692947bc4f469a362459ba  {BIN}/efsd' | sha256sum -c -
mkdir {LOG}
mkdir {STORE}
printf '%s\n' {STORE} > {LOG}/owned-store
screen -dmS a11_frag_cost_srv bash -c 'export EFS_TRANSPORT=tcp EFS_STORE_ROOT={STORE}; exec {BIN}/efsd {opts} {STORE} --quota 16G --discovery-port 0 > {LOG}/member.log 2>&1'
for i in $(seq 1 20); do test -n "$(ss -ltnH 'sport = :{PORT}')" && exit 0; sleep 1; done
exit 1
""")
            remote_file(member, "cohort.py", source)
        client.run(f"""set -e
printf '%s\n' '4a4553eef1796ca0aea4b3761103f8c36a9617cbd57a96d16ec4b8ef59752fa4  {BIN}/efs-fuse' | sha256sum -c -
printf '%s\n' 'd11262fc5091525acc4b61d2eef10d99194320b2f9cfb3928e1c931f947993d1  {BIN}/efs-mgmt' | sha256sum -c -
mkdir {LOG} {MOUNT}
""")
        remote_file(client, "cohort.py", source)
        client.run(f"""
set -e
export EFS_TRANSPORT=tcp
for i in $(seq 1 30); do
    for endpoint in {" ".join(ENDPOINTS)}; do
        status=$(timeout 5 {BIN}/efs-mgmt raft-status "$endpoint" 2>/dev/null) || continue
        printf '%s\n' "$status" | grep -Eq '^  group 0 hosted=1 role=LEADER ' || continue
        timeout 30 {BIN}/efs-mgmt raft-mkfs "$endpoint"
        screen -dmS a11_frag_cost_mount bash -c 'exec {BIN}/efs-fuse {" ".join(ENDPOINTS)} {MOUNT} -f > {LOG}/mount.log 2>&1'
        for j in $(seq 1 45); do mountpoint -q {MOUNT} && exit 0; sleep 1; done
        exit 1
    done
    sleep 1
done
exit 1
""", timeout=180)
        idle_before = read_members(members)
        time.sleep(3)
        idle_after = read_members(members)
        (args.raw / "idle.json").write_text(json.dumps({"before": idle_before, "after": idle_after}, indent=2))
        all_seeded = []
        for length in (23552, 115712, *LENGTHS[:5]):
            all_manifest = run_cohort(members, client, args.raw, length, all_seeded)
        final = observe(members, client, all_manifest)
        for length in LENGTHS:
            row = json.loads((args.raw / f"{length}.json").read_text())
            counts = bytes_for(row["manifest"], final)
            ids = {str(file["inode"]) for file in row["manifest"]}
            if length > 16384:
                if any(final["mapping"][ino]["packed"] for ino in ids) or any(
                    len(entry["originals"]) != 16 or set(entry["originals"].values()) != {69632}
                    for entry in counts.values()
                ):
                    raise ValueError(f"ordinary cohort {length} changed representation or allocation")
            elif any(not final["mapping"][ino]["packed"] for ino in ids):
                raise ValueError(f"packed cohort {length} lost its packed mappings")
            row["late"] = final
            (args.raw / f"{length}.json").write_text(json.dumps(row, indent=2))
    finally:
        try:
            client.run(f"if mountpoint -q {MOUNT}; then fusermount3 -u {MOUNT}; fi; if test -d {MOUNT}; then rmdir {MOUNT}; fi")
        finally:
            with ThreadPoolExecutor() as pool:
                list(pool.map(lambda member: member.run(f"""
set -e
test -r {LOG}/owned-store || exit 0
test "$(cat {LOG}/owned-store)" = {STORE}
if screen -ls | grep -q '[0-9][.]a11_frag_cost_srv[[:space:]]'; then screen -S a11_frag_cost_srv -X quit; fi
for i in $(seq 1 25); do test -z "$(ss -ltnH 'sport = :{PORT}')" && break; sleep 1; done
test -z "$(ss -ltnH 'sport = :{PORT}')"
test "$(realpath {STORE})" = {STORE}
rm -rf -- {STORE}
"""), visited))
            for c in [client, *members]:
                c.close()


if __name__ == "__main__":
    main()
