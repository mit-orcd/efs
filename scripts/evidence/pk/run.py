#!/usr/bin/env python3
"""Packer compaction measurements on a private 3-member loopback cluster.

    python3 scripts/evidence/pk/run.py MODE --work DIR --out DIR [--port-base 18700]

Run from a built Linux tree (efs-fuse, efs-mgmt, tests/faults/efsd), normally one
patched with instrument.py. Starts its own daemons and mounts on 127.0.0.1 ports
port-base+1..3, and stops only those. Stores go under --work, logs and samples
under --out. The EFS_FAULTS daemon runs with product timings except where a mode
says otherwise; the daily compaction window is pinned 12 h away in every mode.

converge  d4_progress.py load (--load-s, --threads), files kept, then idle until
          compacted_total is unchanged for --flat-s (or --max-s); then 500
          truncates and 240 s more (index refresh triggers).
stuck     two sets of 8 KiB files in one directory (one metadata group), packed one
          after the other and holed; every survivor of set A is held open. Minimum age 2 s, compaction idle 20 s. --hold-s with the
          files open, then they close and --release-s more.
holes     see holes() below; ends when compacted_total and the holed and underfilled
          counts are unchanged for --flat-s (or at --max-s).
pending   writers run while the leader of group 0 has its apply of that group
          stalled (EFS_FAULT_GROUP_APPLY_FILE) until it reports a failed
          admission; --idle-s idle; then leadership of both groups moves.
          Minimum age 2 s.
"""
import argparse, glob, json, os, random, re, resource, shutil, subprocess, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'scripts'))
import k33_daemons  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument('mode', choices=['converge', 'holes', 'stuck', 'pending'])
p.add_argument('--work', required=True)
p.add_argument('--out', required=True)
p.add_argument('--port-base', type=int, default=18700)
p.add_argument('--quota', default='20G')
p.add_argument('--load-s', type=float, default=120)
p.add_argument('--threads', type=int, default=8)
p.add_argument('--flat-s', type=float, default=600)
p.add_argument('--max-s', type=float, default=10800)
p.add_argument('--files', type=int, default=4000)
p.add_argument('--hold-s', type=float, default=300)
p.add_argument('--release-s', type=float, default=240)
p.add_argument('--idle-s', type=float, default=200)
p.add_argument('--stalls', type=int, default=3)
a = p.parse_args()

work, out = Path(a.work), Path(a.out)
work.mkdir(parents=True)
out.mkdir(parents=True, exist_ok=True)
ports = [a.port_base + i for i in (1, 2, 3)]
k33_daemons.free_ports = lambda n: ports[:n]

env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env.pop('EFS_GC_DISABLE', None)
_m = time.gmtime().tm_hour * 60 + time.gmtime().tm_min
env['EFS_FAULT_PACK_COMPACT_DAILY_START_MIN'] = str((_m + 720) % 1440)
env['EFS_QUERY_STAGE_TRACE'] = '1'
env['EFS_PKI_LOG'] = str(out / 'pki')
if a.mode != 'converge':
    env['EFS_FAULT_PACK_MIN_AGE_MS'] = '2000'
if a.mode == 'stuck':
    env['EFS_FAULT_PACK_COMPACT_IDLE_S'] = '20'


def phase(name):
    line = f'{time.time():.1f} {name}'
    print(line, flush=True)
    with open(out / 'phases.txt', 'a') as f:
        f.write(line + '\n')


c = k33_daemons.Cluster(work, 'c', [1, 2, 3], env)
mounts = []


def summary():
    rc, text = k33_daemons.mgmt(env, 'pack-compact', c.ep(1), '0')
    return text


def total(text, key):
    return sum(int(x) for x in re.findall(rf'\b{key}=(\d+)', text))


def sample(mount=None):
    row = {'t': time.time(), 'pack': summary()}
    if mount is not None:
        r = subprocess.run([sys.executable, str(mount.path / '.efs' / 'stats'), '--json'],
                           capture_output=True, text=True, timeout=60)
        row['stats'] = r.stdout if r.returncode == 0 else f'rc={r.returncode} {r.stderr[:200]}'
    row['disk_kib'] = {i: int(subprocess.run(['du', '-sk', str(c.dir / f'n{i}')], capture_output=True,
                                             text=True).stdout.split()[0]) for i in (1, 2, 3)}
    with open(out / 'samples.jsonl', 'a') as f:
        f.write(json.dumps(row) + '\n')
    return row


def watch(seconds, every, mount=None):
    end = time.time() + seconds
    while True:
        row = sample(mount)
        if time.time() >= end:
            return row
        time.sleep(every)
        c.check_alive()


def wait_until(what, cond, timeout, every=1.0):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(every)
        c.check_alive()
    raise AssertionError(f'not seen within {timeout} s: {what}')


def body(name, i):
    return (f'{name}-{i}\n'.encode() * 1025)[:8192]


def write_files(d, name, n):
    for i in range(n):
        with open(d / f'{name}{i:06d}', 'wb') as f:
            f.write(body(name, i))


def converge(load, fg):
    import d4_progress
    phase('load')
    rc = d4_progress.main(['--mount', str(load.path), '--fg-mount', str(fg.path), '--seed', c.ep(1),
                           '--mgmt', str(k33_daemons.MGMT), '--out', str(out / 'd4'), '--keep',
                           '--load-s', str(a.load_s), '--threads', str(a.threads), '--drain-s', '5',
                           '--stall-s', '60'])
    phase(f'idle (driver rc={rc}; its 5 s drain bound is expected to fail)')
    start = last = time.time()
    moved = -1
    while True:
        row = sample(fg)
        now_moved = total(row['pack'], 'compacted_total')
        if now_moved != moved:
            moved, last = now_moved, row['t']
        if row['t'] - last >= a.flat_s:
            phase(f'flat: compacted_total={moved} unchanged for {a.flat_s} s')
            break
        if row['t'] - start >= a.max_s:
            phase(f'max: compacted_total={moved} still changing at {a.max_s} s')
            break
        time.sleep(15)
        c.check_alive()
    files = []
    for root, dirs, names in os.walk(load.path):
        dirs[:] = [x for x in dirs if x != '.efs']
        files += [os.path.join(root, n) for n in names]
        if len(files) >= 500:
            break
    phase(f'truncate {min(500, len(files))} files')
    for path in files[:500]:
        os.truncate(path, os.path.getsize(path) // 2)
    phase('after-truncate')
    watch(240, 10, fg)


def stuck(load, fg):
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
    held = []
    d = load.path / 'f'  # one directory: both sets are packed by one metadata group
    d.mkdir()
    phase('write set A')
    write_files(d, 'a', a.files)
    wait_until('A packed', lambda: total(summary(), 'files_packed') >= a.files, 180)
    phase('write set B')
    write_files(d, 'b', a.files)
    wait_until('B packed', lambda: total(summary(), 'files_packed') >= 2 * a.files, 180)
    phase('hold set A open')
    for i in range(a.files):
        if i % 8:
            held.append(os.open(d / f'a{i:06d}', os.O_RDONLY))
    phase('punch holes: every 8th of A, every 2nd of B')
    for i in range(0, a.files, 8):
        os.unlink(d / f'a{i:06d}')
    for i in range(0, a.files, 2):
        os.unlink(d / f'b{i:06d}')
    phase(f'held ({len(held)} files open)')
    watch(a.hold_s, 5)
    phase('release set A')
    for fd in held:
        os.close(fd)
    phase('released')
    watch(a.release_s, 5)
    for i in range(1, a.files, 2):  # survivors read back exactly after the moves
        for name in 'ab':
            assert (d / f'{name}{i:06d}').read_bytes() == body(name, i), f'{name}{i} differs'
    phase('survivors exact')


def holes(load, fg):
    """The state a long d4 load leaves, without the 10 minutes of churn: --files files of d4's
    sizes (1 B to 8 KiB), all packed, then every eighth unlinked, so every segment has holes.
    Then idle on the product compaction schedule until nothing holed is left."""
    n = a.files // a.threads

    def writer(k):
        rnd = random.Random(k)
        d = load.path / f'w{k}'
        d.mkdir()
        for i in range(n):
            with open(d / f'f{i:06d}', 'wb') as f:
                f.write(rnd.randbytes(rnd.randint(1, 8192)))

    phase(f'write {n * a.threads} files')
    threads = [threading.Thread(target=writer, args=(k,)) for k in range(a.threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wait_until('all packed', lambda: total(summary(), 'files_packed') >= n * a.threads, 600, 5)
    phase('unlink every eighth')
    for k in range(a.threads):
        for i in range(0, n, 8):
            os.unlink(load.path / f'w{k}' / f'f{i:06d}')
    phase('idle')
    start = last = time.time()
    seen = None
    while True:
        row = sample(fg)
        now_seen = tuple(total(row['pack'], k) for k in ('compacted_total', 'holed', 'underfilled'))
        if now_seen != seen:
            seen, last = now_seen, row['t']
        if row['t'] - last >= a.flat_s or row['t'] - start >= a.max_s:
            phase(f'end: compacted_total, holed, underfilled = {seen}; unchanged for {row["t"] - last:.0f} s')
            return
        time.sleep(15)
        c.check_alive()


def pki(node_id):
    try:
        return Path(f'{out / "pki"}.{node_id}').read_text()
    except FileNotFoundError:
        return ''


def pending(load, fg):
    stop = threading.Event()

    def writer(k):
        d = load.path / f'w{k}'
        d.mkdir()
        i = 0
        while not stop.is_set():
            with open(d / f'f{i:06d}', 'wb') as f:
                f.write(os.urandom(8192))
            i += 1

    threads = [threading.Thread(target=writer, args=(k,)) for k in range(4)]
    phase('writers start')
    for t in threads:
        t.start()
    try:
        wait_until('packing', lambda: total(summary(), 'files_packed') >= 2000, 120)
        for n in range(a.stalls):
            led = c.leader_placement(1)
            by_id = {c.node_id(i): i for i in c.ports}
            nid = led[0]
            hold = out / f'hold-{by_id[nid]}'
            before = len(re.findall(r'admit g=0 .* rc=-', pki(nid)))
            phase(f'stall {n + 1}: node {nid} apply of group 0 held')
            hold.write_text('0\n')
            try:
                wait_until('a failed admission', lambda: len(re.findall(r'admit g=0 .* rc=-', pki(nid))) > before,
                           60, 0.1)
            finally:
                hold.unlink()
            phase(f'stall {n + 1}: released')
            packed = total(summary(), 'files_packed')
            wait_until('packing again', lambda: total(summary(), 'files_packed') >= packed + 2000, 180)
    finally:
        stop.set()
        for t in threads:
            t.join()
    phase('idle')
    watch(a.idle_s, 10)
    led = c.leader_placement(1)
    for group, nid in sorted(led.items()):
        by_id = {c.node_id(i): i for i in c.ports}
        to = next(x for x in sorted(by_id) if x != nid)
        wait_until(f'step down group {group}',
                   lambda: k33_daemons.mgmt(env, 'raft-step-down', c.ep(by_id[nid]), str(group), str(to))[0] == 0, 60)
    phase(f'leaders moved from {led}')
    watch(120, 10)


try:
    extra = {i: ({'EFS_FAULT_GROUP_APPLY_FILE': str(out / f'hold-{i}')} if a.mode == 'pending' else {})
             for i in (1, 2, 3)}
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota=a.quota, extra_env=extra[i])
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', 60)
    c.wait_members([1, 2, 3], 3)
    mounts.append(k33_daemons.Mount(c, 1, 'mnt-l'))
    mounts.append(k33_daemons.Mount(c, 2, 'mnt-f'))
    {'converge': converge, 'holes': holes, 'stuck': stuck, 'pending': pending}[a.mode](*mounts)
    phase('final')
    (out / 'final-pack.txt').write_text(summary())
    phase('done')
finally:
    for m in mounts:
        m.close()
    c.stop_all()
    for log in glob.glob(str(c.dir / '*.log')):
        shutil.copy(log, out)
    phase('stopped')
