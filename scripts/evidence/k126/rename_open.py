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
# reader modes run as parallel threads on mount B: K131_MODES=rdonly,wronly,trunc,creat (default rdonly)
MODES = os.environ.get('K131_MODES', 'rdonly').split(',')
# K131_READERS=n runs n threads per mode; K131_WRITE=1 writes one tag after each writable open (counts write errors)
READERS = int(os.environ.get('K131_READERS', '1'))
WRITE = os.environ.get('K131_WRITE') == '1'


def write_file(path, data):
    """path.write_bytes(data) with the failing call named: open(), write() or close() (K231 pinned which one got EIO)."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)
    except OSError as e:
        raise OSError(e.errno, 'open(%s): %s' % (path, e.strerror))
    try:
        if os.write(fd, data) != len(data):
            raise OSError(errno.EIO, 'short write(%s)' % path)
    except OSError as e:
        os.close(fd)
        raise OSError(e.errno, 'write(%s): %s' % (path, e.strerror))
    try:
        os.close(fd)
    except OSError as e:
        raise OSError(e.errno, 'close(%s): %s' % (path, e.strerror))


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
        (da / 'g').write_bytes(body(0))
        db = b.path / 'd'
        stop = threading.Event()
        first_enoent = []
        valid = {body(0)}
        lock = threading.Lock()
        flags = dict(rdonly=os.O_RDONLY, wronly=os.O_WRONLY, trunc=os.O_WRONLY | os.O_TRUNC,
                     creat=os.O_WRONLY | os.O_CREAT)
        BKT = (1, 5, 20, 50, 100, 250, 500, 1000)  # ms upper bounds; the last bucket is above
        def bucket(ms):
            return next((i for i, b in enumerate(BKT) if ms < b), len(BKT))
        cnts = {m: dict(open_hist=[0] * (len(BKT) + 1), wc_hist=[0] * (len(BKT) + 1), opens=0, enoent=0, other_open={}, read_errors={}, write_errors={}, bad_content=0) for m in MODES}

        def reader(mode):
            cnt = cnts[mode]
            while not stop.is_set():
                t_open = time.time()
                try:
                    fd = os.open(db / ('g' if mode == 'trunc' else 'f'), flags[mode], 0o644)
                except OSError as e:
                    with lock:
                        if e.errno != errno.ENOENT:
                            cnt.setdefault('other_open_utc', []).append(
                                [e.errno, time.strftime('%H:%M:%S', time.gmtime(t_open)) + '.%03d' % int((t_open % 1) * 1000),
                                 round((time.time() - t_open) * 1000, 1)])
                        if e.errno == errno.ENOENT:
                            cnt['enoent'] += 1
                            if len(first_enoent) < 3:
                                first_enoent.append(time.time())
                        else:
                            cnt['other_open'][e.errno] = cnt['other_open'].get(e.errno, 0) + 1
                    continue
                t_wc = time.time()
                with lock:
                    cnt['open_hist'][bucket((t_wc - t_open) * 1000)] += 1
                try:
                    data = os.read(fd, TAGLEN + 16) if mode == 'rdonly' else None
                    if WRITE and mode != 'rdonly':
                        try:
                            os.write(fd, b'w' * 16)
                        except OSError as e:
                            with lock:
                                cnt['write_errors'][e.errno] = cnt['write_errors'].get(e.errno, 0) + 1
                                cnt['write_call'] = cnt.get('write_call', 0) + 1
                    with lock:
                        cnt['opens'] += 1
                        if data is not None and data not in valid:
                            cnt['bad_content'] += 1
                except OSError as e:
                    with lock:
                        cnt['read_errors'][e.errno] = cnt['read_errors'].get(e.errno, 0) + 1
                finally:
                    try:  # buffered writes are flushed at close: count that error too
                        os.close(fd)
                    except OSError as e:
                        with lock:
                            cnt['write_errors'][e.errno] = cnt['write_errors'].get(e.errno, 0) + 1
                            cnt['close_call'] = cnt.get('close_call', 0) + 1
                    with lock:
                        cnt['wc_hist'][bucket((time.time() - t_wc) * 1000)] += 1
        # daemon: a rename() or write() that raises below must end the run, not leave the readers looping
        ths = [threading.Thread(target=reader, args=(m,), daemon=True) for m in MODES for _ in range(READERS)]
        for th in ths:
            th.start()
        t0 = time.monotonic()
        for i in range(1, ROUNDS + 1):
            tmp = da / 'tmp'
            with lock:
                valid.add(body(i))
            write_file(tmp, body(i))
            os.rename(tmp, f)
            if 'trunc' in MODES:  # g: only the O_TRUNC reader opens it
                write_file(tmp, body(i))
                os.rename(tmp, da / 'g')
        dt = time.monotonic() - t0
        time.sleep(0.5)
        stop.set()
        for th in ths:
            th.join()
        cnt = dict(opens=sum(m['opens'] for m in cnts.values()), enoent=sum(m['enoent'] for m in cnts.values()),
                   other_open={}, read_errors={}, write_errors={}, bad_content=sum(m['bad_content'] for m in cnts.values()))
        for m in cnts.values():
            for key in ('other_open', 'read_errors', 'write_errors'):
                for e, n in m[key].items():
                    cnt[key][e] = cnt[key].get(e, 0) + n
        r = dict(tree=Path(__file__).resolve().parents[3].name, same_mount=SAME, rounds=ROUNDS, seconds=round(dt, 1),
                 reads_ok=cnt['opens'], enoent=cnt['enoent'], other_open_errors=cnt['other_open'],
                 read_errors=cnt['read_errors'], write_errors=cnt['write_errors'], readers=READERS, modes=cnts, bad_content=cnt['bad_content'], first_enoent_utc=[time.strftime('%H:%M:%S', time.gmtime(x)) + '.%03d' % int((x % 1) * 1000) for x in first_enoent],
                 enoent_per_100_renames=round(100.0 * cnt['enoent'] / ROUNDS, 2))
        print('RENAME-OPEN ' + json.dumps(r), flush=True)
        if os.environ.get('K126_KEEP'):
            print('kept', work)
            return 0
    finally:
        if 'stop' in locals():
            stop.set()
        c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
    return 0


if __name__ == '__main__':
    sys.exit(main())
