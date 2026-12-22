#!/usr/bin/env python3
"""K427: per-call latency samples on one mount (Python 3.9 safe).

  sample_calls.py --mnt DIR --label tcp-r1 [--n 3000] [--stat-n 90] [--gib 1] --out FILE.jsonl

Each call is timed with perf_counter_ns around the one syscall. Writes one JSON line per
call kind (n, median_ms, p99_ms, max_ms, slow>=40ms count) plus the raw ms list under
"ms", and a 'slow_at' list of (kind, index, wall epoch s) so the slow calls can be matched to the
members' `raft-host: apply-sleep us=` and `getchunks slow ... ri_ms=` lines by time.
Everything runs in a fresh directory under --mnt and is removed (rmdir/unlink, own files only).
"""
import argparse, json, os, sys, time

def stats(ms):
    s = sorted(ms); n = len(s)
    return {"n": n, "median_ms": s[n // 2], "p99_ms": s[min(n - 1, int(n * 0.99))],
            "max_ms": s[-1], "slow40": sum(1 for x in s if x >= 40.0)}

def timed(fn, *a):
    t = time.perf_counter_ns(); fn(*a); return (time.perf_counter_ns() - t) / 1e6

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mnt", required=True); p.add_argument("--label", required=True)
    p.add_argument("--n", type=int, default=3000); p.add_argument("--stat-n", type=int, default=90)
    p.add_argument("--gib", type=int, default=1); p.add_argument("--out", required=True)
    a = p.parse_args()
    top = os.path.join(a.mnt, "k427-%s-%d" % (a.label, os.getpid()))
    os.mkdir(top)
    res, slow = {}, []
    def rec(kind, ms):
        if ms: res[kind] = ms
        slow.extend([kind, i] for i, x in enumerate(ms) if x >= 40.0)
    ms = []
    for i in range(a.n): ms.append(timed(os.mkdir, "%s/d%d" % (top, i)))
    rec("mkdir", ms); ms = []
    for i in range(a.n): ms.append(timed(os.rename, "%s/d%d" % (top, i), "%s/e%d" % (top, i)))
    rec("rename", ms); ms = []
    for i in range(a.n): ms.append(timed(os.rmdir, "%s/e%d" % (top, i)))
    rec("rmdir", ms); ms = []
    for i in range(a.n): os.close(os.open("%s/f%d" % (top, i), os.O_CREAT | os.O_WRONLY, 0o644))
    for i in range(a.n): ms.append(timed(os.unlink, "%s/f%d" % (top, i)))
    rec("unlink", ms); ms = []
    # first stat of a file made by this process, then a second mount-visible name each (cold = first stat)
    for i in range(a.stat_n): os.close(os.open("%s/s%d" % (top, i), os.O_CREAT | os.O_WRONLY, 0o644))
    for i in range(a.stat_n): ms.append(timed(os.stat, "%s/s%d" % (top, i)))
    rec("stat_first", ms)
    for i in range(a.stat_n): os.unlink("%s/s%d" % (top, i))
    # one file, 1 GiB in 1 MiB write() calls, then fsync and close
    buf = b"\xa5" * (1 << 20); fd = os.open(top + "/big", os.O_CREAT | os.O_WRONLY, 0o644)
    ms = []; t_all = time.perf_counter()
    wstart = time.time(); wall = []   # epoch s of each write's start: align slow writes with REPORT waits (K260 page 6070c441a)
    for i in range(a.gib * 1024): wall.append(time.time()); ms.append(timed(os.write, fd, buf))
    fs = timed(os.fsync, fd); cl = timed(os.close, fd); dt = time.perf_counter() - t_all
    rec("write_1MiB", ms)
    os.unlink(top + "/big"); os.rmdir(top)
    with open(a.out, "a") as f:
        for k, v in res.items():
            f.write(json.dumps(dict(label=a.label, kind=k, **stats(v), ms=v)) + "\n")
        f.write(json.dumps(dict(label=a.label, kind="write_total", fsync_ms=fs, close_ms=cl,
                                MiBps=a.gib * 1024 / dt, slow_idx=slow, write_wall_start=wall, wall_end=time.time())) + "\n")
    print(a.label, {k: (round(stats(v)["median_ms"], 3), round(stats(v)["p99_ms"], 3)) for k, v in res.items()},
          "MiB/s=%.0f" % (a.gib * 1024 / dt))

main()
