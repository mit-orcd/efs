#!/usr/bin/env python3
"""K261: four members on one host, one or sixteen writers, with the STATUS probe (status_probe.py).

usage: EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=<dir> [EFS_TRANSPORT=rdma EFS_RDMA_DEV=rxe0 K261_HOST=<ip>]
       status_run.py TREE MODE SHAPE
TREE   a probed, built tree (efsd, efs-fuse, efs-mgmt)
MODE   base, or skip / follower / noguard joined with '+'
K261_ROOTS (optional) four comma-separated run directories on four disks, one per member.
SHAPE  one (1 GiB, one writer) | w16m1 (16 writers x 64 MiB, one mount) | w16m16 (16 writers, 16 mounts)
       w4big / w16big (4 or 16 writers x 1 GiB, one mount)
K261_WRITERS (optional) efsd --writers; the test harness's default is 2, efsd's own is 8.
K261_LOCKPROF (optional) path of the built lockprof.so: prints, for the write phase only, where the mount's and the
members' threads waited (WAIT lines, thread-seconds by call stack) and their CPU seconds.
Writes are 1 MiB write() calls of random bytes, each file ends with fsync(); the bytes are then compared through a
fresh mount. On a shared host the counts are results; the times are only comparable within one session.
"""
import collections, hashlib, os, re, shutil, subprocess, sys, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve(); mode = sys.argv[2]; shape = sys.argv[3]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k
k.EFSD, k.MGMT, k.FUSE = tree / 'efsd', tree / 'efs-mgmt', tree / 'efs-fuse'
from k33_daemons import Cluster, Mount

env = dict(os.environ)
menv = {f'EFS_K261_{m.upper()}': '1' for m in mode.split('+') if m != 'base'}
work = Path(os.environ['TMPDIR']) / f'k261s-{os.getpid()}'
work.mkdir(parents=True)
lockprof = os.environ.get('K261_LOCKPROF')
if lockprof:
    (work / 'lp').mkdir()
    env.update(LD_PRELOAD=lockprof, LOCKPROF_DIR=str(work / 'lp'))
writers = os.environ.get('K261_WRITERS')
eargs = ('--writers', writers) if writers else ()
ids = [1, 2, 3, 4]
c = Cluster(work, 'c', ids, env, hosts={i: os.environ.get('K261_HOST', '127.0.0.1') for i in ids})
nw, per, nm = {'one': (1, 1024, 1), 'w16m1': (16, 64, 1), 'w16m16': (16, 64, 16),
              'w4big': (4, 1024, 1), 'w16big': (16, 1024, 1)}[shape]
blocks = [os.urandom(1 << 20) for _ in range(16)]


def digest(w):
    h = hashlib.sha256()
    for j in range(per):
        h.update(blocks[(w + j) % 16])
    return h.hexdigest()


phase = {}   # writer -> (seconds in the write() loop, seconds in fsync()+close())


def write(path, w, out):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    start = time.time()
    for j in range(per):
        b = blocks[(w + j) % 16]
        assert os.write(fd, b) == len(b)
    wrote = time.time()
    os.fsync(fd); os.close(fd)
    phase[w] = (wrote - start, time.time() - wrote)
    out[w] = digest   # computed after the clock stops: hashing must not be in the timed loop


def waits(pid):
    """{(kind, frames): [count, ns]} as lockprof last wrote it."""
    p = work / 'lp' / f'lp.{pid}'
    out = {}
    for line in p.read_text().splitlines() if p.exists() else []:
        kind, n, ns, *frames = line.split()
        out[(kind, tuple(frames))] = [int(n), int(ns)]
    return out


def cpu(pid):
    """{tid: (comm, cpu seconds)}"""
    out = {}
    for t in Path(f'/proc/{pid}/task').iterdir():
        try:
            st = (t / 'stat').read_text()
        except OSError:
            continue
        f = st.rsplit(')', 1)[1].split()
        out[t.name] = (st[st.index('(') + 1:st.rindex(')')], (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK'))
    return out


def names(frames):
    """module+0xoff -> function:line, inlined callers included, via addr2line."""
    out = {}
    by = collections.defaultdict(list)
    for fr in frames:
        mod, off = fr.rsplit('+', 1)
        if Path(mod).name in ('efsd', 'efs-fuse'):
            by[mod].append(off)
        else:
            out[fr] = Path(mod).name
    for mod, offs in by.items():
        for off in set(offs):
            r = subprocess.run(['addr2line', '-f', '-i', '-s', '-e', mod, off], capture_output=True, text=True).stdout.split('\n')
            out[f'{mod}+{off}'] = '<'.join(f'{r[j]}@{r[j + 1].split(" ")[0]}' for j in range(0, len(r) - 1, 2))
    return out


def report(label, before, after):
    delta = collections.defaultdict(lambda: [0, 0])
    for pid, now in after.items():
        for key, (n, ns) in now.items():
            was = before.get(pid, {}).get(key, [0, 0])
            delta[key][0] += n - was[0]
            delta[key][1] += ns - was[1]
    top = sorted(delta.items(), key=lambda kv: -kv[1][1])[:40]
    nm_ = names([fr for (_, frames), _v in top for fr in frames])
    for (kind, frames), (n, ns) in top:
        if n:
            print(f'WAIT {label} {kind} thread_s={ns / 1e9:.2f} n={n} mean_us={ns / n / 1e3:.0f} | ' +
                  ' | '.join(nm_[fr] for fr in frames[:5]))


ok = False
for i, root in zip(ids, filter(None, os.environ.get('K261_ROOTS', '').split(','))):
    os.mkdir(f'{root}/n{i}-{os.getpid()}')   # one disk per member
    os.symlink(f'{root}/n{i}-{os.getpid()}', c.dir / f'n{i}')
try:
    c.start(1, quota='30G', extra_env=menv, args=eargs)
    for i in ids[1:]:
        c.start(i, join=1, quota='30G', extra_env=menv, args=eargs)
    for i in ids:
        c.wait_log(i, r'raft-host: formed: 4 members', timeout=90)
    c.wait_members(ids, 4)
    lead = c.leader_placement(1)
    mounts = [Mount(c, 1 + i % 4 if nm > 1 else 1, f'm{i}') for i in range(nm)]
    load0 = os.getloadavg()[0]
    sums = {}
    phase.clear()
    pids = {'mount': [mo.p.pid for mo in mounts], 'member': [c.procs[i].pid for i in ids]}
    if lockprof:
        time.sleep(0.6)   # one dump period, so the "before" snapshot holds the cluster's start-up waits
        w0 = {k_: {p: waits(p) for p in v} for k_, v in pids.items()}
    c0 = {p: cpu(p) for v in pids.values() for p in v}
    t0 = time.time()
    ts = [threading.Thread(target=write, args=(mounts[w % nm].path / f'f{w}', w, sums)) for w in range(nw)]
    for t in ts: t.start()
    for t in ts: t.join()
    secs = time.time() - t0
    c1 = {p: cpu(p) for v in pids.values() for p in v}
    assert len(sums) == nw, 'a writer failed'
    print(f'WRITERS n={nw} write_loop_thread_s={sum(a for a, _ in phase.values()):.1f} fsync_thread_s={sum(b for _, b in phase.values()):.1f}')
    for label, v in pids.items():
        use = sorted((t - c0[p].get(tid, ('', 0))[1], comm) for p in v for tid, (comm, t) in c1[p].items())[::-1]
        print(f'CPU {label} total_s={sum(u for u, _ in use):.1f} wall_s={secs:.1f} busiest_threads_s=' +
              ','.join(f'{comm}:{u:.1f}' for u, comm in use[:6]))
    if lockprof:
        time.sleep(0.6)
        for label, v in pids.items():
            report(label, w0[label], {p: waits(p) for p in v})
    after = c.leader_placement(1)
    for m in mounts: m.close()
    m = Mount(c, 2, 'check')
    wrong = 0
    for w in range(nw):
        h = hashlib.sha256()
        with open(m.path / f'f{w}', 'rb') as f:
            while b := f.read(1 << 20):
                h.update(b)
        wrong += h.hexdigest() != sums[w](w)
    m.close()
    ok = True
finally:
    c.stop_all()
    # The transport each process says it used, read before the logs are deleted.
    logs = [c.dir / f'n{i}.log' for i in ids] + c.mount_logs[:1]
    for p in logs:
        hit = re.search(r'(?:efsd|efs-fuse): transport .*', p.read_text(errors='replace')) if p.exists() else None
        print(f'TRANSPORT {p.name}: {hit.group(0) if hit else "no line"}')
    tot = {}
    for i in ids:
        for line in re.findall(r'K261RC(.*)$', c.log(i), re.M)[-1:]:
            if line.strip():
                print(f'member {i} refused by code:{line}')
        for line in re.findall(r'K261P (.*)$', c.log(i), re.M)[-1:]:
            print(f'member {i}: {line}')
            for name, n, us in re.findall(r'(\w+)=(\d+)/([\d.]+)', line):
                a = tot.setdefault(name, [0, 0.0]); a[0] += int(n); a[1] += int(n) * float(us)
    for p in c.mount_logs:
        for line in re.findall(r'K332 (.*)$', p.read_text(errors='replace') if p.exists() else '', re.M)[-1:]:
            print(f'K332 {p.name}: {line}')
        for line in re.findall(r'K5BP (.*)$', p.read_text(errors='replace') if p.exists() else '', re.M)[-1:]:
            print(f'K5BP {p.name}: {line}')
        k333 = re.findall(r'K333 (.*)$', p.read_text(errors='replace') if p.exists() else '', re.M)   # k333/trace_probe.py
        for line in [x for x in k333 if not x.startswith('sum')] + [x for x in k333 if x.startswith('sum')][-1:]:
            print(f'K333 {p.name}: {line}')
    if ok:
        print('ALL', ' '.join(f'{n}={a[0]}/{a[1] / max(a[0], 1):.1f}' for n, a in tot.items()))
        print(f'RESULT mode={mode} shape={shape} MiB={nw * per} secs={secs:.2f} MB/s={nw * per * 1.048576 / secs:.0f} '
              f'wrong_files={wrong} leaders={lead} leaders_after={after} mounts_on={"node1" if nm == 1 else "nodes1-4"} load={load0:.1f}')
        # This run's own stores: removed once read.
        for i in ids:
            shutil.rmtree((c.dir / f'n{i}').resolve(), ignore_errors=True)
        shutil.rmtree(c.dir.resolve(), ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('FAILED, stores and logs kept:', c.dir.resolve(), work)
