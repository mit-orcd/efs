#!/usr/bin/env python3
"""One member stopped or killed while it holds a fragment PUT the mount has posted (K594: over RDMA the source stays
referenced until the reply or the connection's end).

Fault build (`make tests/faults/efsd`), FUSE, 3 loopback members (2+1), mount on node 1, both metadata leaders on node 3.
Node 2 (leads nothing) holds the first fragment PUT in its handler (EFS_FAULT_HOLD_REQUEST_FILE); then SIGSTOP (kept
until write(), fsync() and close() return, at most 60 s, then SIGCONT) or SIGKILL. usage: held_put.py stop|kill
EFS_TRANSPORT=rdma needs EFS_RDMA_DEV and EFS_TEST_HOST. Prints one `HELD {json}` line and the mount's CQE error lines.
Exit 0 pass, 1 an error or wrong bytes, 2 the hold did not engage (the run says nothing)."""
import errno, json, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k106_inflight_live as inf  # noqa: E402

VICTIM, MAXWAIT = 2, 60
DATA = os.urandom(4 << 20)
CQE = r'.*(?:CQE error|completion is genuinely outstanding|segmentation fault|AddressSanitizer).*'


def call(out, name, fn):
    try:
        v = fn()
        out[name] = 'ok' if v is None else v
        return v
    except OSError as e:
        out[name] = errno.errorcode.get(e.errno, e.errno)


def put(path, out):
    fd = call(out, 'open', lambda: os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    if fd is None:
        return
    call(out, 'write', lambda: os.write(fd, DATA))
    call(out, 'fsync', lambda: os.fsync(fd))
    call(out, 'close', lambda: os.close(fd))


def fresh(c, name, rel, out):
    """The bytes as a mount that has cached nothing reads them; a failed unmount of that mount is recorded, not raised."""
    m = k.Mount(c, 1, name)
    try:
        got = (m.path / rel).read_bytes()
        v = 'equal' if got == DATA else f'DIFFERENT len={len(got)}'
    except OSError as e:
        v = errno.errorcode.get(e.errno, e.errno)
    t0 = time.monotonic()
    try:
        m.close()
    except AssertionError as e:
        out.setdefault('unmount_failed', []).append(f'{name} after {time.monotonic() - t0:.1f} s: {str(e)[:300]}')
    return v


def main(how):
    k.HOST = os.environ.get('EFS_TEST_HOST', k.HOST)
    if not k.fuse_ok():
        print('NOTRUN: no FUSE'); return 2
    work = Path(tempfile.mkdtemp(prefix=f'efs-held-{how}-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    types = {inf.msg_type(work, n): n for n in ('EFS_MSG_PUT_CHUNK', 'EFS_MSG_PUT_SEGMENT')}
    fifo, hold = work / 'release', work / 'hold'
    os.mkfifo(fifo)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    out = {'fault': how, 'transport': env['EFS_TRANSPORT']}
    rc = 2
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='4G', extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(hold)} if i == VICTIM else {})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        (m.path / 'warm').write_bytes(DATA)                 # conns up (over RDMA: upgraded) before the fault
        out['said'] = sorted(set(re.findall(r'efs-fuse: transport .*', m.text())))
        cqe0 = len(re.findall(CQE, m.text()))
        t = None
        # the client picks PUT_CHUNK or PUT_SEGMENT: hold each in turn until one is taken
        for n, (mtype, mname) in enumerate(types.items()):
            hold.write_text(f'{mtype} -1 0 {fifo}\n')
            res = {}
            t = threading.Thread(target=put, args=(m.path / f'f{n}', res), daemon=True)
            t.start()
            pat = f'EFS_FAULT_HOLD_REQUEST_FILE holds type={mtype}'
            end = time.monotonic() + 15
            while pat not in c.last_run(VICTIM) and t.is_alive() and time.monotonic() < end:
                time.sleep(0.005)
            if pat in c.last_run(VICTIM):
                break
            t.join(60); hold.unlink(missing_ok=True); t = None
        if t is None:
            out['engaged'] = False
            print('HELD ' + json.dumps(out), flush=True)
            return 2
        out['engaged'], out['held'], out['pending_at_fault'] = True, mname, t.is_alive()
        t0 = time.monotonic()
        if how == 'kill':
            c.expect_exit(VICTIM)
        c.procs[VICTIM].send_signal(signal.SIGSTOP if how == 'stop' else signal.SIGKILL)
        t.join(MAXWAIT)
        out['returned'], out['seconds'] = not t.is_alive(), round(time.monotonic() - t0, 2)
        rel = f'f{n}'
        out.update(res)
        if not t.is_alive():
            out['fresh_mount_during'] = fresh(c, 'rd1', rel, out)
        hold.unlink(missing_ok=True)
        if how == 'stop':
            c.procs[VICTIM].send_signal(signal.SIGCONT)
            fd = os.open(fifo, os.O_WRONLY)                 # the held PUT runs late
            os.close(fd)
            t.join(60)
            out.update(res)
            time.sleep(5)
        out['fresh_mount_after'] = fresh(c, 'rd2', rel, out)
        out['fuse_alive'] = m.p.poll() is None
        cqe1 = len(re.findall(CQE, m.text()))
        second = {}
        put(m.path / 'second', second)
        out['second_write'] = second
        out['second_fresh'] = fresh(c, 'rd3', 'second', out)
        time.sleep(5)
        out['cqe_lines'] = {'during_fault': cqe1 - cqe0, 'after_the_second_write': len(re.findall(CQE, m.text())) - cqe1}
        good = (out['returned'] and out.get('write') == len(DATA) and out.get('fsync') == 'ok' and out.get('close') == 'ok' and
                out['fresh_mount_after'] == 'equal' and out['fuse_alive'] and second.get('fsync') == 'ok' and
                out['second_fresh'] == 'equal' and out['cqe_lines']['after_the_second_write'] == 0 and not out.get('unmount_failed'))
        print('HELD ' + json.dumps(out), flush=True)
        for line in re.findall(CQE, m.text())[:8]:
            print('HELD mount: ' + line, flush=True)
        rc = 0 if good else 1
        m.close()
        for line in re.findall(r'fragment sends without copy=.*', m.text()):   # EFS_FAULTS=1 builds only
            print('HELD counter: ' + line, flush=True)
    except AssertionError as e:
        print('HELD SETUP: %s; %s' % (str(e)[:600], json.dumps(out)), flush=True)
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        try:
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
        c.stop_all()
        print('HELD logs ' + str(c.dir), flush=True)
    return rc


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
