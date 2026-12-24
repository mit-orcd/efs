#!/usr/bin/env python3
"""K387: 12 mounts that each member lets hold ONE connection; write()+fsync() on all at once, then 10 s with the files open.

tests/k387_conn_cell.py with one set of proxies per mount. Prints per arm: write()+fsync() times and errors, delegation
polls a second (all mounts), each member's CPU in the open-file window, degraded and down-mark totals.
By hand, from a built tree (needs tests/test_k484_mount_full.py): EFS_STORE_ROOT=<dir> TMPDIR=<dir>
python3 scripts/evidence/k387/twelve_conn_cell.py. K387_CAP=0: no limit (the CPU and poll comparison)."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, fuse_ok, payload  # noqa: E402
from k387_conn_cell import Capped  # noqa: E402
from test_k484_mount_full import SHIM, wait_start  # noqa: E402
from test_mount_silent_member import start, stop_mount  # noqa: E402

CAP, N = int(os.environ.get('K387_CAP', '1')), int(os.environ.get('K387_MOUNTS', '12'))
HZ = os.sysconf('SC_CLK_TCK')


def cpu(pid):
    f = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / HZ


def main():
    if not fuse_ok():
        print('NOTRUN (FUSE unavailable)')
        return 77
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='k387t-', dir=os.environ.get('TMPDIR')))
    (work / 'c').mkdir()
    c = Cluster(work / 'c', 'k387t', [1, 2, 3], env)
    mounts, proxies = [], []
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        for n in (1, 2, 3):
            c.wait_log(n, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        (work / 'shim.c').write_text(SHIM)
        subprocess.run(['gcc', '-shared', '-fPIC', '-O1', '-o', str(work / 'shim.so'), str(work / 'shim.c'), '-ldl'], check=True)
        for i in range(N):
            px = [Capped(c.ports[n]) for n in (1, 2, 3)]
            menv = dict(env, LD_PRELOAD=str(work / 'shim.so'), K484_PORTS=','.join(f'{x.port}:{x.front}' for x in px))
            p, mnt, text = start(work, f'm{i}', [f'127.0.0.1:{px[0].port}'], menv, foreground=True)
            mounts.append((p, mnt, text))
            proxies.append(px)
            assert wait_start(p, mnt, text), f'mount {i} did not come up'
        time.sleep(40)  # past the idle reap
        for px in proxies:
            for x in px:
                x.cap = CAP
        print(f'mounts={N} cap={CAP} leaders={c.leader_placement(1)} held={[[x.live for x in px] for px in proxies]}', flush=True)
        done, out, hold = [], [None] * N, threading.Event()

        def writer(i):
            t = time.monotonic()
            try:
                with open(mounts[i][1] / f'w{i}', 'wb') as h:
                    h.write(payload(f'w{i}', 4 << 20))
                    h.flush()
                    os.fsync(h.fileno())
                    out[i] = (round(time.monotonic() - t, 2), 0)
                    done.append(i)
                    hold.wait()  # the watcher polls only while the mount holds rights on a file
            except OSError as e:
                out[i] = (round(time.monotonic() - t, 2), e.errno)
                done.append(i)

        th = [threading.Thread(target=writer, args=(i,)) for i in range(N)]
        for t in th:
            t.start()
        end = time.monotonic() + 600
        while len(done) < N and time.monotonic() < end:
            time.sleep(0.1)
        def polls():
            return sum(x.polls for px in proxies for x in px), sum(x.unparked for px in proxies for x in px)
        pids = [c.procs[n].pid for n in (1, 2, 3)]
        b, cb, t0 = polls(), [cpu(p) for p in pids], time.monotonic()
        time.sleep(10)
        a, ca, secs = polls(), [cpu(p) for p in pids], time.monotonic() - t0
        hold.set()
        for t in th:
            t.join(60)
        print(f'write+fsync secs/errno per mount={out}', flush=True)
        print(f'open-file polls/s={(a[0] - b[0]) / secs:.1f} unparked/s={(a[1] - b[1]) / secs:.1f} '
              f'member cpu %={[round(100 * (x - y) / secs, 1) for x, y in zip(ca, cb)]}', flush=True)
        failed = sum(1 for o in out if not o or o[1])
        for m in mounts:
            stop_mount(*m)
        logs = [m[2]() for m in mounts]
        mounts = []
        totals = [l.split('unmount:')[1].split() for t in logs for l in t.splitlines() if 'degraded acknowledgements at unmount:' in l]
        summed = {}
        for row in totals:
            for kv in row:
                k, v = kv.split('=')
                summed[k] = summed.get(k, 0) + int(v)
        print(f'at unmount: mounts with totals={len(totals)} {summed} '
              f'down_marks={sum(len(re.findall("(?<!not )marked down", t)) for t in logs)} '
              f'failed_mounts={failed} leaders_after={c.leader_placement(1)} kept={work}', flush=True)
        return 1 if failed else 0
    finally:
        for m in mounts:
            stop_mount(*m)
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
