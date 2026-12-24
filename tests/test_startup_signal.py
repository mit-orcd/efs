#!/usr/bin/env python3
"""K291. Send real stop signals while a persisted member is in its usage inventory."""
import argparse
import contextlib
import ctypes
import os
from pathlib import Path
import select
import signal
import struct
import subprocess
import sys
import tempfile
import time
from zlib import crc32

from k33_daemons import free_port, hold_port
from store_root import store_dir

REPO = Path(__file__).resolve().parents[1]
SERVER = REPO / "tests/faults/efsd"
MGMT = REPO / "efs-mgmt"
GATE = r"""
#define _GNU_SOURCE
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <sys/syscall.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* Park the calling thread until the test releases it, letting stop signals in. */
static void hold(const char *name, const char *path)
{
    const char *target = getenv(name);
    if (!target || strcmp(path, target)) return;
    int ready = atoi(getenv("K291_GATE_READY"));
    int release = atoi(getenv("K291_GATE_RELEASE"));
    struct pollfd waiter = { .fd = release, .events = POLLIN };
    int result;
    char byte;
    sigset_t stops, previous;
    sigemptyset(&stops);
    sigaddset(&stops, SIGTERM);
    sigaddset(&stops, SIGINT);
    if (pthread_sigmask(SIG_BLOCK, &stops, &previous)) _exit(96);
    int tid = (int)syscall(SYS_gettid);
    if (write(ready, &tid, sizeof(tid)) != sizeof(tid)) _exit(96);
    const struct timespec timeout = { .tv_sec = 15 };
    for (;;) {
        result = ppoll(&waiter, 1, &timeout, &previous);
        if (result >= 0 || errno != EINTR) break;
        if (write(ready, "S", 1) != 1) _exit(96);
    }
    if (pthread_sigmask(SIG_SETMASK, &previous, NULL)) _exit(96);
    if (result != 1 || read(release, &byte, 1) != 1 || byte != 'G') _exit(97);
}

DIR *opendir(const char *path)
{
    DIR *(*original)(const char *) = dlsym(RTLD_NEXT, "opendir");
    hold("K291_GATE_TARGET", path);
    return original(path);
}

/* The member store's directory: after the records changed, before the join. */
int mkdir(const char *path, mode_t mode)
{
    int (*original)(const char *, mode_t) = dlsym(RTLD_NEXT, "mkdir");
    hold("K291_GATE_MKDIR", path);
    return original(path, mode);
}
"""


def wait_for(path, pattern, process, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        text = path.read_text()
        if pattern in text:
            return text
        assert process.poll() is None, (process.returncode, text)
        time.sleep(.025)
    raise AssertionError((pattern, path.read_text()))


def fields(record):
    assert len(record) == 200 and record[:8] == b"EFSDUR03"
    assert struct.unpack_from(">Q", record, 192)[0] == crc32(record[:192])
    return struct.unpack_from(">QQQ", record, 8)


def run(work, predecessor_only=False):
    src = work / "gate.c"
    src.write_text(GATE)
    gate = work / "gate.so"
    subprocess.run(["cc", "-shared", "-fPIC", "-o", gate, src, "-ldl", "-pthread"], check=True)
    libc = ctypes.CDLL(None, use_errno=True)
    roots = [store_dir(work / f"root-{i}") for i in range(2)]
    paths = [root / ".efs-durable-epoch" for root in roots]
    env = {k: v for k, v in os.environ.items() if not k.startswith("EFS_FAULT_") and k != "LD_PRELOAD"}
    env["EFS_TRANSPORT"] = "tcp"
    def listener(stack):
        port = free_port()
        assert not 17000 <= port < 18000
        held = hold_port("127.0.0.1", port)
        assert held is not None
        stack.enter_context(contextlib.closing(held))
        return f"127.0.0.1:{port}"
    receipt = work / "recovery-hold"
    receipt.touch()
    options = ["--quota", "1G", "--discovery-port", "0"]
    count = 0

    @contextlib.contextmanager
    def daemon(extra=None, fds=(), peer_args=None):
        nonlocal count
        count += 1
        path = work / f"daemon-{count}.log"
        with path.open("wb") as stream:
            process = subprocess.Popen(peer_args or argv, env={**env, **(extra or {})}, pass_fds=fds,
                                       stdout=stream, stderr=subprocess.STDOUT)
            try:
                yield process, path
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)

    def snapshot(label):
        records = [path.read_bytes() for path in paths]
        print(label, [fields(record) for record in records], flush=True)
        for i, record in enumerate(records):
            (work / f"{label}-{i}.record").write_bytes(record)
        return records

    def commit(expect):
        run = subprocess.run([MGMT, "data-commit", endpoint], env=env, capture_output=True, text=True, timeout=10)
        print(f"COMMIT rc={run.returncode} {run.stdout}{run.stderr}", flush=True)
        assert (run.returncode == 0) == expect
        expected = "data-commit ok roots=2" if expect else "data-commit EIO roots=2"
        assert expected in run.stdout + run.stderr

    def stop_in_inventory(sig, predecessor, label):
        r, w = os.pipe()
        rr, ww = os.pipe()
        try:
            extra = dict(LD_PRELOAD=str(gate), K291_GATE_TARGET=str(roots[0] / "data"),
                         K291_GATE_READY=str(w), K291_GATE_RELEASE=str(rr))
            with daemon(extra, (w, rr)) as (process, log):
                assert select.select([r], [], [], 10)[0], log.read_text()
                tid, = struct.unpack("=i", os.read(r, 4))
                pending = snapshot(label + "-during")
                assert [fields(record) for record in pending] == [
                    (fields(record)[0] + 1, 0, 0) for record in predecessor]
                assert "listening on" not in log.read_text()
                assert libc.tgkill(process.pid, tid, int(sig)) == 0, ctypes.get_errno()
                if sig == signal.SIGKILL or predecessor_only:
                    assert process.wait(timeout=10) == -sig, log.read_text()
                else:
                    assert select.select([r], [], [], 10)[0] and os.read(r, 1) == b"S", log.read_text()
                    os.write(ww, b"G")
                    assert process.wait(timeout=10) == 1, log.read_text()
                    assert log.read_text().count("previous durability record restored") == len(roots), log.read_text()
                    assert "listening on" not in log.read_text()
                    # The stop is noticed inside the walk, not after it.
                    assert "storage-inventory:" not in log.read_text(), log.read_text()
                return pending
        finally:
            for fd in (r, w, rr, ww):
                os.close(fd)

    def stop_before_join(stack):
        """A stop between the record change and the join loop cancels the join."""
        root = store_dir(work / "peer-join")
        record = root / ".efs-durable-epoch"
        r, w = os.pipe()
        rr, ww = os.pipe()
        try:
            extra = dict(LD_PRELOAD=str(gate), K291_GATE_MKDIR=os.path.realpath(root) + "/mdraft",
                         K291_GATE_READY=str(w), K291_GATE_RELEASE=str(rr))
            join = [SERVER, "--join", endpoint, "--listen", listener(stack), root, *options]
            with daemon(extra, (w, rr), join) as (process, log):
                assert select.select([r], [], [], 10)[0], log.read_text()
                tid, = struct.unpack("=i", os.read(r, 4))
                assert fields(record.read_bytes()) == (1, 0, 0)
                assert libc.tgkill(process.pid, tid, int(signal.SIGTERM)) == 0, ctypes.get_errno()
                assert select.select([r], [], [], 10)[0] and os.read(r, 1) == b"S", log.read_text()
                os.write(ww, b"G")
                assert process.wait(timeout=10) == 0, log.read_text()
            assert "previous durability record removed" in log.read_text(), log.read_text()
            assert not record.exists()
            print("join-cancelled exit 0, record removed", flush=True)
        finally:
            for fd in (r, w, rr, ww):
                os.close(fd)

    with contextlib.ExitStack() as stack:
        endpoint = listener(stack)
        argv = [SERVER, endpoint, ",".join(map(str, roots)), *options]
        subprocess.run([SERVER, "--init-cluster", endpoint, ",".join(map(str, roots)), *options], env=env, check=True)  # K498
        with daemon() as (process, log):
            wait_for(log, "listening on", process)
            peers = []
            for i in (2, 3):
                peer_root = store_dir(work / f"peer-{i}")
                peer_argv = [SERVER, "--join", endpoint, "--listen", listener(stack), peer_root, *options]
                peers.append(stack.enter_context(daemon(peer_args=peer_argv)))
            for peer, peer_log in peers:
                wait_for(peer_log, "listening on", peer)
            wait_for(log, "raft-host: formed: 3 members", process)
            commit(True)
            process.terminate()
            assert process.wait(timeout=20) == 0, log.read_text()
        clean = snapshot("clean")
        assert all(fields(record)[1] == 1 for record in clean)
        during = stop_in_inventory(signal.SIGTERM, clean, "term")
        if predecessor_only:
            assert snapshot("stock-dirty") == during
            print("K291 stock control reproduced default SIGTERM and dirty markers", flush=True)
            return
        assert snapshot("after-term") == clean
        stop_in_inventory(signal.SIGINT, clean, "int")
        assert snapshot("after-int") == clean
        with daemon() as (process, log):
            wait_for(log, "listening on", process)
            assert "recovery uncertain" not in log.read_text()
            commit(True)
            process.terminate()
            assert process.wait(timeout=20) == 0, log.read_text()
        clean = snapshot("clean-reopened")
        interrupted = stop_in_inventory(signal.SIGKILL, clean, "kill")
        assert snapshot("after-kill") == interrupted
        stop_in_inventory(signal.SIGTERM, interrupted, "uncertain-term")
        assert snapshot("after-uncertain-term") == interrupted
        with daemon({"EFS_FAULT_RECOVERY_HOLD_FILE": str(receipt)}) as (process, log):
            wait_for(log, "listening on", process)
            assert "recovery uncertain" in log.read_text()
            commit(False)
            receipt.unlink()
            wait_for(log, "recovery: verified", process)
            commit(True)
            process.terminate()
            assert process.wait(timeout=20) == 0, log.read_text()
        assert all(fields(record)[1] == 1 for record in snapshot("verified-clean"))
        stop_before_join(stack)
    print("K291 startup-signal regression PASS", flush=True)


if __name__ == "__main__":
    if sys.platform != "linux":
        sys.exit("K291 startup-signal test requires Linux")
    if not SERVER.is_file() or not MGMT.is_file():
        sys.exit("build tests/faults/efsd and efs-mgmt first")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-legacy", action="store_true")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="efs-startup-signal-"))
    print(f"test evidence {work}", flush=True)
    run(work, predecessor_only=args.expect_legacy)
    for path in work.iterdir():
        if path.is_symlink() and path.name.startswith(("root-", "peer-")):
            path.unlink()
