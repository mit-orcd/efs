#!/usr/bin/env python3
"""K126 found beside (R1): does open() on a second mount ever return ENOENT while another mount renames over the name?

Three loopback daemons (tests/k33_daemons.py), leaders on node 3. Mount A runs 1,000 times: create `tmp` holding a tag,
rename(tmp, f). Mount B (or, with the argument `same`, a second thread on mount A) opens and reads `f` in a loop and counts
ENOENT on open, other open errors, read errors, and reads whose bytes are not one of the tags written so far (neither the
old nor the new file). POSIX: a rename over an existing name is atomic, so the count of ENOENT must be 0.
Run from the tree under test:  python3 scripts/evidence/k126/rename_open.py [same]   -> one `RENAME-OPEN {json}` line.
TMPDIR on the test host; never /data1, /data2."""
import errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

ROUNDS = int(os.environ.get('K126_ROUNDS', '1000'))
SAME = len(sys.argv) > 1 and sys.argv[1] == 'same'
TAGLEN = 4096


def body(i):
    return (b'%06d' % i) * (TAGLEN // 6)


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k126ro-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA')
        b = a if SAME else k.Mount(c, 2, 'mntB')
        da = a.path / 'd'
        da.mkdir()
        f = da / 'f'
        f.write_bytes(body(0))
        db = b.path / 'd'
        stop = threading.Event()
        cnt = dict(opens=0, enoent=0, other_open={}, read_errors={}, bad_content=0, short=0)
        first_enoent = []
        valid = {body(0)}
        lock = threading.Lock()

        def reader():
            while not stop.is_set():
                try:
                    fd = os.open(db / 'f', os.O_RDONLY)
                except OSError as e:
                    with lock:
                        if e.errno == errno.ENOENT:
                            cnt['enoent'] += 1
                            if len(first_enoent) < 3:
                                first_enoent.append(time.time())
                        else:
                            cnt['other_open'][e.errno] = cnt['other_open'].get(e.errno, 0) + 1
                    continue
                try:
                    data = os.read(fd, TAGLEN + 16)
                    with lock:
                        cnt['opens'] += 1
                        if data not in valid:
                            cnt['bad_content'] += 1
                except OSError as e:
                    with lock:
                        cnt['read_errors'][e.errno] = cnt['read_errors'].get(e.errno, 0) + 1
                finally:
                    os.close(fd)
        th = threading.Thread(target=reader)
        th.start()
        t0 = time.monotonic()
        for i in range(1, ROUNDS + 1):
            tmp = da / 'tmp'
            with lock:
                valid.add(body(i))
            tmp.write_bytes(body(i))
            os.rename(tmp, f)
        dt = time.monotonic() - t0
        time.sleep(0.5)
        stop.set()
        th.join()
        r = dict(tree=Path(__file__).resolve().parents[3].name, same_mount=SAME, rounds=ROUNDS, seconds=round(dt, 1),
                 reads_ok=cnt['opens'], enoent=cnt['enoent'], other_open_errors=cnt['other_open'],
                 read_errors=cnt['read_errors'], bad_content=cnt['bad_content'], first_enoent_utc=[time.strftime('%H:%M:%S', time.gmtime(x)) + '.%03d' % int((x % 1) * 1000) for x in first_enoent],
                 enoent_per_100_renames=round(100.0 * cnt['enoent'] / ROUNDS, 2))
        print('RENAME-OPEN ' + json.dumps(r), flush=True)
        if os.environ.get('K126_KEEP'):
            print('kept', work)
            return 0
    finally:
        c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
    return 0


if __name__ == '__main__':
    sys.exit(main())
