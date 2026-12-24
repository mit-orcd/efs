#!/usr/bin/env python3
"""K531 with the client's own ticket log: one mount, a writer rewriting 1 MiB from an unaligned buffer beside a reader.

usage: k531_dbg.py EFS_FUSE SEED OUT [ROUNDS]   (run on the client host; EFS_TRANSPORT and EFS_RDMA_DEV set)
Each round: a new mount with EFS_PUT_TICKET_DBG=1 and a new file, 90 s of rewriting and reading, then fsync(), close(),
unmount. A round is stuck when an admission was refused (rc=-13). Stops after the first stuck round."""
import json, os, subprocess, sys, threading, time
from pathlib import Path

exe, seed, out, rounds = sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 10
SIZE, SECONDS = 1 << 20, 90
out.mkdir(parents=True, exist_ok=True)
for r in range(1, rounds + 1):
    d, logp = Path('/tmp/efs/mounts') / out.name / f'r{r}', out / f'r{r}-client.log'
    d.mkdir(parents=True, exist_ok=True)
    with open(logp, 'ab') as log:
        p = subprocess.Popen([exe, seed, str(d), '-f'], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             env=dict(os.environ, EFS_PUT_TICKET_DBG='1'))
    end = time.monotonic() + 30
    while not os.path.ismount(d):
        assert p.poll() is None and time.monotonic() < end, f'mount did not come up, see {logp}'
        time.sleep(0.1)
    res = dict(round=r, writes=0, reads=0, read_errnos=[], write_errnos=[], end={})
    fd = os.open(d / f'r{r}', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    os.pwrite(fd, b'0' * SIZE, 0)
    os.fsync(fd)
    res['ino'] = os.fstat(fd).st_ino
    stop = threading.Event()

    def storm():
        while not stop.is_set():
            res['writes'] += 1
            try:
                os.pwrite(fd, (b'%08d' % (res['writes'] % 10 ** 8)) * (SIZE // 8), 0)
            except OSError as e:
                res['write_errnos'].append(e.errno)
                time.sleep(0.01)

    def reader():
        fr = os.open(d / f'r{r}', os.O_RDONLY)
        while not stop.is_set():
            try:
                os.pread(fr, SIZE, 0)
                res['reads'] += 1
            except OSError as e:
                res['read_errnos'].append([round(time.time(), 1), e.errno])
        os.close(fr)

    threads = [threading.Thread(target=f) for f in (storm, reader)]
    for t in threads:
        t.start()
    time.sleep(SECONDS)
    stop.set()
    for t in threads:
        t.join()
    for name, call in (('fsync', os.fsync), ('close', os.close)):
        t0 = time.monotonic()
        try:
            call(fd)
            res['end'][name] = ['ok', round(time.monotonic() - t0, 1)]
        except OSError as e:
            res['end'][name] = [e.errno, round(time.monotonic() - t0, 1)]
    subprocess.run(['fusermount3', '-u', str(d)], timeout=900)
    res['client_rc'] = p.wait(900)
    text = logp.read_bytes()
    res['refused'] = sum(b'put-ticket admit ino=' in l and b'rc=-13' in l for l in text.splitlines())
    res['data_loss'] = b'UNMOUNT DATA LOSS' in text
    res['read_eio'], res['read_errnos'] = len(res['read_errnos']), res['read_errnos'][:3]
    res['write_errnos'] = res['write_errnos'][:3]
    print('ROUND ' + json.dumps(res), flush=True)
    if res['refused']:
        break
