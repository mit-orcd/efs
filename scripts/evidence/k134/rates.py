#!/usr/bin/env python3
"""K134: both sides of the writer / utimens loop, each against its own alone rate (the K128 driver measures only the writer's).

Same cluster and file as tests/test_k128_utimens_writer.py (3 loopback daemons, two mounts, a file with 8 active lanes;
mount 2 writes 128 KiB + fsync in a loop, mount 1 calls utimensat in a loop). Three phases of PHASE_S seconds (default 8):
writer alone, utimens loop alone, both. Prints `K134R {json}`: ops per second of each side in each phase, the fractions
(beside / alone) and the writer's longest operation. No assertion: it is a measurement.
Run from the tree under test: python3 scripts/evidence/k134/rates.py   (TMPDIR on the test host; never /data1, /data2). K134_KEEP=1 keeps the work directory (logs) and prints it."""
import json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k128_utimens_writer as gate  # noqa: E402

PHASE_S = float(os.environ.get('PHASE_S', '8'))


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k134r-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    out = {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        m1, m2 = k.Mount(c, 1, 'mnt1'), k.Mount(c, 2, 'mnt2')
        (m2.path / 'd').mkdir()
        wf, uf = m2.path / 'd' / 'f', m1.path / 'd' / 'f'
        fd = os.open(wf, os.O_CREAT | os.O_RDWR, 0o644)
        for i in range(gate.LANES):
            os.pwrite(fd, bytes([65 + i]) * 4096, i * gate.CS)
        os.fsync(fd)
        os.close(fd)
        os.utime(uf, ns=(1, 1))

        def run(with_writer, with_loop):
            stop, res, cnt = threading.Event(), {}, {'n': 0}
            ths = []
            if with_writer:
                ths.append(threading.Thread(target=gate.writer, args=(wf, stop, res)))
            if with_loop:
                def loop():
                    while not stop.is_set():
                        cnt['n'] += 1
                        os.utime(uf, ns=(cnt['n'], 2 * cnt['n']))
                ths.append(threading.Thread(target=loop))
            t0 = time.monotonic()
            for t in ths:
                t.start()
            stop.wait(PHASE_S)
            stop.set()
            for t in ths:
                t.join(timeout=60)
            dt = time.monotonic() - t0
            return dict(writer_ops_s=round(res.get('ops', 0) / dt, 1), writer_longest_ms=round(res.get('longest_ms', 0), 1),
                        writer_errors=res.get('errors', 0), utimens_s=round(cnt['n'] / dt, 1))

        out['writer_alone'] = run(True, False)
        out['utimens_alone'] = run(False, True)
        out['both'] = run(True, True)
        out['writer_fraction'] = round(out['both']['writer_ops_s'] / out['writer_alone']['writer_ops_s'], 2)
        out['utimens_fraction'] = round(out['both']['utimens_s'] / out['utimens_alone']['utimens_s'], 2)
        out['load'] = os.getloadavg()[0]
        print('K134R ' + json.dumps(out), flush=True)
    finally:
        c.stop_all()
    if os.environ.get('K134_KEEP'):  # keep the daemon and mount logs (c/*.log) for a trace
        print('kept', work, flush=True)
        return 0
    subprocess.run(['rm', '-rf', str(work)])
    return 0


if __name__ == '__main__':
    sys.exit(main())
