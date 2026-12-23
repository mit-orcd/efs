#!/usr/bin/env python3
"""K500 mounted cell: two mounts write their own 512-byte slots, interleaved, in the same 128 KiB parts.

Three members (loopback). Mounts A and B each run one writer process of THREADS threads; a thread owns every slot
s with s % 2 == its mount and s // 2 % THREADS == its number, and in each of ROUNDS rounds writes all of them (direct,
value = round and slot) and calls fsync(). No two writers touch a byte. After both ended without an error a third mount
reads the file: every slot must hold the last round. Prints one K500RUN line and the mounts' counter lines.

usage: cell.py   (from a built tree: make all tests/faults/efsd; EFS_STORE_ROOT and TMPDIR set)"""
import mmap, os, random, re, subprocess, sys, tempfile, threading
from pathlib import Path

root = Path(__file__).resolve().parents[3]
PART, SLOT, PARTS, THREADS = 128 * 1024, 512, 8, 4
ROUNDS = int(os.environ.get('K500_ROUNDS', '40'))
SLOTS = PARTS * PART // SLOT


def value(rnd, s):
    return ((rnd << 32) | s).to_bytes(8, 'little') * (SLOT // 8)


def writer(path, mount):
    errors = []

    def run(t):
        fd = os.open(path, os.O_WRONLY)  # every open is FOPEN_DIRECT_IO; O_DIRECT itself would require 4 KiB
        buf = mmap.mmap(-1, SLOT)
        mine = [s for s in range(SLOTS) if s % 2 == mount and s // 2 % THREADS == t]
        rng = random.Random(mount * 100 + t)
        try:
            for rnd in range(1, ROUNDS + 1):
                rng.shuffle(mine)
                for s in mine:
                    buf[:] = value(rnd, s)
                    assert os.pwrite(fd, buf, s * SLOT) == SLOT
                os.fsync(fd)
        except (OSError, AssertionError) as e:
            errors.append(f'mount {mount} thread {t} round {rnd}: {e!r}')
        try:
            os.close(fd)
        except OSError as e:
            errors.append(f'mount {mount} thread {t} close: {e!r}')

    ts = [threading.Thread(target=run, args=(t,)) for t in range(THREADS)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    print('\n'.join(errors))
    return 1 if errors else 0


def main():
    sys.path.insert(0, str(root / 'tests'))
    import k33_daemons as k
    work = Path(tempfile.mkdtemp(prefix='efs-k500-', dir=os.environ.get('TMPDIR')))
    env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    try:
        c.start(1, join=None)
        c.start(2, join=1)
        c.start(3, join=1)
        c.wait_members([1, 2, 3], 3)
        a = k.Mount(c, 1, 'a')
        with open(a.path / 'f', 'wb') as f:
            f.write(b''.join(value(0, s) for s in range(SLOTS)))
            os.fsync(f.fileno())
        b = k.Mount(c, 2, 'b')
        ws = [subprocess.Popen([sys.executable, __file__, 'writer', str(m.path / 'f'), str(i)], stdout=subprocess.PIPE,
                               text=True) for i, m in enumerate((a, b))]
        outs = [w.communicate(timeout=600)[0].strip() for w in ws]
        failed = [o for w, o in zip(ws, outs) if w.returncode]
        r = k.Mount(c, 3, 'r')
        data = (r.path / 'f').read_bytes()
        r.close()
        lost, older, zero = [0, 0], 0, 0
        for s in range(SLOTS):
            got = data[s * SLOT:(s + 1) * SLOT]
            if got != value(ROUNDS, s):
                lost[s % 2] += 1
                zero += not any(got)
                older += any(got == value(rnd, s) for rnd in range(ROUNDS))
        logs = []
        for m in (a, b):
            m.close()
            logs.append(m.logp.read_text(errors='replace'))
        lines = [re.findall(r'efs: k500 window=(\d+) moved=(\d+)', t) for t in logs]
        deg = [re.findall(r'degraded acknowledgements at unmount:(.*)', t) for t in logs]
        counted = all(lines)
        print('K500RUN errors=%d lost_A=%d lost_B=%d older=%d zero=%d bytes=%d window=%s moved=%s degraded_nonzero=%s' %
              (len(failed), lost[0], lost[1], older, zero, len(data),
               sum(int(x[-1][0]) for x in lines) if counted else 'noline',
               sum(int(x[-1][1]) for x in lines) if counted else 'noline',
               sum(bool(re.search(r'=[1-9]', x[-1])) for x in deg) if all(deg) else 'noline'))
        for o in failed:
            print(o[:600])
        return 1 if failed else 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(writer(sys.argv[2], int(sys.argv[3])) if sys.argv[1:2] == ['writer'] else main())
