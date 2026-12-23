#!/usr/bin/env python3
"""One mount rewrites 4 KiB pieces of the same eight 128 KiB parts, fsync() after each round; prints the mount's PUTs and
replays (cost_count.py). THREADS threads each own every THREADS-th piece; COST_FSYNC_EVERY and COST_ROUNDS change the shape; values are checked from a second mount.
usage: cost.py THREADS   (built tree: make all tests/faults/efsd; EFS_STORE_ROOT and TMPDIR set)"""
import mmap, os, random, re, sys, tempfile, threading
from pathlib import Path

root = Path(__file__).resolve().parents[3]
SLOT, SLOTS, ROUNDS = 4096, 8 * 32, int(os.environ.get('COST_ROUNDS', '100'))
EVERY = int(os.environ.get('COST_FSYNC_EVERY', '8'))  # 0: no fsync(), only the close()


def value(rnd, s):
    return ((rnd << 32) | s).to_bytes(8, 'little') * (SLOT // 8)


def main(threads):
    sys.path.insert(0, str(root / 'tests'))
    import k33_daemons as k
    work = Path(tempfile.mkdtemp(prefix='efs-k500c-', dir=os.environ.get('TMPDIR')))
    env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    errors, syncs = [], []
    try:
        c.start(1, join=None)
        c.start(2, join=1)
        c.start(3, join=1)
        c.wait_members([1, 2, 3], 3)
        a = k.Mount(c, 1, 'a')
        with open(a.path / 'f', 'wb') as f:
            f.write(b''.join(value(0, s) for s in range(SLOTS)))
            os.fsync(f.fileno())

        def run(t):
            fd = os.open(a.path / 'f', os.O_WRONLY)
            mine = list(range(t, SLOTS, threads))
            rng = random.Random(t)
            try:
                for rnd in range(1, ROUNDS + 1):
                    rng.shuffle(mine)
                    for n, s in enumerate(mine):
                        os.pwrite(fd, value(rnd, s), s * SLOT)
                        if EVERY and (n % EVERY == EVERY - 1 or n == len(mine) - 1):
                            os.fsync(fd)
                            syncs.append(1)
                os.close(fd)
            except OSError as e:
                errors.append(repr(e))

        # the file's own descriptor was closed above: the writer threads open their own
        ts = [threading.Thread(target=run, args=(t,)) for t in range(threads)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        r = k.Mount(c, 3, 'r')
        data = (r.path / 'f').read_bytes()
        r.close()
        bad = sum(data[s * SLOT:(s + 1) * SLOT] != value(ROUNDS, s) for s in range(SLOTS))
        a.close()
        got = re.findall(r'efs: k500cost puts=(\d+) replays=(\d+) overlap=(\d+)', a.logp.read_text(errors='replace'))
        puts, replays, overlap = got[-1] if got else ('noline',) * 3
        print(f'COST threads={threads} errors={len(errors)} wrong={bad} fsyncs={len(syncs)} puts={puts} replays={replays} overlap={overlap}')
        for e in errors[:4]:
            print(e)
    finally:
        c.stop_all()


if __name__ == '__main__':
    main(int(sys.argv[1]))
