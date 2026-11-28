#!/usr/bin/env python3
"""K188: what stat() costs on the writer's own mount while it streams.

getattr_cost.py --writers N [--seconds S] [--perf OUT]: three members on loopback (tests/k33_daemons.py), one mount;
N processes each write 128 KiB blocks front to back into their own file (cut to 0 at 32 MiB), one process calls
stat() on the first writer's file in a loop. Prints one line: stat calls per second and latency percentiles, bytes
written per second, and with --perf the share of the client's CPU samples that have efs_client_ino_written_end or
overlay_local_size on the stack.

The size scan "shows" if, against a build without it, stat p50 or p99 is over 1.2 times, the stat rate or the write
rate is over 10 % lower, or efs_client_ino_written_end holds over 1 % of the client's samples.

Pin ports on a shared host: python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k188/getattr_cost.py ...
"""
import argparse, multiprocessing, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount  # noqa: E402

BLOCK, CAP = 128 * 1024, 32 * 1024 * 1024


def writer(path, stop, total):
    data = os.urandom(BLOCK)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    at = 0
    while time.monotonic() < stop:
        assert os.pwrite(fd, data, at) == BLOCK
        at += BLOCK
        with total.get_lock():
            total.value += BLOCK
        if at == CAP:
            os.ftruncate(fd, 0)
            at = 0
    os.close(fd)


def statter(path, stop, out):
    took = []
    while time.monotonic() < stop:
        t = time.perf_counter_ns()
        os.stat(path)
        took.append(time.perf_counter_ns() - t)
    took.sort()
    q = lambda f: took[min(len(took) - 1, int(f * len(took)))] / 1000
    out.put((len(took), sum(took) / len(took) / 1000, q(0.5), q(0.9), q(0.99), q(0.999)))


def share(data, symbol):
    """Percent of samples with symbol anywhere on the stack."""
    out = subprocess.run(['perf', 'report', '-i', data, '--children', '-g', 'none', '--percent-limit', '0'],
                         capture_output=True, text=True, timeout=120).stdout
    for line in out.splitlines():
        f = line.split()
        if f and f[-1] == symbol and f[0].endswith('%'):
            return float(f[0].rstrip('%'))
    return 0.0


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--writers', type=int, required=True)
    a.add_argument('--seconds', type=float, default=20)
    a.add_argument('--perf')
    a = a.parse_args()
    ctx = multiprocessing.get_context('fork')
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='efs-k188-cost-', dir=os.environ.get('TMPDIR')))
    c = Cluster(work, 'cost', [1, 2, 3], env)
    try:
        c.start(1, quota='4G')
        for i in (2, 3):
            c.start(i, join=1, quota='4G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = Mount(c, 1, 'a')
        for n in range(a.writers):
            (m.path / f'w{n}').touch()
        stop = time.monotonic() + a.seconds
        total, out = ctx.Value('q', 0), ctx.Queue()
        procs = [ctx.Process(target=writer, args=(m.path / f'w{n}', stop, total)) for n in range(a.writers)]
        procs.append(ctx.Process(target=statter, args=(m.path / 'w0', stop, out)))
        for p in procs:
            p.start()
        if a.perf:
            subprocess.run(['perf', 'record', '-F', '499', '-g', '-o', a.perf, '-p', str(m.p.pid), '--', 'sleep',
                            str(max(1, a.seconds - 2))], check=True, capture_output=True, timeout=a.seconds + 30)
        calls, mean, p50, p90, p99, p999 = out.get(timeout=a.seconds + 60)
        for p in procs:
            p.join(60)
            assert p.exitcode == 0, f'worker rc={p.exitcode}'
        line = (f'writers={a.writers} stat_per_s={calls / a.seconds:.0f} us mean={mean:.1f} p50={p50:.1f} '
                f'p90={p90:.1f} p99={p99:.1f} p999={p999:.1f} write_MB_s={total.value / a.seconds / 1e6:.1f}')
        if a.perf:
            line += (f" samples_pct written_end={share(a.perf, 'efs_client_ino_written_end'):.2f}"
                     f" overlay_local_size={share(a.perf, 'overlay_local_size'):.2f}")
        print(line, flush=True)
        m.close()
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
