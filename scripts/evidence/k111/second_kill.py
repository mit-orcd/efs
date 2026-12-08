#!/usr/bin/env python3
"""K111 (X2) live reproducer: a second member killed inside a barrier window.

Private N-member TCP cluster on 127.0.0.1 (ports PORT+1..PORT+N), one writer
mount and one peer mount. Each round, with the cluster whole:
  1. SIGKILL member M, so every stripe written next has a never-acknowledged
     slot (the client publishes it degraded: "degraded acknowledgement" line).
  2. write BYTES of random data (buffered), no fsync; the client's background
     flush PUTs the stripes; the first PUT line in the client log is the clock.
  3. mode down: SIGKILL member A at DELAY_MS after the first PUT line (inside
     A's 200 ms barrier window), then restart M and A.
     mode back: restart M, wait until it listens, SIGKILL A DELAY_MS later,
     restart A.
  4. fsync until it returns 0 (at most --fsync-deadline s), recording every
     rc and its duration.
  5. read the file back through the peer mount (cold cache) and compare with
     what was written.
Evidence per round: JSON line (report.jsonl), the client log slice with the
stripe lines ("fragments=DLM ... need 2", "restarted members: N fragments
proven by their barrier history, N lost"), all daemon and mount logs kept.
The written file is opened, written, fsynced and closed by a separate writer
process: a process holding a descriptor on the mount sends a FUSE FLUSH when its
child execs or closes it, which with two members down waits for the member that
child was about to start.
No product code is touched; no wait or bound of the product is changed (the
only deadline is the driver's own, for the retry fsync loop).
Usage: second_kill.py --rel TREE --root EMPTY_DIR --port P --members 3 --rounds 20
"""
import argparse, hashlib, json, multiprocessing, os, random, re, sys, time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests' / 'live'))
import append_failover as af  # Cluster: private cluster, mounts, SIGKILL/restart

DELAYS_MS = (0, 15, 30, 50, 75, 100, 125, 150, 175, 195)


def log_tail(path, off):
    with open(path, 'rb') as f:
        f.seek(off)
        return f.read().decode('utf-8', 'replace')


def wchar(pid):
    for ln in Path(f'/proc/{pid}/io').read_text().splitlines():
        if ln.startswith('wchar:'):
            return int(ln.split()[1])
    return 0


def wait_first_put(pid, base, deadline_s, burst=256 << 10):
    """Clock: monotonic time when member `pid` has written `burst` bytes more than `base`
    (its share of the stripe fragments arriving), sampled every ms from /proc/<pid>/io."""
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        if wchar(pid) - base >= burst:
            return time.monotonic()
        time.sleep(0.001)
    return None


def wait_up(c, n, deadline_s=90):
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        if all(c.procs[i].poll() is None for i in range(1, n + 1)) and all(c.leader_node(g) for g in (0, 2)):
            return True
        time.sleep(0.5)
    return False


def write_all(fd, data):
    try:
        for off in range(0, len(data), 1 << 20):
            os.write(fd, data[off:off + (1 << 20)])
        return 'ok'
    except OSError as e:
        return f'errno={e.errno}'


def start_node(c, i):
    for f in os.listdir('/proc/self/fd'):
        try:
            to = os.readlink(f'/proc/self/fd/{f}')
        except OSError:
            continue  # listdir's own descriptor
        if to.startswith((f'{c.root.resolve()}/mnt/', f'{c.root.resolve()}/peer/')):
            raise RuntimeError(f'starting node {i} with a mount descriptor open: {to}')
    c.start_node(i)


def fsync_loop(fd, deadline_s):
    rcs, end = [], time.monotonic() + deadline_s
    while True:
        t = time.monotonic()
        try:
            os.fsync(fd)
            rcs.append((0, round(time.monotonic() - t, 3)))
            return rcs
        except OSError as e:
            rcs.append((e.errno, round(time.monotonic() - t, 3)))
        if time.monotonic() > end:
            return rcs
        time.sleep(0.05)  # driver pacing between retries; the product is untouched


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--rel', required=True)
    p.add_argument('--root', required=True)
    p.add_argument('--port', type=int, required=True)
    p.add_argument('--members', type=int, choices=(3, 5), default=3)
    p.add_argument('--rounds', type=int, default=20)
    p.add_argument('--bytes', type=int, default=8 << 20)
    p.add_argument('--seed', type=int, default=111)
    p.add_argument('--fsync-deadline', type=float, default=90.0)
    a = p.parse_args()
    n, rnd = a.members, random.Random(a.seed)
    root = Path(a.root)
    if root.exists() and any(root.iterdir()):
        sys.exit(f'{root} must be empty or absent')
    cfg = SimpleNamespace(root=str(root), rel=a.rel, port=a.port, transport='tcp', quota='8G',
                          client_trace=False, client_label='')
    c = af.Cluster(cfg)
    out = open(root / 'report.jsonl', 'a')
    rc = 1  # a round loop that raises exits non-zero
    logs = root / 'logs'
    fuse_log = logs / 'fuse-mnt.log'
    rows, pids = [], set()
    writer = None
    try:
        for i in range(1, n + 1):
            c.start_node(i, join=True)
            time.sleep(1)
        for _ in range(120):
            r = af.formation_root(c)
            if r.returncode == 0 and re.search(r'\bstatus=0\b', r.stdout):
                break
            time.sleep(1)
        else:
            raise RuntimeError('cluster never formed')
        mnt, peer = c.mount('mnt'), c.mount('peer')
        writer = multiprocessing.get_context('fork').Pool(1)  # owns every descriptor held across a member start
        for rd in range(1, a.rounds + 1):
            mode = 'down' if rd % 2 else 'back'
            delay = DELAYS_MS[(rd // 2) % len(DELAYS_MS)] if mode == 'down' else DELAYS_MS[(rd // 2 + 3) % len(DELAYS_MS)]
            M, A = rnd.sample(range(1, n + 1), 2)
            row = dict(round=rd, members=n, mode=mode, delay_ms=delay, M=M, A=A, fsync=[], note=[])
            data = hashlib.shake_256(f'k111-{a.seed}-{rd}'.encode()).digest(a.bytes)
            want = hashlib.sha256(data).hexdigest()
            fo = fuse_log.stat().st_size
            row['uptime'] = Path('/proc/loadavg').read_text().split()[:3]
            if not wait_up(c, n):
                row['note'].append('cluster not whole before the round'); rows.append(row); break
            c.kill_node(M)
            row['t_kill_M'] = time.time()
            base = wchar(c.procs[A].pid)
            path = mnt / f'r{rd}'
            fd = writer.apply(os.open, (str(path), os.O_CREAT | os.O_WRONLY))
            row['write'] = writer.apply(write_all, (fd, data))
            t_put = wait_first_put(c.procs[A].pid, base, 20)
            row['first_put_seen'] = t_put is not None
            if mode == 'down':
                if t_put is not None:
                    while time.monotonic() < t_put + delay / 1000.0:
                        pass
                c.kill_node(A); row['t_kill_A'] = time.time(); row['kill_after_put_ms'] = None if t_put is None else round((time.monotonic() - t_put) * 1000, 1)
                start_node(c, M); start_node(c, A)
            else:
                start_node(c, M)
                t_up = time.monotonic()
                while time.monotonic() < t_up + delay / 1000.0:
                    pass
                c.kill_node(A); row['t_kill_A'] = time.time(); row['kill_after_put_ms'] = None if t_put is None else round((time.monotonic() - t_put) * 1000, 1)
                start_node(c, A)
            row['whole'] = wait_up(c, n)
            t0 = time.monotonic()
            allrc = writer.apply(fsync_loop, (fd, a.fsync_deadline))
            row['fsync'] = allrc[:3] + ([['...', len(allrc) - 4]] if len(allrc) > 4 else []) + allrc[-1:] if len(allrc) > 4 else allrc
            row['fsync_attempts'], row['fsync_eio'] = len(allrc), sum(1 for x in allrc if x[0])
            allrc = [allrc[0], allrc[-1]]
            row['fsync_total_s'] = round(time.monotonic() - t0, 3)
            row['first_fsync_eio'] = allrc[0][0] != 0
            row['fsync_ok'] = allrc[-1][0] == 0
            try:
                writer.apply(os.close, (fd,))
            except OSError as e:
                row['close'] = f'errno={e.errno}'
            try:
                got = hashlib.sha256((peer / f'r{rd}').read_bytes()).hexdigest()
                row['peer_read'] = 'match' if got == want else 'MISMATCH'
            except OSError as e:
                row['peer_read'] = f'errno={e.errno}'
            sl = log_tail(fuse_log, fo)
            (logs / f'round-{rd:03d}.fuse.slice').write_text(sl)
            row['degraded_acks'] = sl.count('degraded acknowledgement')
            row['stripe_need2'] = len(set(re.findall(r'chunk=(\d+) gen=(\w+) nodes=[\d,]+ fragments=\w+: \d of 3 durable; need 2', sl)))
            row['frag_states'] = sorted(set(re.findall(r'fragments=([DPLMK?]{3})', sl)))
            m = re.findall(r'restarted members: (\d+) fragments proven by their barrier history, (\d+) lost', sl)
            row['barrier_proven'] = sum(int(x[0]) for x in m)
            row['lost_frags'] = sum(int(x[1]) for x in m)
            try:
                os.unlink(str(mnt / f'r{rd}'))
            except OSError as e:
                row['note'].append(f'unlink errno={e.errno}')
            print(json.dumps(row), flush=True)
            out.write(json.dumps(row) + '\n'); out.flush()
            rows.append(row)
        verdict = dict(rounds=len(rows),
                       first_eio=sum(r.get('first_fsync_eio', False) for r in rows),
                       eio_for_good=sum(1 for r in rows if r.get('fsync') and not r.get('fsync_ok')),
                       mismatch=sum(1 for r in rows if r.get('peer_read') == 'MISMATCH'),
                       bad_readback=sum(1 for r in rows if r.get('peer_read') != 'match'),  # a readback that fails with errno=N is not a match
                       write_errors=sum(1 for r in rows if r.get('write') != 'ok'))
        print('VERDICT', json.dumps(verdict), flush=True)
        # Pass (K111 Owed): every round ran, every write succeeded, no fsync stayed at EIO, every readback matches.
        ok = verdict['rounds'] == a.rounds and not verdict['eio_for_good'] and not verdict['bad_readback'] and not verdict['write_errors']
        print('VERDICT K111', 'PASS' if ok else 'FAIL', flush=True)
        rc = 0 if ok else 1
        out.write(json.dumps(dict(verdict=verdict)) + '\n')
    finally:
        for i, pr in c.procs.items():
            pids.add(pr.pid)
        for nm, pr in list(c.clients.items()):
            pids.add(pr.pid)
        (root / 'pids.txt').write_text('\n'.join(map(str, sorted(pids))) + '\n')
        if writer:
            writer.terminate(); writer.join()  # its descriptor would keep the mount busy
        try:
            c.stop_all()
        except Exception as e:
            print('stop_all failed:', repr(e), flush=True)
            for pr in list(c.procs.values()) + list(c.clients.values()):
                if pr.poll() is None:
                    pr.kill()
    return rc


if __name__ == '__main__':
    sys.exit(main())
