#!/usr/bin/env python3
"""K369 mounted create storm: three loopback members over TCP, one mount per member, every thread looping
open(O_CREAT|O_EXCL) + write(4096) + close() for SECONDS in a directory of its own.

Usage: EFS_STORE_ROOT=DIR EFS_EVIDENCE_PORTS=LOW-HIGH storm.py --bin BINDIR --out OUT [--seconds 600]
       [--threads 16] [--faults NAME=VALUE ...]
BINDIR holds efsd, efs-mgmt, efs-fuse and efsd-faults (used only with --faults). Run it from the tree the
binaries were built from: the cluster harness is that tree's tests/k33_daemons.py.

OUT/samples.jsonl: each second, per member: efs-mgmt raft-status fields and the daemon's VmRSS.
OUT/worker-N.jsonl: each second, per mount: files created, errno per call, create latency histogram, longest
call still running. OUT/summary.json and the members' and mounts' logs are written at the end."""
import argparse, errno, json, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

EDGES = (0.01, 0.1, 1, 10, 30)  # seconds


def worker(args):
    """One mount's load, in its own process. Prints one JSON line per second."""
    stop, lock = threading.Event(), threading.Lock()
    sec = {'files': 0, 'errs': {}, 'hist': [0] * (len(EDGES) + 1), 'max': {}}
    running = {}
    block = os.urandom(4096)

    def call(op, fn, *a):
        running[threading.get_ident()] = (op, time.monotonic())
        t = time.monotonic()
        try:
            return fn(*a)
        except OSError as e:
            key = f'{op}:{errno.errorcode.get(e.errno, e.errno)}'
            with lock:
                sec['errs'][key] = sec['errs'].get(key, 0) + 1
            return None
        finally:
            running.pop(threading.get_ident(), None)
            took = time.monotonic() - t
            with lock:
                sec['max'][op] = max(sec['max'].get(op, 0), round(took, 2))
                if op == 'open':
                    sec['hist'][sum(took >= e for e in EDGES)] += 1

    def loop(n):
        d = f'{args.worker}/{Path(args.worker).name}-t{n}'  # one namespace: a name per mount and thread
        call('mkdir', os.mkdir, d)
        i, sub = 0, d
        while not stop.is_set():
            if i % 20000 == 0:
                sub = f'{d}/d{i // 20000}'
                call('mkdir', os.mkdir, sub)
            fd = call('open', os.open, f'{sub}/f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            i += 1
            if fd is None:
                continue
            call('write', os.write, fd, block)
            call('close', os.close, fd)
            with lock:
                sec['files'] += 1

    threads = [threading.Thread(target=loop, args=(n,), daemon=True) for n in range(args.threads)]
    for t in threads:
        t.start()
    end = time.monotonic() + args.seconds
    while any(t.is_alive() for t in threads):
        time.sleep(1)
        if time.monotonic() >= end:
            stop.set()
        now = time.monotonic()
        with lock:
            op, since = min(list(running.values()), key=lambda r: r[1], default=(None, now))
            row = dict(sec, t=round(time.time(), 2), waiting=[op, round(now - since, 1)])
            sec.update(files=0, errs={}, hist=[0] * (len(EDGES) + 1), max={})
        print(json.dumps(row), flush=True)
        if now > end + 180:
            print(json.dumps({'hung': [(op, round(now - s)) for op, s in list(running.values())]}), flush=True)
            os._exit(3)


def rss_mib(pid):
    return int(re.search(r'VmRSS:\s+(\d+)', Path(f'/proc/{pid}/status').read_text())[1]) >> 10


def status(k, c, i):
    """raft-status of member i as numbers: the bound line and each group's role, term and refusal counters."""
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(i))
    row = {key: int(v) for key, v in re.findall(r'(kv_\w+|admit_busy)=(\d+)', out.split('leaders')[0])}
    for g, role, term, rest in re.findall(r'group (\d+) hosted=1 role=(\w+) leader=-?\d+ term=(\d+) (.*)', out):
        f = dict(re.findall(r'(\w+)=(\d+)', rest))
        row[f'g{g}'] = {'role': role, 'term': int(term), 'commit': int(f.get('commit', 0)),
                        **{n: int(f.get(n, 0)) for n in ('unapplied', 'busy_sent', 'admit_busy', 'capacity_stepdowns')}}
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin')
    ap.add_argument('--out', type=Path)
    ap.add_argument('--seconds', type=int, default=600)
    ap.add_argument('--threads', type=int, default=16)
    ap.add_argument('--faults', nargs='*', default=[])
    ap.add_argument('--stall', nargs='*', default=[], help='AT:SECONDS windows with compaction stalled (efsd-faults)')
    ap.add_argument('--worker')
    args = ap.parse_args()
    if args.worker:
        return worker(args)
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
    import k33_daemons as k
    b = Path(args.bin)
    k.EFSD, k.MGMT, k.FUSE = b / ('efsd-faults' if args.faults or args.stall else 'efsd'), b / 'efs-mgmt', b / 'efs-fuse'
    args.out.mkdir(parents=True)
    env = dict(os.environ, EFS_TRANSPORT='tcp', EFS_RAFT_OBS='1', EFS_RPC_PROF='1',
               **dict(f.split('=', 1) for f in args.faults))
    stall_file = args.out / 'stall'
    if args.stall:
        env.update(EFS_FAULT_COMPACT_STALL='1', EFS_FAULT_COMPACT_FILE=str(stall_file))
    work = Path(tempfile.mkdtemp(prefix='storm-', dir=os.environ['EFS_STORE_ROOT']))
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    done = threading.Event()
    try:
        for i in (1, 2, 3):
            c.start(i, join=1 if i > 1 else None, quota='100G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        k.place_leaders(c, 1, groups=(0,))
        placement = k.place_leaders(c, 2, groups=(2,))
        mounts = [k.Mount(c, i, f'm{i}') for i in (1, 2, 3)]
        start = time.time()

        def sample():
            with open(args.out / 'samples.jsonl', 'w') as f:
                while not done.is_set():
                    t = time.time()
                    row = {'t': round(t, 2)}
                    for i in (1, 2, 3):
                        try:
                            row[f'n{i}'] = dict(status(k, c, i), rss_mib=rss_mib(c.procs[i].pid))
                        except Exception as e:  # a member that does not answer is a finding, not a crash
                            row[f'n{i}'] = {'error': str(e)[:200]}
                    f.write(json.dumps(row) + '\n')
                    f.flush()
                    done.wait(max(0.0, 1 - (time.time() - t)))

        sampler = threading.Thread(target=sample, daemon=True)
        sampler.start()
        procs = []
        for n, m in enumerate(mounts, 1):
            with open(args.out / f'worker-{n}.jsonl', 'w') as f:
                procs.append(subprocess.Popen(
                    [sys.executable, __file__, '--worker', str(m.path), '--seconds', str(args.seconds),
                     '--threads', str(args.threads)], stdout=f, stderr=subprocess.STDOUT))
        for at, length in (map(int, w.split(':')) for w in args.stall):
            time.sleep(max(0, start + at - time.time()))
            stall_file.touch()
            time.sleep(length)
            stall_file.unlink()
        rcs = [p.wait(timeout=args.seconds + 600) for p in procs]
        time.sleep(10)
        done.set()
        sampler.join(30)
        files, errs, hist, longest = 0, {}, [0] * (len(EDGES) + 1), {}
        for n in (1, 2, 3):
            for line in (args.out / f'worker-{n}.jsonl').read_text().splitlines():
                if not line.startswith('{') or '"files"' not in line:
                    print(f'worker {n}: {line[:300]}')
                    continue
                r = json.loads(line)
                files += r['files']
                for op, v in [*r['max'].items(), r['waiting']]:
                    if op:
                        longest[op] = max(longest.get(op, 0), v)
                hist = [a + x for a, x in zip(hist, r['hist'])]
                for key, v in r['errs'].items():
                    errs[key] = errs.get(key, 0) + v
        summary = {'placement': placement, 'worker_rc': rcs, 'files': files, 'seconds': args.seconds,
                   'errors': errs, 'open_hist_edges_s': EDGES, 'open_hist': hist, 'longest_call_s': longest, 'stalls': args.stall,
                   'wall_s': round(time.time() - start)}
        (args.out / 'summary.json').write_text(json.dumps(summary, indent=1))
        print(json.dumps(summary))
    finally:
        done.set()
        c.stop_all()
        for p in list(c.dir.glob('n*.log')) + list(c.dir.glob('m*.log')):
            shutil.copy(p, args.out / p.name)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
