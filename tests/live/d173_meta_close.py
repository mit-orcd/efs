#!/usr/bin/env python3
"""D173: the open, close and retained-create calls on three metadata-only members.

Usage: d173_meta_close.py WORKDIR (under EFS_STORE_ROOT; built tree: efsd, efs-mgmt, libefs.a).
Pass a loopback base port after WORKDIR. The fourth port stays unused (the tools cycle over four ports).
"""
import pathlib
import os
import signal
import subprocess
import sys
import time

TREE = pathlib.Path(__file__).resolve().parents[2]
BASE = int(sys.argv[2])


def run(*argv, timeout=120):
    p = subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=timeout)
    assert p.returncode == 0, f"{argv}: rc={p.returncode}\n{p.stdout}{p.stderr}"
    return p.stdout


def main(work):
    lo, hi = map(int, os.environ['EFS_EVIDENCE_PORTS'].split('-'))
    assert lo <= BASE and BASE + 3 <= hi
    work.mkdir(parents=True)
    tools = {}
    for name in ("create_lease", "client_retained_create"):
        tools[name] = work / name
        run("cc", "-I", TREE / "include", TREE / f"tests/live/{name}.c", TREE / "libefs.a",
            "-pthread", "-lm", "-ldl", "-libverbs", "-o", tools[name], timeout=300)
    members = []
    try:
        for i in range(3):
            argv = [str(TREE / "efsd"), f"127.0.0.1:{BASE + i}"]
            if i:
                argv = [str(TREE / "efsd"), "--join", f"127.0.0.1:{BASE}", "--listen", f"127.0.0.1:{BASE + i}"]
            (work / f"n{i + 1}").mkdir()
            argv += [str(work / f"n{i + 1}"), "--metadata-only", "--discovery-port", "0"]
            with (work / f"n{i + 1}.log").open("w") as log:
                if not i:  # K498: found the cluster once, then start without the option
                    run(argv[0], "--init-cluster", *argv[1:])
                members.append(subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT))
            time.sleep(1)
        deadline = time.monotonic() + 120
        while subprocess.run([str(TREE / "efs-mgmt"), "mkfs", f"127.0.0.1:{BASE}"], capture_output=True,
                             timeout=60).returncode:
            assert time.monotonic() < deadline, "mkfs did not succeed"
            time.sleep(1)
        # create with an open lease, replay it, unlink while open, last close, gone after the reap
        first = run(tools["create_lease"], BASE, 1, 9300001, 0).split()
        print(run(tools["create_lease"], BASE, 1, 9300001, first[0]).strip())
        # retained create (answered, and with the reply discarded), open and close edges, abandon
        for discard in (0, 1, 2):
            print(run(tools["client_retained_create"], BASE, 1, f"retained{discard}", discard).strip())
        time.sleep(5)  # the close-step and reap passes
        for m in members:
            assert m.poll() is None, "a member exited"
    finally:
        for m in members:
            m.send_signal(signal.SIGTERM)
        codes = [m.wait(timeout=120) for m in members]
    logs = "".join((work / f"n{i}.log").read_text(errors="replace") for i in (1, 2, 3))
    bad = [line for line in logs.splitlines() if "INCOMPATIBLE" in line or "REAP refused" in line
           or "not available" in line]
    assert codes == [0, 0, 0] and not bad, (codes, bad[:5])
    print("D173 metadata-only close and retained calls PASS")


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]).resolve())
