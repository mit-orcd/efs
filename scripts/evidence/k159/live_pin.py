#!/usr/bin/env python3
"""K159 step 2, review question 2, live: a pid that gets ESTALE on open and then never opens again keeps its pin (an
open lease) until the open retry worker expires it (about EFS_IO_TIMEOUT_MS plus a second), and the pin does not block
another client's rename, unlink or truncate of the file. Run on a COPY patched with scripts/evidence/k159/trace_patch.py
`wait-free` (ESTALE becomes common; the K159P lines and `-d` on mount B are needed): three daemons, mount A (node 1,
the other client) and mount B (node 2). A churns d/f (write tmp, rename over f, unlink f). For each target d/g0, d/g1,
d/g2 a short-lived reader on B opens f until the first ENOENT, stats its target once and exits; it counts only if the
mount B log shows `pin_put pid=<reader>` with no later `open_done` of that pid (an unconsumed pin). Then, with B idle
(no request on it): lease count (kind 15), A truncates g0, renames over g1, unlinks g2 (20 s alarm each, timed), the
count again, then every 2 s until the pins are released: the log time of every release minus the pin's own time.
Prints `LIVE-PIN {json}`. Env: K159_KEEP=1 keeps the work dir; TMPDIR on the test host."""
import calendar, json, os, re, subprocess, sys, tempfile, threading, time
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import unconsumed_pin as u  # noqa: E402
k = u.k
READER = r'''
import os, sys, errno
d, tgt = sys.argv[1], sys.argv[2]
while True:
    try:
        fd = os.open(d + '/f', os.O_RDONLY); os.read(fd, 8); os.close(fd)
    except OSError as e:
        if e.errno == errno.ENOENT:
            try: os.stat(d + '/' + tgt)
            except OSError: pass
            break
'''


def ts(line):
    d = datetime.strptime(line.split()[0], '%Y-%m-%dT%H:%M:%S.%fZ')  # the log is UTC
    return calendar.timegm(d.timetuple()) + d.microsecond / 1e6


def pins_of(log, pid):
    """(pin_put time, ino) of `pid` pins with no open_done of that pid after them."""
    out = []; lines = log.splitlines()
    for i, ln in enumerate(lines):
        m = re.search(r'K159P pin_put pid=%d ino=(\d+)' % pid, ln)
        if m and not any(('K159P open_done pid=%d ' % pid) in x for x in lines[i + 1:]):
            out.append((ts(ln), int(m.group(1))))
    return out


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k159lp-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    r = {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA'); b = k.Mount(c, 2, 'mntB')
        da, db = a.path / 'd', b.path / 'd'
        da.mkdir()
        for t in ('g0', 'g1', 'g2'):
            (da / t).write_bytes(b'g' * 4096)
        r['leases_before'] = u.total(u.leases(c))
        stop = threading.Event()

        def churn():
            i = 0
            while not stop.is_set():
                i += 1
                (da / 'tmp').write_bytes(b'%06d' % i * 600); os.rename(da / 'tmp', da / 'f')
                try: os.unlink(da / 'f')
                except OSError: pass
        th = threading.Thread(target=churn); th.start()
        pins = {}
        for tgt in ('g0', 'g1', 'g2'):
            for attempt in range(1, 400):
                pr = subprocess.Popen([sys.executable, '-c', READER, str(db), tgt]); pr.wait()
                time.sleep(0.2)
                got = pins_of(b.text(), pr.pid)
                if got:
                    pins[tgt] = dict(pid=pr.pid, t=got[-1][0], ino=got[-1][1], attempts=attempt); break
            else:
                r['no_pin_for'] = tgt; break
        stop.set(); th.join()
        r['pins'] = {t: dict(v, t=None) for t, v in pins.items()}
        if len(pins) == 3:
            r['leases_with_pins'] = u.total(u.leases(c))
            r['a_truncate_g0'] = u.timed(lambda: os.truncate(da / 'g0', 0))
            r['a_rename_over_g1'] = u.timed(lambda: ((da / 'tmp').write_bytes(b't' * 4096), os.rename(da / 'tmp', da / 'g1')))
            r['a_unlink_g2'] = u.timed(lambda: os.unlink(da / 'g2'))
            r['leases_after_a_ops'] = u.total(u.leases(c))
            t0 = time.time(); series = []; first = min(v['t'] for v in pins.values())
            while time.time() - t0 < 70:
                series.append((round(time.time() - first, 1), u.total(u.leases(c))))
                time.sleep(2)
            r['series_since_first_pin'] = series
            log = b.text()
            rel = [ts(x) for x in log.splitlines() if 'K159P release' in x]
            last = max(v['t'] for v in pins.values())
            after = [t for t in rel if t > last]
            r['release_seconds_after_last_pin'] = [round(t - last, 2) for t in after]
            r['release_seconds_after_first_pin'] = [round(t - first, 2) for t in after]
            r['leases_final'] = u.total(u.leases(c))
        if os.environ.get('K159_KEEP'):
            print('kept', work)
    finally:
        c.stop_all()
        print('LIVE-PIN ' + json.dumps(r), flush=True)
    if not os.environ.get('K159_KEEP'):
        ed = Path.home() / 'bin' / 'edelete'
        if ed.exists(): subprocess.run([str(ed), '--force', '--delete', str(work)])
        else: print('kept (no ~/bin/edelete)', work)
    return 0


if __name__ == '__main__':
    sys.exit(main())
