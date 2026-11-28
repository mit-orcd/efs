#!/usr/bin/env python3
"""K137 driver: M mounts, T writer threads per mount, F shared O_APPEND files, no fault.

Run from the root of a built tree (needs efs-fuse, efsd, tests/faults/efsd and /dev/fuse):
  python3 scripts/evidence/task-gh/k137_shared.py [--mounts 2] [--threads 12] [--files 12] [--seconds 22]
         [--pause 0.05] [--dump-at S] [--out DIR]
Thread i of a mount appends 4 KiB records to file i % F, one write() per record, pause between writes.
Prints one VERDICT line: PASS, or FAIL with the failing calls (errno, seconds since start); a failed
close() is one of them. K137_KEEP=<existing dir> keeps the member and mount logs, and after a failure
the run directory with the members' stores (<dir>/work).
K137_WATCH=<dir>: a watchdog (a process of its own) polls the members' group 0 status once a second. Trigger: a member's applied
index unchanged for K137_STALL_S (5) s with its last log index ahead of it ("apply stall"), or no write
completing for 8 s during the load. At the first trigger it writes into <dir>, with every process still
running: each member's raft status twice 10 s apart, gdb stacks of the mounts and then the members, the
last 200 lines of each log, a third status, the members' stacks again and a fourth status (the last two
show whether stopping a process for gdb changed anything). K137_CAPTURE_AT=<s> forces a capture (check).
After the members stop, ../k171/txid_census.py counts the transaction ids two transactions shared (member 1's log).
--dump-at S: S seconds after the start, gdb writes every thread's stack of every mount into --out
(needs gdb and ptrace permission).
"""
import argparse, collections, json, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

REC = 4096


def commit(c):
    """Raft commit index, group 0 + group 2 as hosted by member 1 (the base cost of a run is in both readings)."""
    out = subprocess.run([str(Path.cwd() / 'efs-mgmt'), 'raft-status', c.ep(1)], capture_output=True, text=True).stdout
    return sum(int(m) for m in re.findall(r'group [02] hosted=1 .*? commit=(\d+)', out))


def status(ep):
    try:
        p = subprocess.run([str(Path.cwd() / 'efs-mgmt'), 'raft-status', ep], capture_output=True, text=True, timeout=5)
        return p.stdout + (p.stderr if p.returncode else '')
    except subprocess.TimeoutExpired:
        return 'raft-status: no answer in 5 s\n'


def group0(text):
    m = re.search(r'group 0 hosted=1 .*? commit=(\d+) applied=(\d+) .*? last=(\d+)', text)
    return tuple(map(int, m.groups())) if m else None  # (commit, applied, last)


def capture(w, out, why):
    out.mkdir(parents=True, exist_ok=True)
    (out / 'why.txt').write_text(why + '\n')
    now = lambda: time.time() - w['t0']

    def statuses(tag):
        (out / f'status-{tag}.txt').write_text(''.join(f'== member {i} at {now():.1f} s\n{status(ep)}' for i, ep in w['eps']))

    def stacks(tag, who):
        for name, pid in who:
            at = now()
            try:
                o = subprocess.run(['gdb', '-nx', '-batch', '-p', str(pid), '-ex', 'set pagination off',
                                    '-ex', 'thread apply all bt'], capture_output=True, text=True, timeout=40)
                text = o.stdout + o.stderr
            except subprocess.TimeoutExpired:
                text = 'gdb: no result in 40 s\n'
            (out / f'stacks-{name}-{tag}.txt').write_text(f'# pid {pid} from {at:.1f} s to {now():.1f} s\n{text}')

    statuses('a'); time.sleep(10); statuses('b')
    stacks('1', w['mounts'] + w['members'])
    for name, path in w['logs']:
        (out / f'{name}.tail.log').write_text(''.join(Path(path).read_text(errors='replace').splitlines(True)[-200:]))
    statuses('c'); stacks('2', w['members']); statuses('d')


def watch(spec):
    """The watchdog process (K137_WATCH in the module text). It is a process of its own, started before the
    writers open their files: a command spawned by the driver would close its copies of those FUSE files,
    one FLUSH each."""
    w = json.loads(Path(spec).read_text())
    stall_s, force = float(os.environ.get('K137_STALL_S', 5)), float(os.environ.get('K137_CAPTURE_AT', 0))
    progress, finished = Path(w['progress']), Path(w['finished'])
    seen, total, since, found = {}, None, time.time(), None
    while not finished.exists() and not found:
        time.sleep(1)
        why = None
        for i, ep in w['eps']:
            g, now = group0(status(ep)), time.time()
            if not g: continue
            commit, applied, last = g
            if i not in seen or seen[i][0] != applied or last <= applied: seen[i] = (applied, now)
            elif now - seen[i][1] >= stall_s:
                why = f'apply stall: member {i} group 0 applied={applied} unchanged {now - seen[i][1]:.1f} s, commit={commit} last={last}'
        now, n = time.time(), progress.read_text() if progress.exists() else ''
        if n != total: total, since = n, now
        elif now < w['stop'] and now - since >= 8: why = why or f'no write completed for {now - since:.1f} s'
        if force and now - w['t0'] >= force: why = why or 'forced capture'
        if why:
            found = f'{why}; at {now - w["t0"]:.1f} s'
            print('k137: watchdog:', found, flush=True)
            capture(w, Path(w['out']), found)
    while not finished.exists(): time.sleep(1)
    end = ' '.join(f'n{i}={group0(status(ep))}' for i, ep in w['eps'])
    print(f'k137: watchdog: {"triggered" if found else "no trigger"}; group 0 (commit, applied, last) at the end {end}', flush=True)


def body(tag, thr, i):
    return (f'{tag}{thr:02d}{i:06d}'.encode() * 600)[:REC]


def check(mounts, done, nfiles):
    """Each (mount tag, thread) wrote records 0..n-1 whole into file thread % nfiles: read every file
    from every mount (up to 30 s for the other mounts' published bytes) and count each record once."""
    bad = []
    for m in mounts:
        for f in range(nfiles):
            want = {(t, i): n for (t, i), n in done.items() if i % nfiles == f}
            for _ in range(30):
                data = (m.path / f'C{f}').read_bytes()
                recs = [data[o:o + REC] for o in range(0, len(data), REC)]
                seen = {}
                for r in recs:
                    key = (r[:1].decode(errors='replace'), r[1:3], r[3:9])
                    seen[key] = seen.get(key, 0) + 1
                exp = {(t, f'{i:02d}'.encode(), f'{k:06d}'.encode()): body(t, i, k)
                       for (t, i), n in want.items() for k in range(n)}
                ok = len(data) % REC == 0 and set(seen) == set(exp) and all(v == 1 for v in seen.values()) \
                    and all(r == exp[(r[:1].decode(errors='replace'), r[1:3], r[3:9])] for r in recs)
                if ok: break
                time.sleep(1)
            else:
                bad.append((m.path.name, f, len(recs), len(exp), sum(1 for v in seen.values() if v > 1)))
    return bad


def main():
    if sys.argv[1:2] == ['--watch']: return watch(sys.argv[2])
    ap = argparse.ArgumentParser()
    ap.add_argument('--mounts', type=int, default=2); ap.add_argument('--threads', type=int, default=12)
    ap.add_argument('--files', type=int, default=12); ap.add_argument('--seconds', type=float, default=22)
    ap.add_argument('--pause', type=float, default=0.05); ap.add_argument('--dump-at', type=float, default=0)
    ap.add_argument('--out', default=''); a = ap.parse_args()
    assert fuse_ok()
    work = Path(tempfile.mkdtemp(prefix='efs-k137-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    mounts, passed = [], False
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        for k in range(a.mounts):
            menv = dict(env); menv['EFS_OPID_TRACE_VERBOSE'] = '1'   # one log line per abandon and probe (fix trees)
            mounts.append(Mount(c, 2 + k % 2, 'MN'[k % 2] + str(k), env=menv))
        print(f'k137: load {open("/proc/loadavg").read().split()[:3]} mounts={a.mounts} threads={a.threads} files={a.files}', flush=True)
        c0 = commit(c); t0 = time.time(); stop = t0 + a.seconds
        fails, done, slow, longest = [], {}, [], [0.0]

        def run(m, k, i):
            tag = 'ABCDEFGH'[k]
            fd = os.open(m.path / f'C{i % a.files}', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
            n = 0
            while time.time() < stop:
                t = time.time()
                try: os.write(fd, body(tag, i, n))
                except OSError as x:
                    fails.append((tag, i, n, x.errno, round(time.time() - t0, 1), round(time.time() - t, 1))); break
                d = time.time() - t
                if d > longest[0]: longest[0] = d
                if d > 2: slow.append((tag, i, n, round(t - t0, 1), round(d, 1)))
                n += 1; done[tag, i] = n; time.sleep(a.pause)
            try: os.close(fd)
            except OSError as x: fails.append((tag, i, f'close after {n}', x.errno, round(time.time() - t0, 1), 0))
        ts = [threading.Thread(target=run, args=(m, k, i)) for i in range(a.threads) for k, m in enumerate(mounts)]
        watcher = None
        if os.environ.get('K137_WATCH'):  # before any writer opens a file (see watch)
            spec = {'t0': t0, 'stop': stop, 'out': os.environ['K137_WATCH'], 'progress': str(work / 'progress'),
                    'finished': str(work / 'finished'), 'eps': [(i, c.ep(i)) for i in (1, 2, 3)],
                    'members': [(f'n{i}', c.procs[i].pid) for i in (1, 2, 3)], 'mounts': [(m.path.name, m.p.pid) for m in mounts],
                    'logs': [(f'n{i}', str(c.dir / f'n{i}.log')) for i in (1, 2, 3)] + [(m.path.name, str(m.logp)) for m in mounts]}
            (work / 'watch.json').write_text(json.dumps(spec))
            watcher = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--watch', str(work / 'watch.json')])

            def report():  # a plain file write: nothing is spawned while the writers hold files
                while not (work / 'finished').exists():
                    try: (work / 'progress').write_text(str(sum(list(done.values()))))
                    except OSError: return
                    time.sleep(0.5)
            threading.Thread(target=report, daemon=True).start()
        for t in ts: t.start()
        if a.dump_at and a.out:
            time.sleep(max(0, t0 + a.dump_at - time.time()))
            Path(a.out).mkdir(parents=True, exist_ok=True)
            for k, m in enumerate(mounts):
                o = subprocess.run(['gdb', '-p', str(m.p.pid), '-batch', '-ex', 'thread apply all bt 14'], capture_output=True, text=True).stdout
                (Path(a.out) / f'stacks-{k}.txt').write_text(o)
        for t in ts: t.join()
        if watcher:
            (work / 'finished').touch(); watcher.wait()
        total = sum(done.values()); c1 = commit(c)
        ab = sum(m.text().count('append-abandon ino=') + m.text().count('opid-append-flag: abandon') for m in mounts)
        pr = sum(m.text().count('opid-append-flag: probe') for m in mounts)
        print(f'k137: Raft entries +{c1 - c0} ({(c1 - c0) / max(total, 1):.1f} per record); abandons {ab} ({ab / max(total, 1):.2f} per record); probes {pr}', flush=True)
        print(f'k137: records {total}; per thread min/max {min(done.values(), default=0)}/{max(done.values(), default=0)}; slow calls (>2 s) {len(slow)} longest call {longest[0]:.1f} s first {slow[:4]}', flush=True)
        text = ''.join(m.text() for m in mounts)
        stats = re.findall(r'opid-stats: (taken=\d+ refused_window=\d+ refused_slot=\d+)', text)  # EFS_OPID_STATS=1
        print(f'k137: append-no-identity lines {text.count("append-no-identity")}; opid-admission lines '
              f'{text.count("opid-admission")}; last opid-stats {stats[-1] if stats else "none"}', flush=True)
        bad = [] if fails else check(mounts, done, a.files)
        print('k137: data check (every record exactly once in every file, read from every mount):', 'not run, a call failed' if fails else 'OK' if not bad else bad[:6], flush=True)
        tally = collections.Counter(('close' if str(f[2]).startswith('close') else 'write', f[3]) for f in fails)
        print('k137: failed calls (mount, thread, records before, errno, at s, call s):', fails[:12],
              'all of them by (call, errno):', dict(tally), flush=True)
        passed = not fails and not bad
        print('k137: VERDICT', 'FAIL %d failed calls, %d threads' % (len(fails), a.threads * a.mounts) if fails
              else 'FAIL data' if bad else 'PASS', flush=True)
    finally:
        for m in mounts:
            try: os.kill(m.p.pid, signal.SIGCONT)
            except OSError: pass
        keep = Path(os.environ.get('K137_KEEP', '/nonexistent'))
        if keep.is_dir():
            for i in (1, 2, 3):
                try: (keep / f'n{i}.log').write_text(c.log(i))
                except Exception as x: print('keep', x)
            for m in mounts:
                try: (keep / f'{m.path.name}.log').write_text(m.text())
                except Exception as x: print('keep', x)
        for m in mounts: m.close()
        c.stop_all()
        census = Path(__file__).resolve().parent.parent / 'k171' / 'txid_census.py'  # after the load: runs stay comparable
        subprocess.run([sys.executable, str(census), str(work / 'c/n1/mdraft/log/raft.log')])
        import shutil
        if keep.is_dir() and not passed: shutil.move(str(work), str(keep / 'work'))
        else: shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
