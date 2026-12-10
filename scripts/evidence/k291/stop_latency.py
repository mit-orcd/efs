#!/usr/bin/env python3
"""K291: how long a stop sent during efsd's start-up inventory takes.

stop_latency.py STORE_DIR FILES GRACE_S EFSD [EFSD ...]

STORE_DIR is an existing run directory on the EFS data volume. On first use a
single-member store is made in STORE_DIR/root and FILES empty files are added
under its data/. Then, per binary: one full start (the inventory's own time),
one SIGTERM 0.5 s into the inventory (time to exit, durability record), and one
SIGTERM followed by SIGKILL after GRACE_S if the process is still there. The
clean record is put back after each run. Linux only; uses a loopback port.
"""
import multiprocessing
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import time

PER_DIR = 2000


def fill(arg):
    base, index, count = arg
    d = Path(base) / f"d{index:05d}"
    d.mkdir(exist_ok=True)
    for i in range(count):
        os.close(os.open(d / f"f{i:05d}", os.O_WRONLY | os.O_CREAT, 0o644))


def main():
    store, files, grace = Path(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
    root, log = store / "root", store / "efsd.log"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        endpoint = f"127.0.0.1:{s.getsockname()[1]}"
    env = dict(os.environ, EFS_TRANSPORT="tcp")

    def start(efsd):
        with log.open("wb") as out:
            return subprocess.Popen([efsd, endpoint, str(root), "--quota", "1G", "--discovery-port", "0"],
                                    env=env, stdout=out, stderr=subprocess.STDOUT)

    def wait_log(p, text):
        end = time.monotonic() + 600
        while text not in log.read_text(errors="replace"):
            assert p.poll() is None and time.monotonic() < end, log.read_text()
            time.sleep(.02)

    def record():
        b = (root / ".efs-durable-epoch").read_bytes()
        boot, clean = struct.unpack_from(">QQ", b, 8)
        return b, f"boot={boot} clean={clean}"

    def line(text):
        return next((x for x in log.read_text(errors="replace").splitlines() if text in x), "(none)")

    if not root.exists():
        root.mkdir()
        p = start(sys.argv[4])
        wait_log(p, "listening on")
        p.terminate()
        assert p.wait(60) == 0, log.read_text()
        base = root / "data" / "lat"
        base.mkdir()
        t = time.monotonic()
        with multiprocessing.get_context("fork").Pool(16) as pool:
            pool.map(fill, [(str(base), i, PER_DIR) for i in range(files // PER_DIR)])
        os.sync()
        print(f"made {files} files in {time.monotonic() - t:.0f} s", flush=True)
    clean = record()[0]

    for efsd in sys.argv[4:]:
        print(f"== {efsd}", flush=True)
        p = start(efsd)
        wait_log(p, "listening on")
        print("full start:", line("storage-inventory:").split(" ", 1)[1], flush=True)
        p.terminate()
        p.wait(60)
        clean = record()[0]
        for kill_after in (None, grace):
            p = start(efsd)
            wait_log(p, "store: put sync root=")
            time.sleep(.5)
            assert "storage-inventory:" not in log.read_text(), "inventory over before the signal"
            t = time.monotonic()
            p.send_signal(signal.SIGTERM)
            try:
                p.wait(kill_after or 600)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(60)
            took = time.monotonic() - t
            name = "SIGTERM" if kill_after is None else f"SIGTERM, SIGKILL after {grace:g} s"
            print(f"{name}: exit {p.returncode} after {took:.3f} s, record {record()[1]}", flush=True)
            (root / ".efs-durable-epoch").write_bytes(clean)


if __name__ == "__main__":
    main()
