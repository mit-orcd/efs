#!/usr/bin/env python3
"""K018 concurrent load (test code): eight writers on two mounts, shared and own files, packed small files.

    k018_conc.py small MOUNT_A MOUNT_B LOGDIR SEED SMALL
    k018_conc.py mix MOUNT_A MOUNT_B LOGDIR SEED FOLDS.json EFS_MGMT HOST:PORT[,...] SHARED SHARED_MIB OWN OWN_MIB WRITE_MIB

LOGDIR is on this host's local disk. Each writer appends to its own file there: "I <op>" fsynced before an
operation, "C" fsynced after it; k018_check.py replay turns the logs into the manifest. Every byte written is
k018_check.content(key), so the expected content does not depend on how the writers interleave: in a shared file
each region has one owner and is always rewritten whole; truncate and unlink happen only to files one worker owns.
The seed repeats each worker's sequence, not the interleaving. K018_FAIL_AT=N makes worker 3 fail its Nth
operation (the self-check that one writer's failure fails the load).
"""
import errno, json, multiprocessing, os, random, sys, threading, time, subprocess
from pathlib import Path
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
sys.path.insert(0, str(HERE.parent))
import b_checks as b                 # noqa: E402
from k018_check import content       # noqa: E402

K = 1024
MIB = K * K
PAGE, CHUNK = 4 * K, 128 * K
WORKERS = 8                          # four per mount
BLOCK = 8 * CHUNK                    # shared-file layout unit
DIRS = 8                             # half are deleted whole, half partly


class Writer:
    """One log. Every operation: intent, syscalls, fsync, commit."""

    def __init__(self, mounts, logdir, name, seed, mount):
        self.roots = mounts
        self.mount = mount
        self.log = open(os.path.join(logdir, name + '.ops'), 'x')
        self.tag = f'{seed}:{name}'
        self.n = 0
        self.ops = {}
        self.written = 0

    def path(self, name, mount=None):
        return os.path.join(self.roots[self.mount if mount is None else mount], name)

    def note(self, text):
        self.log.write(text + '\n')
        self.log.flush()
        os.fsync(self.log.fileno())

    def run(self, op, kind, intent, call):
        self.n += 1
        self.note('I ' + intent)
        try:
            if os.environ.get('K018_FAIL_AT') == str(self.n) and self.tag.endswith('3-w3'):
                raise OSError(errno.EIO, 'forced by K018_FAIL_AT')
            call()
        except OSError as e:
            sys.exit(f'ERRNO worker={self.tag} op={op} mount={self.mount} intent="{intent}" errno={e.errno} {e}')
        self.note('C')
        self.ops[kind] = self.ops.get(kind, 0) + 1

    def pwrite(self, fd, data, off):
        n = os.pwrite(fd, data, off)
        if n != len(data):
            raise OSError(errno.EIO, f'short write {n} of {len(data)} at {off}')
        os.fsync(fd)
        self.written += n

    def key(self):
        return f'{self.tag}:{self.n + 1}'

    def write(self, name, off, length, kind, fd=None):
        key = self.key()
        data = content(key, length)

        def call():
            if fd is not None:
                self.pwrite(fd, data, off)
                return
            own = os.open(self.path(name), os.O_WRONLY)
            try:
                self.pwrite(own, data, off)
            finally:
                os.close(own)
        self.run('pwrite', kind, f'W {name} {off} {length} {key}', call)

    def create(self, name, length, kind='create'):
        def make():
            os.close(os.open(self.path(name), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        self.run('create', kind, f'N {name}', make)
        for off in range(0, length, 4 * MIB):
            self.write(name, off, min(4 * MIB, length - off), 'fill')

    def truncate(self, name, length, kind):
        def call():
            fd = os.open(self.path(name), os.O_WRONLY)
            try:
                os.ftruncate(fd, length)
                os.fsync(fd)
            finally:
                os.close(fd)
        self.run('ftruncate', kind, f'T {name} {length}', call)

    def unlink(self, name, kind):
        def call():
            path = self.path(name)
            os.unlink(path)
            fd = os.open(os.path.dirname(path), os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        self.run('unlink', kind, f'D {name}', call)


def small_names(count):
    return [(f'k018/{"dead" if d < DIRS // 2 else "mix"}-{d}/s{i}', d) for d in range(DIRS)
            for i in range(count // DIRS)]


def small(a, z, logdir, seed, count):
    os.makedirs(logdir)
    w = Writer([a, z], logdir, '1-small', seed, 0)
    os.mkdir(w.path('k018'))
    for d in range(DIRS):
        os.mkdir(w.path(f'k018/{"dead" if d < DIRS // 2 else "mix"}-{d}'))
    rng = random.Random(f'{seed}:small')
    for i, (name, _) in enumerate(small_names(int(count))):
        w.mount = i % 2
        w.create(name, rng.randrange(1, 16 * K + 1))
    print(f'small: files={w.ops["create"]} bytes={w.written}')


def regions(size):
    """Fixed regions of a shared file: (offset, length, owner, interleaved). In each 1 MiB block chunks 0-3 are
    4 KiB pages taken in turn by all workers, chunks 4 and 5 are one whole-chunk region each and 6-7 one region."""
    out = []
    for blk in range(size // BLOCK):
        base = blk * BLOCK
        for p in range(4 * CHUNK // PAGE):
            out.append((base + p * PAGE, PAGE, p % WORKERS, True))
        for i, (c, n) in enumerate(((4, 1), (5, 1), (6, 2))):
            out.append((base + c * CHUNK, n * CHUNK, (3 * blk + i) % WORKERS, False))
    return out


def worker(wid, a, z, logdir, seed, cfg, smalls, packed, stop, result):
    w = Writer([a, z], logdir, f'3-w{wid}', seed, wid % 2)
    rng = random.Random(f'{seed}:{wid}')
    try:
        # packed small files first: overwrite or delete only ones whose row was seen packed
        for i, (name, d) in enumerate(smalls):
            if i % WORKERS != wid or stop.is_set():
                continue
            dead = d < DIRS // 2
            if not dead and rng.random() >= 0.5:
                continue
            was = 'packed' if name in packed else 'unpacked'
            if dead or rng.random() < 0.5:
                w.unlink(name, f'small-{was}-deleted')
            else:
                size = os.stat(w.path(name)).st_size
                off = rng.randrange(size)
                w.write(name, off, rng.randrange(1, size - off + 1), f'small-{was}-overwritten')
        fds = []
        for s in range(cfg['shared']):
            fds.append(os.open(w.path(f'k018/shared-{s}'), os.O_WRONLY))
        mine = [r for r in regions(cfg['shared_mib'] * MIB) if r[2] == wid]
        folding = [r for r in mine if r[3] and r[0] < 4 * BLOCK]   # hot chunks: all workers meet there
        low, high = cfg['own_mib'] * MIB // 2, cfg['own_mib'] * MIB * 3 // 2
        own, size = [], {}
        for i in range(cfg['own']):
            name = f'k018/own-{wid}-{i}'
            size[name] = cfg['own_mib'] * MIB
            w.create(name, size[name])
            own.append(name)
        target = w.written + cfg['write_mib'] * MIB   # rewrites only: the fill above is not counted
        serial = 0
        while w.written < target and not stop.is_set():
            if rng.random() < 0.5:
                pick = folding if rng.random() < 0.8 else mine
                for _ in range(8):
                    off, length, _, _ = rng.choice(pick)
                    s = rng.randrange(cfg['shared'])
                    w.write(f'k018/shared-{s}', off, length, 'shared', fd=fds[s])
                continue
            i = rng.randrange(len(own))
            name, n = own[i], size[own[i]]
            op = rng.choice(('chunks', 'chunks', 'big', 'big', 'partial', 'partial', 'shrink', 'grow', 'delete'))
            if op == 'chunks':
                length = CHUNK * rng.randrange(1, 9)
                w.write(name, CHUNK * rng.randrange((n - length) // CHUNK), length, 'whole-chunk')
            elif op == 'big':
                length = min(4 * MIB, n)
                w.write(name, rng.randrange(n - length + 1), length, 'multi-chunk')
            elif op == 'partial':
                off = rng.randrange(n - 1)
                w.write(name, off, rng.randrange(1, min(64 * K, n - off) + 1), 'partial')
            elif op == 'shrink' and n > low:
                size[name] = max(low, n - rng.randrange(1, 8 * MIB))
                w.truncate(name, size[name], 'shrink')
            elif op == 'grow' and n < high:
                to = min(high, n + rng.randrange(1, 8 * MIB))
                w.truncate(name, to, 'grow')
                w.write(name, n, to - n, 'grow-write')
                size[name] = to
            elif op == 'delete' and rng.random() < 0.3:
                w.unlink(name, 'delete')
                serial += 1
                own[i] = name = f'k018/own-{wid}-{i}-{serial}'
                size[name] = cfg['own_mib'] * MIB
                w.create(name, size[name])
        for fd in fds:
            os.close(fd)
        result.put((w.ops, w.written))
    except BaseException as e:
        stop.set()
        print(f'worker {wid} failed: {e}', flush=True)
        raise SystemExit(1)


def rows_of(cluster, ino, eps):
    return {r['ci']: r for r in cluster.chunks(ino, eps)}


def sample(cluster, eps, shared, mgmt, done, folds, bare, peak):
    """Poll the hot interleaved chunks (partial writes only) and reclaim. A fold is a new base generation on a
    chunk whose previous sample showed live spans; a new base with no chain before it is counted apart."""
    last = {}
    turn = 0
    while not done.is_set():
        name, ino = shared[turn % len(shared)]
        turn += 1
        try:
            for ci, r in rows_of(cluster, ino, eps).items():
                if ci < 32 and ci % 8 < 4:
                    before = last.get((name, ci))
                    if before is not None and before[0] != r['obj_gen']:
                        into = folds if before[1] else bare
                        into[name, ino, ci] = into.get((name, ino, ci), 0) + 1
                    last[name, ci] = r['obj_gen'], sum(s['len'] > 0 for s in r['span'])
            out = subprocess.run([mgmt, 'gc-status', eps[turn % len(eps)]], capture_output=True, text=True,
                                 timeout=30).stdout
            for key in ('pending_estimate', 'reclaim_pending_bytes'):
                for part in out.split():
                    if part.startswith(key + '='):
                        peak[key] = max(peak.get(key, 0), int(part.split('=')[1]))
        except Exception as e:     # a sample, not a check: the pass marks need the folds it does see
            print(f'sample: {e}', flush=True)
        done.wait(0.3)


def mix(a, z, logdir, seed, folds_out, mgmt, eps, *sizes):
    cfg = dict(zip(('shared', 'shared_mib', 'own', 'own_mib', 'write_mib'), map(int, sizes)))
    eps = eps.split(',')
    cluster = b.Cluster(mgmt, eps[0])
    start = time.time()
    setup = Writer([a, z], logdir, '2-setup', seed, 0)
    smalls = small_names(sum(1 for t in Path(logdir, '1-small.ops').read_text().splitlines() if t.startswith('I N ')))
    packed = {n for n, _ in smalls if any(r['packed'] for r in cluster.chunks(os.stat(setup.path(n)).st_ino, eps))}
    print(f'seed={seed} {cfg} small={len(smalls)} packed_before={len(packed)}', flush=True)
    shared = []
    for s in range(cfg['shared']):
        name = f'k018/shared-{s}'
        setup.create(name, cfg['shared_mib'] * MIB)
        shared.append((name, os.stat(setup.path(name)).st_ino))
    ctx = multiprocessing.get_context('fork')
    stop, result = ctx.Event(), ctx.Queue()
    procs = [ctx.Process(target=worker, args=(i, a, z, logdir, seed, cfg, smalls, packed, stop, result))
             for i in range(WORKERS)]
    for p in procs:
        p.start()
    done, folds, bare, peak = threading.Event(), {}, {}, {}
    sampler = threading.Thread(target=sample, args=(cluster, eps, shared, mgmt, done, folds, bare, peak))
    sampler.start()
    got = []
    while len(got) < WORKERS and not stop.is_set() and any(p.is_alive() for p in procs):
        while not result.empty():
            got.append(result.get())
        time.sleep(0.5)
    for p in procs:
        p.join()
    done.set()
    sampler.join()
    while not result.empty():
        got.append(result.get())
    if any(p.exitcode for p in procs) or len(got) != WORKERS:
        sys.exit(f'load failed: exit codes {[p.exitcode for p in procs]}')
    ops, written = {}, setup.written
    for o, n in got:
        written += n
        for k, v in o.items():
            ops[k] = ops.get(k, 0) + v
    out = [dict(name=n, ino=i, ci=c, folds=v) for (n, i, c), v in sorted(folds.items())]
    Path(folds_out).write_text(json.dumps(out, indent=1))
    print(f'load: seconds={time.time() - start:.0f} written_bytes={written} ops={dict(sorted(ops.items()))}')
    print(f'folds: chunks={len(out)} seen={sum(f["folds"] for f in out)} new_bases_without_a_chain={sum(bare.values())} '
          f'reclaim_peak={peak}')
    need = ('shared', 'whole-chunk', 'multi-chunk', 'partial', 'shrink', 'grow', 'delete', 'small-packed-deleted',
            'small-packed-overwritten')
    missing = [k for k in need if not ops.get(k)]
    if missing or not out:
        sys.exit(f'load incomplete: never ran {missing}, folded chunks={len(out)}')


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 2 else None
    if mode not in ('small', 'mix'):
        sys.exit(__doc__)
    (small if mode == 'small' else mix)(*sys.argv[2:])
