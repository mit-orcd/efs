#!/usr/bin/env python3
"""Verify settled packed and ordinary representations around cold degraded reads."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import select
import shlex
import subprocess
import time
import uuid

RUN = "a11_frag_settled_1218"
LOG = f"/tmp/efs/logs/dcf100f2bae4/{RUN}"
BIN = "/tmp/efs/bin/dcf100f2bae4"
MOUNT = f"/tmp/efs/mounts/{RUN}/reader"
STORE = f"/data1/09/{RUN}"
HOSTS = ("fcstor011", "fcstor012", "fcstor013")
ENDPOINTS = tuple(f"10.1.223.{i}:23813" for i in (65, 66, 67))


class Connection:
    """One existing-wrapper session so successive probes can reuse the same login."""

    def __init__(self, wrapper, host):
        self.host = host
        self.child = subprocess.Popen(
            [wrapper, host, "bash -s"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        self.pending = b""

    def run(self, command, timeout=90):
        marker = ("A11_END_" + uuid.uuid4().hex + " ").encode()
        encoded = base64.b64encode(command.encode()).decode()
        line = (
            f"bash -c \"$(printf '%s' {shlex.quote(encoded)} | base64 -d)\" 2>&1; "
            f"printf '\\n{marker.decode()}%s\\n' \"$?\"\n"
        )
        self.child.stdin.write(line.encode())
        self.child.stdin.flush()
        until = time.monotonic() + timeout
        while True:
            start = self.pending.find(b"\n" + marker)
            if start >= 0:
                end = self.pending.find(b"\n", start + 1)
                if end >= 0:
                    output = self.pending[:start].decode(errors="replace")
                    status = int(self.pending[start + 1 + len(marker):end])
                    self.pending = self.pending[end + 1:]
                    if status != 0:
                        raise RuntimeError(f"{self.host} rc={status}: {output}")
                    return output
            ready, _, _ = select.select([self.child.stdout], [], [], max(0, until - time.monotonic()))
            if not ready:
                raise TimeoutError(f"{self.host}: {command[:100]}")
            data = os.read(self.child.stdout.fileno(), 65536)
            if not data:
                raise RuntimeError(f"{self.host}: wrapper exited: {self.pending!r}")
            self.pending += data

    def close(self):
        self.child.stdin.close()
        try:
            self.child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.child.terminate()
            self.child.wait(timeout=10)


def capture(client, raw, label, endpoints, wait=0):
    result = client.run(
        f"EFS_TRANSPORT=tcp EFS_MGMT_CHUNKS=64 python3 {LOG}/map.py "
        f"{LOG}/manifest {BIN}/efs-mgmt {' '.join(endpoints)} --wait {wait}",
        timeout=wait + 100,
    )
    (raw / f"{label}.json").write_text(result + "\n")
    return json.loads(result)


def read_pair(client, endpoint_list, label):
    return client.run(f"""
set -e
if mountpoint -q {MOUNT}; then exit 1; fi
screen -dmS a11_frag_settled_reader bash -c 'export EFS_TRANSPORT=tcp; exec {BIN}/efs-fuse {" ".join(endpoint_list)} {MOUNT} -f > {LOG}/{label}-mount.log 2>&1'
for i in $(seq 1 45); do mountpoint -q {MOUNT} && break; sleep 1; done
if ! mountpoint -q {MOUNT}; then cat {LOG}/{label}-mount.log; exit 1; fi
screen -dmS a11_frag_settled_read bash -c 'timeout 130 python3 {LOG}/pairs.py {MOUNT} pair > {LOG}/{label}-read.log 2>&1; echo $? > {LOG}/{label}-read.rc'
for i in $(seq 1 135); do test -s {LOG}/{label}-read.rc && break; sleep 1; done
cat {LOG}/{label}-read.log
rc=$(cat {LOG}/{label}-read.rc)
fusermount3 -u {MOUNT}
test "$rc" = 0
""", timeout=200)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wrapper")
    ap.add_argument("raw", type=Path)
    args = ap.parse_args()
    args.raw.mkdir(exist_ok=True)
    client = Connection(args.wrapper, "fcstor004")
    members = [Connection(args.wrapper, host) for host in HOSTS]
    try:
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda c: c.run("hostname", 220), [client, *members]))
        mapping_source = Path(__file__).with_name("a11_frag_map.py").read_bytes()
        mapping_code = base64.b64encode(mapping_source).decode()
        client.run(f"printf %s {mapping_code} | base64 -d > {LOG}/map.py")
        manifest = client.run(f"""
set -e
for i in $(seq 1 150); do test -s {LOG}/seed.rc && break; sleep 1; done
if test "$(cat {LOG}/seed.rc)" != 0; then cat {LOG}/seed.log; exit 1; fi
test -s {LOG}/manifest
writer=/tmp/efs/mounts/{RUN}/writer
if mountpoint -q "$writer"; then fusermount3 -u "$writer"; fi
cat {LOG}/manifest
""", timeout=180)
        (args.raw / "manifest").write_text(manifest + "\n")
        expected = capture(client, args.raw, "settled", ENDPOINTS, wait=210)
        for i, (member, endpoint) in enumerate(zip(members, ENDPOINTS)):
            label = f"down-{member.host}"
            survivors = [ep for ep in ENDPOINTS if ep != endpoint]
            print(label, flush=True)
            member.run("""
set -e
screen -S a11_frag_settled_srv -X quit
for i in $(seq 1 25); do test -z "$(ss -ltnH 'sport = :23813')" && exit 0; sleep 1; done
exit 1
""")
            if capture(client, args.raw, f"{label}-before", survivors) != expected:
                raise ValueError(f"{label}: representation changed before read")
            verified = read_pair(client, survivors, label)
            (args.raw / f"{label}.log").write_text(verified + "\n")
            if capture(client, args.raw, f"{label}-after", survivors) != expected:
                raise ValueError(f"{label}: representation changed after read")
            member.run(f"""
set -e
test -d {STORE}
screen -dmS a11_frag_settled_srv bash -c 'export EFS_TRANSPORT=tcp EFS_STORE_ROOT={STORE}; exec {BIN}/efsd {endpoint} {STORE} --quota 16G --discovery-port 0 >> {LOG}/member.log 2>&1'
for i in $(seq 1 20); do
    if test -n "$(ss -ltnH 'sport = :23813')"; then
        EFS_TRANSPORT=tcp timeout 15 {BIN}/efs-mgmt version {endpoint}
        exit
    fi
    sleep 1
done
exit 1
""")
    finally:
        for connection in [client, *members]:
            connection.close()


if __name__ == "__main__":
    main()
