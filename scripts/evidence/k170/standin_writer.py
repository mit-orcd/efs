#!/usr/bin/env python3
"""K170: the row's ior easy write without MPI, for a host that has neither. One attempt per call.

  run       --tree T --arm NAME --attempt N --out DIR --work W --port-base P
  summarize --out DIR
  selftest

16 writer processes on one mount of 3 loopback members (cluster lifecycle: scripts/evidence/ior/ior_scaling.py's
Cell, harness defaults: TCP, --quota 200G). Each writes its own 512 MiB file in 2 MiB write() calls from its own
random buffer, no O_DIRECT, then fsync and close. A pipe releases all of them together. A writer stops at its first
failing write(); the others go on (ior would abort the whole job). A short write is counted and the rest written.
Bound the whole attempt from outside: timeout -k 15 280 python3 standin_writer.py run ...
"""
import argparse, collections, errno, json, os, re, select, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

NP, XFER, BLOCK = 16, 2 << 20, 512 << 20
WRITERS_S = 200          # an attempt whose writers need longer is "cannot fit", neither pass nor fail
PORTS = range(19000, 19200)


def name(e):
    return errno.errorcode.get(e.errno, str(e.errno))


def writer(rank, path, ready_fd, go_fd, out, block):
    r = {'rank': rank, 'bytes': 0, 'open_error': None, 'write_error': None, 'short_writes': 0, 'first_short': None,
         'fsync_error': None, 'close_error': None}
    view = memoryview(os.urandom(XFER))
    fd = None
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    except OSError as e:
        r['open_error'] = name(e)
    os.write(ready_fd, b'r')
    os.read(go_fd, 1)    # EOF: the parent closed the only write end
    t0 = time.monotonic()
    if fd is not None:
        while r['bytes'] < block and not r['write_error']:
            done = 0
            while done < XFER:
                try:
                    n = os.write(fd, view[done:])
                except OSError as e:
                    r['write_error'] = {'errno': name(e), 'offset': r['bytes'] + done, 'after_s': round(time.monotonic() - t0, 3)}
                    break
                if n < XFER - done:
                    r['short_writes'] += 1
                    r['first_short'] = r['first_short'] or {'offset': r['bytes'] + done, 'asked': XFER - done, 'got': n}
                if n <= 0:
                    r['write_error'] = {'errno': 'ZERO', 'offset': r['bytes'] + done, 'after_s': round(time.monotonic() - t0, 3)}
                    break
                done += n
            r['bytes'] += done
        r['write_s'] = round(time.monotonic() - t0, 3)
        for call, key in ((os.fsync, 'fsync_error'), (os.close, 'close_error')):
            try:
                call(fd)
            except OSError as e:
                r[key] = name(e)
    r['elapsed_s'] = round(time.monotonic() - t0, 3)
    Path(out).write_text(json.dumps(r))


def run_writers(paths, out, block=BLOCK, limit=WRITERS_S):
    ready_r, ready_w = os.pipe()
    go_r, go_w = os.pipe()
    procs, res = [], {'timed_out': False}
    try:
        for i, path in enumerate(paths):
            procs.append(subprocess.Popen([sys.executable, __file__, 'writer', str(i), str(path), str(ready_w), str(go_r),
                                           str(out / f'rank-{i:02d}.json'), str(block)], pass_fds=(ready_w, go_r)))
        os.close(ready_w)
        os.close(go_r)
        deadline, ready = time.monotonic() + limit, 0
        while ready < len(paths):
            if not select.select([ready_r], [], [], max(0, deadline - time.monotonic()))[0]:
                raise RuntimeError(f'only {ready} writers ready in time')
            got = len(os.read(ready_r, len(paths)))
            if not got:
                raise RuntimeError(f'a writer exited before the start; {ready} ready')
            ready += got
        t0, deadline = time.monotonic(), time.monotonic() + limit
        os.close(go_w)
        go_w = None
        try:
            for p in procs:
                p.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            res['timed_out'] = True
        res['wall_s'] = round(time.monotonic() - t0, 3)
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                res.setdefault('unreaped', []).append(p.pid)
        for fd in (ready_r, go_w):
            if fd is not None:
                os.close(fd)
    res['writer_rcs'] = [p.returncode for p in procs]
    res['ranks'] = [json.loads(f.read_text()) for f in sorted(out.glob('rank-*.json'))]
    return res


def tally(res):
    ranks = res.get('ranks', [])
    c = collections.Counter()
    for r in ranks:
        if r['write_error']:
            c['write ' + r['write_error']['errno']] += 1
        for k in ('open_error', 'fsync_error', 'close_error'):
            if r[k]:
                c[k.split('_')[0] + ' ' + r[k]] += 1
        c['short writes'] += r['short_writes']
    total = sum(r['bytes'] for r in ranks)
    return {'ranks_reported': len(ranks), 'bytes': total, 'errors': dict(+c),
            'MiBps_start_to_last_exit': round(total / 2**20 / res['wall_s'], 1) if res.get('wall_s') else None}


def host_state():
    def sh(*argv):
        return subprocess.run(argv, capture_output=True, text=True, timeout=20).stdout
    ports = sorted({int(m.group(1)) for l in sh('ss', '-ltnH').splitlines() if (m := re.search(r':(\d+)\s', l))})
    return {'efs_procs': [l for l in sh('pgrep', '-a', 'efsd|efs-fuse').splitlines()],
            'listening': ports,
            'efs_mounts': [m[1] for m in map(str.split, open('/proc/mounts')) if m[2].startswith('fuse') and 'efs' in m[0] + m[2]],
            'loadavg': open('/proc/loadavg').read().strip(),
            'uptime_s': float(open('/proc/uptime').read().split()[0])}


def run(a):
    sys.path.insert(0, str(Path(a.tree) / 'scripts/evidence/ior'))
    import ior_scaling as H
    if any(k.startswith('EFS_') for k in os.environ):
        raise SystemExit('refusing to run with inherited EFS_* variables')
    if a.port_base not in PORTS or a.port_base + 2 not in PORTS:
        raise SystemExit('port base outside 19000..19199')
    before = host_state()
    if before['efs_procs'] or before['efs_mounts'] or any(p in PORTS for p in before['listening']):
        raise SystemExit('host not free, nothing started: ' + json.dumps(before))
    rundir = Path(a.out) / f'{a.arm}-{a.attempt}'
    rundir.mkdir(parents=True, exist_ok=False)
    cell = H.Cell(argparse.Namespace(tree=a.tree, work=a.work, mounts=1, port_base=a.port_base, quota='200G', rdma_dev=None,
                                     set_env=None, efsd_arg=None, start_deadline=60), 3, rundir)
    res = {'arm': a.arm, 'attempt': a.attempt, 'commit': (Path(a.tree) / '.commit').read_text().strip(), 'np': NP, 'xfer': XFER,
           'block': BLOCK, 'port_base': a.port_base, 'start': time.strftime('%Y-%m-%d %H:%M:%S %z'), 'before': before, 'errors': []}
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        cell.start()
        cell.mount()
        res['listening_after_mount'] = sorted(set(host_state()['listening']) - set(before['listening']))
        if any(p not in PORTS for p in res['listening_after_mount']):
            raise RuntimeError(f'a new listener is outside 19000..19199: {res["listening_after_mount"]}')
        d = cell.mnts[0] / 'ior0' / 'easy'
        d.mkdir(parents=True)
        res['writers'] = run_writers([d / f'f.{i:08d}' for i in range(NP)], rundir)
        res['tally'] = tally(res['writers'])
    except BaseException as e:
        res['errors'].append(f'{type(e).__name__}: {e}')
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        res['members_alive_at_end'] = [p.poll() is None for p in cell.procs]
        res['unmount_rc'] = cell.unmount()
        # a client that refused its stop was detached lazily; it is ours (its argv names our work tree)
        for pid in H.pids_with(f'{cell.work}/mnt'):
            if H.comm(pid) == 'efs-fuse':
                res['errors'].append(f'killed our left-over efs-fuse {pid}')
                os.kill(pid, signal.SIGKILL)
        res['efsd_rc'] = cell.stop()
        res['errors'] += cell.cleanup_errors
        fails = collections.Counter()
        for lg in cell.work.glob('*.log'):
            shutil.copy(lg, rundir / lg.name)
            for line in lg.read_text(errors='replace').splitlines():
                m = re.search(r'write-admission-fail entry=(\S+) stage=(\S+) .* rc=(-?\d+)', line)
                if m:
                    fails[' '.join(m.groups())] += 1
        res['client_log_admission_fails'] = dict(fails)
        left = [p for p in H.pids_with(str(cell.work)) if p != os.getpid()]
        if left or any(str(cell.work) in l for l in open('/proc/mounts')):
            res['errors'].append(f'work tree kept: processes {left} or a mount remain')
        else:
            r = subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(cell.work)],
                               capture_output=True, text=True, timeout=60)
            if r.returncode:
                res['errors'].append(f'edelete rc={r.returncode}')
        res['after'] = host_state()
        res['end'] = time.strftime('%Y-%m-%d %H:%M:%S %z')
        (rundir / 'result.json').write_text(json.dumps(res, indent=1))
    w = res.get('writers', {})
    print(json.dumps({'arm': a.arm, 'attempt': a.attempt, 'timed_out': w.get('timed_out'), 'wall_s': w.get('wall_s'),
                      **res.get('tally', {}), 'admission_fails': res['client_log_admission_fails'],
                      'unmount_rc': res['unmount_rc'], 'efsd_rc': res['efsd_rc'], 'errors': res['errors'],
                      'new_ports': res.get('listening_after_mount'), 'load_before': before['loadavg']}))


def summarize(out):
    for f in sorted(Path(out).glob('*/result.json'), key=lambda f: json.loads(f.read_text())['start']):
        r = json.loads(f.read_text())
        w, t = r.get('writers', {}), r.get('tally', {})
        enomem = [x for x in w.get('ranks', []) if x['write_error'] and x['write_error']['errno'] == 'ENOMEM']
        print(r['arm'], r['attempt'], r['commit'][:9], 'timed_out' if w.get('timed_out') else '', 'ranks', t.get('ranks_reported'),
              'ENOMEM-writers', len(enomem), 'errors', t.get('errors'), 'bytes', t.get('bytes'), 'wall_s', w.get('wall_s'),
              'MiB/s', t.get('MiBps_start_to_last_exit'), 'first', sorted((x['write_error']['after_s'], x['write_error']['offset']) for x in enomem)[:1],
              'log', r.get('client_log_admission_fails'), 'run-errors', r['errors'])


def selftest():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        out = d / 'ok'
        out.mkdir()
        r = run_writers([d / 'a', d / 'b'], out, block=4 << 20, limit=30)
        t = tally(r)
        assert t == {**t, 'ranks_reported': 2, 'bytes': 8 << 20, 'errors': {}} and r['writer_rcs'] == [0, 0], (r, t)
        assert (d / 'a').stat().st_size == 4 << 20 and (d / 'a').read_bytes()[:XFER].count(0) < XFER // 100
        if os.path.exists('/dev/full'):
            out = d / 'full'
            out.mkdir()
            r = run_writers(['/dev/full'], out, block=4 << 20, limit=30)
            e = r['ranks'][0]['write_error']
            assert e['errno'] == 'ENOSPC' and e['offset'] == 0 and tally(r)['errors']['write ENOSPC'] == 1, r
        out = d / 'slow'
        out.mkdir()
        r = run_writers(['/dev/null'], out, block=1 << 62, limit=1)
        assert r['timed_out'] and r['writer_rcs'] == [-9], r
    print('selftest ok')


def main():
    if sys.argv[1] == 'writer':
        i, path, ready, go, out, block = sys.argv[2:]
        return writer(int(i), path, int(ready), int(go), out, int(block))
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    r = sp.add_parser('run')
    for k in ('tree', 'arm', 'out', 'work'):
        r.add_argument('--' + k, required=True)
    r.add_argument('--attempt', type=int, required=True)
    r.add_argument('--port-base', type=int, required=True)
    sp.add_parser('summarize').add_argument('--out', required=True)
    sp.add_parser('selftest')
    a = ap.parse_args()
    if a.cmd == 'run':
        return run(a)
    return summarize(a.out) if a.cmd == 'summarize' else selftest()


if __name__ == '__main__':
    main()
