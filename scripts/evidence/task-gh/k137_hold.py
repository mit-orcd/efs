#!/usr/bin/env python3
"""K137 foreign-hold driver. Mount A appends one record to each of F files and is SIGSTOPped (its reservations
stay OPEN); each of W waiter mounts (spread over the three members) then runs F threads, one append of one
record per held file. Prints per-call times and errnos, the Raft commit index (group 0 + group 2 on member 1)
before and after, and, from the mount logs, the abandons and probes each waiter sent (devel: the
"append-abandon" log lines; the fix: "opid-append-flag" lines, EFS_OPID_TRACE_VERBOSE=1 is set here).
Run from a built tree root:  python3 scripts/evidence/task-gh/k137_hold.py W F   (W=1: the single-mount shape, F waiters)."""
import os, re, signal, sys, tempfile, threading, time, shutil, subprocess
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok

MG = str(Path.cwd() / 'efs-mgmt'); HELPER = None; REC = 4096


def commit(c):
    # the helper shell was started before any fd on the stopped mount existed
    HELPER.stdin.write(f"{MG} raft-status {c.ep(1)} 2>&1; echo ENDSNAP\n"); HELPER.stdin.flush()
    out = []
    for line in HELPER.stdout:
        if line.strip() == 'ENDSNAP': break
        out.append(line)
    got = [int(m) for m in re.findall(r'group [02] hosted=1 .*? commit=(\d+)', ''.join(out))]
    assert len(got) == 2, ''.join(out)[-1500:]
    return sum(got)


def main():
    global HELPER
    W = int(sys.argv[1]); F = int(sys.argv[2])
    assert fuse_ok()
    work = Path(tempfile.mkdtemp(prefix='efs-k137h-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'; env['EFS_OPID_TRACE_VERBOSE'] = '1'
    c = Cluster(work, 'c', [1, 2, 3], env); A = None; Bs = []
    try:
        HELPER = subprocess.Popen(['bash'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        c.start(1, quota='8G'); c.start(2, join=1, quota='8G'); c.start(3, join=1, quota='8G')
        for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        A = Mount(c, 2, 'M0')
        Bs = [Mount(c, (3, 1, 2)[k % 3], f'N{k + 1}') for k in range(W)]
        fds = [os.open(A.path / f'C{i}', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644) for i in range(F)]
        for fd in fds: os.write(fd, b'a' * REC)
        os.kill(A.p.pid, signal.SIGSTOP)
        time.sleep(0.2)
        i0 = commit(c); res = []; t0 = time.time()

        def run(m, i):
            t = time.time(); e = 0
            try:   # the open is inside the try: it can fail EBUSY after 30 s while the hold lasts
                f = os.open(m.path / f'C{i}', os.O_WRONLY | os.O_APPEND)
                try: os.write(f, bytes([66]) * REC)
                finally: os.close(f)
            except OSError as x: e = x.errno
            res.append((m.path.name, i, e, round(time.time() - t, 1)))
        ts = [threading.Thread(target=run, args=(m, i)) for m in Bs for i in range(F)]
        for t in ts: t.start()
        for t in ts: t.join()
        wall = time.time() - t0; i1 = commit(c)
        n = W * F; errs = sorted(set(e for _, _, e, _ in res)); times = sorted(d for *_, d in res)
        ab = [m.text().count('append-abandon ino=') + m.text().count('opid-append-flag: abandon') for m in Bs]   # requests sent
        ack = [len(re.findall(r'flag-answer: abandon seq=\d+ rpc=0 status=0', m.text())) for m in Bs]       # acknowledged (fix trees)
        pr = [m.text().count('opid-append-flag: probe') for m in Bs]
        rsv = [m.text().count('opid-append-rpc:') for m in Bs]
        print(f'hold: W={W} F={F} waiters={n} wall {wall:.1f} s; Raft entries +{i1 - i0}; errnos {errs} ok {sum(1 for r in res if not r[2])}/{n}; '
              f'call s min/max {times[0]}/{times[-1]}; abandon requests {sum(ab)} (per mount {ab}), acknowledged {sum(ack)}; probes {sum(pr)}; reserve rpcs {sum(rsv)}', flush=True)
        print('hold: call seconds sorted', times, flush=True)
    finally:
        if A:
            try: os.kill(A.p.pid, signal.SIGCONT)
            except OSError: pass
        for m in [A] + Bs:
            if m: m.close()
        if HELPER: HELPER.stdin.close()
        c.stop_all(); shutil.rmtree(work, ignore_errors=True)


main()
