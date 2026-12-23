#!/usr/bin/env python3
"""K396 flush room wait on a mount: 3 loopback members, one small-pool client. Linux, EFS_FAULTS=1 build.

  python3 flush_room_mounted.py --tree T --out DIR --work /data1/NN/RUN --mount /tmp/efs/mounts/RUN --port-base 19100

Phases, one cluster and one client:
  clean    16 writers (the K170 shapes), no fault: every call succeeds, every byte reads back after a remount.
  pulse    the same with EFS_FAULT_DRAIN_FILE held 2 s of every 5 s (flushes wait for room): the same checks.
  refused  one file written and fsync()ed while every member answers fragment PUTs BUSY
           (EFS_FAULT_PUT_BUSY_FILE) and the drain pulses go on: fsync() must end with an error, not run on.
  busy_fsync
           24 threads, each writing 4 MiB and calling fsync() in a loop on its own file, under the drain
           pulses of "pulse": flushes compete for drain buffers on a full pool. Every call succeeds.
  wait_refused
           the "busy_fsync" load, and after 6 s every member answers PUTs BUSY while the drain pulses go on:
           flushes that are waiting for room cannot upload. Every writer's call must end (no writer stuck);
           with the hook off again and after a remount, every byte a successful fsync() covered reads back.
  room_ok, room_refused
           fsync() of one file of under 64 chunks (no periodic publication holds its append lock) with the
           drain buffers held as it starts and released 5 s later: the flush itself waits for room. Uploads
           answer, then every upload is refused. Run before "refused", on a pool with nothing left over.
The tree holds .commit. Bound the whole run from outside: timeout -k 15 900.
"""
import argparse, errno, hashlib, importlib.util, json, os, shutil, sys, threading, time
from pathlib import Path

p = argparse.ArgumentParser()
for k in ('tree', 'out', 'work', 'mount'):
    p.add_argument('--' + k, required=True)
p.add_argument('--port-base', type=int, required=True)
a = p.parse_args()
tree, out = Path(a.tree).resolve(), Path(a.out)
sys.path.insert(0, str(tree / 'scripts/evidence/ior'))
import ior_scaling as H

spec = importlib.util.spec_from_file_location('k170', tree / 'scripts/evidence/k170/open_flush_mounted.py')
K = importlib.util.module_from_spec(spec)
sys.modules['k170'] = K
spec.loader.exec_module(K)
MIB = 1 << 20
out.mkdir(parents=True)
drain, busy = out / 'drain.marker', out / 'busy.marker'
cell = H.Cell(argparse.Namespace(
    tree=str(tree), work=a.work, mounts=1, port_base=a.port_base, quota='200G', rdma_dev=None, efsd_arg=None,
    start_deadline=60, set_env=[f'EFS_DCACHE_HARD_BYTES={128 * MIB}', f'EFS_DCACHE_DRAIN_BYTES={32 * MIB}',
                                'EFS_DCACHE_TRACE=1', f'EFS_FAULT_DRAIN_FILE={drain}',
                                f'EFS_FAULT_PUT_BUSY_FILE={busy}']), 3, out)
cell.mnts = [Path(a.mount) / 'mnt0']  # the host's mount_root, not under the store directory
Path(a.mount).mkdir(parents=True)
res = {'commit': (tree / '.commit').read_text().strip()}


def phase(name, pulse):
    d = cell.mnts[0] / name
    d.mkdir()
    logs = out / name
    logs.mkdir()
    w = K.run_writers(d, logs, 4, pulse=pulse, marker=drain)
    r = {'tally': K.tally(w), 'timed_out': w['timed_out'], 'wall_s': w['wall_s'], 'pulses': w['pulses']}
    hashes = lambda: {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(d.iterdir())}
    before = hashes()  # each writer has compared this client's bytes with what write() accepted
    if cell.unmount():
        raise RuntimeError('unmount before the read-back failed')
    cell.mount()
    after = hashes()  # a fresh client: only what the cluster holds
    r['files'], r['differ_after_remount'] = len(after), sorted(n for n in before if before[n] != after.get(n))
    return r


def refused():
    path, stop, r = cell.mnts[0] / 'refused.bin', threading.Event(), {}

    def pulses():
        while not stop.wait(3):
            drain.write_text('k396')
            stop.wait(2)
            drain.unlink()

    def call(name, fn):
        t = time.monotonic()
        try:
            fn()
            err = None
        except OSError as e:
            err = errno.errorcode.get(e.errno, str(e.errno))
        r[name] = {'errno': err, 's': round(time.monotonic() - t, 1)}

    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    busy.write_text('k396')
    th = threading.Thread(target=pulses, daemon=True)
    th.start()
    try:
        call('write', lambda: [os.pwrite(fd, b'r' * (MIB - 8192), 4096 + i * (MIB - 8192)) for i in range(96)])
        call('fsync', lambda: os.fsync(fd))
        call('close', lambda: os.close(fd))
    finally:
        stop.set()
        th.join(10)
        busy.unlink()
    return r


def busy_fsync():
    failed, done, stop = {}, [0], threading.Event()

    def writer(n):
        fd = os.open(cell.mnts[0] / f'fsync.{n}', os.O_WRONLY | os.O_CREAT, 0o644)
        try:
            for i in range(24):
                for j in range(4):  # unaligned: partial chunks need a drain buffer
                    os.pwrite(fd, b'f' * (MIB - 8192), 4096 + (i * 4 + j) * MIB)
                os.fsync(fd)
                done[0] += 1
            os.close(fd)
        except OSError as e:
            failed[n] = errno.errorcode.get(e.errno, str(e.errno))

    def pulses():
        kick = os.open(cell.mnts[0] / 'fsync.kick', os.O_WRONLY | os.O_CREAT, 0o644)
        kicks = []
        while not stop.wait(1):
            drain.write_text('k396')
            stop.wait(2)
            drain.unlink()
            kicks.append(threading.Thread(target=lambda: os.pwrite(kick, b'k' * 4096, 0), daemon=True))
            kicks[-1].start()
        for t in kicks:
            t.join(40)
        os.close(kick)  # an open file here would make the final stop refuse

    ts = [threading.Thread(target=writer, args=(n,), daemon=True) for n in range(24)]
    th = threading.Thread(target=pulses, daemon=True)
    for t in [th, *ts]:
        t.start()
    for t in ts:
        t.join(300)
    stop.set()
    th.join(60)
    return {'fsyncs': done[0], 'failed': failed, 'stuck': sum(t.is_alive() for t in ts)}


def wait_refused():
    failed, covered, stop = {}, {}, threading.Event()
    block = lambda n, i: bytes([(n * 97 + i) % 251 + 1]) * (MIB - 8192)

    def writer(n):
        fd = os.open(cell.mnts[0] / f'refuse.{n}', os.O_WRONLY | os.O_CREAT, 0o644)
        call, t = 'write', time.monotonic()
        try:
            for i in range(200):
                for j in range(4):
                    call, t = 'write', time.monotonic()
                    os.pwrite(fd, block(n, i * 4 + j), 4096 + (i * 4 + j) * MIB)
                call, t = 'fsync', time.monotonic()
                os.fsync(fd)
                covered[n] = i * 4 + 4
                if stop.is_set():
                    break
        except OSError as e:
            failed[n] = {'call': call, 'errno': errno.errorcode.get(e.errno, str(e.errno)),
                         's': round(time.monotonic() - t, 1)}
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    def pulses():
        kick = os.open(cell.mnts[0] / 'refuse.kick', os.O_WRONLY | os.O_CREAT, 0o644)
        kicks = []

        def one():
            try:
                os.pwrite(kick, b'k' * 4096, 0)
            except OSError:
                pass  # refused like any other write()
        while not stop.wait(1):
            drain.write_text('k396')
            stop.wait(2)
            drain.unlink()
            kicks.append(threading.Thread(target=one, daemon=True))
            kicks[-1].start()
        for t in kicks:
            t.join(90)
        try:
            os.close(kick)
        except OSError:
            pass

    ts = [threading.Thread(target=writer, args=(n,), daemon=True) for n in range(24)]
    th = threading.Thread(target=pulses, daemon=True)
    for t in [th, *ts]:
        t.start()
    time.sleep(6)
    busy.write_text('k396')
    refused_at = time.strftime('%H:%M:%S', time.gmtime())
    for t in ts:
        t.join(240)
    stuck = sum(t.is_alive() for t in ts)
    stop.set()
    th.join(100)
    busy.unlink()
    r = {'refused_from_utc': refused_at, 'stuck': stuck, 'failed_calls': len(failed),
         'errnos': sorted({f"{f['call']} {f['errno']}" for f in failed.values()}),
         'longest_failed_s': max((f['s'] for f in failed.values()), default=None),
         'covered_mib': sum(covered.values())}
    if stuck or cell.unmount():
        raise RuntimeError('wait_refused: stuck writers or unmount failed: ' + json.dumps(r))
    cell.mount()
    bad = []
    for n, blocks in covered.items():
        with open(cell.mnts[0] / f'refuse.{n}', 'rb') as f:
            for i in range(blocks):
                f.seek(4096 + i * MIB)
                if f.read(MIB - 8192) != block(n, i):
                    bad.append((n, i))
    r['covered_blocks_wrong'] = bad[:20]
    return r


def room(name, refuse):
    d, r = cell.mnts[0], {}
    fd = os.open(d / f'{name}.bin', os.O_RDWR | os.O_CREAT, 0o644)
    kick = os.open(d / f'{name}.kick', os.O_WRONLY | os.O_CREAT, 0o644)

    def fsync():
        t = time.monotonic()
        try:
            os.fsync(fd)
            r['errno'] = None
        except OSError as e:
            r['errno'] = errno.errorcode.get(e.errno, str(e.errno))
        r['s'] = round(time.monotonic() - t, 1)

    for i in range(6):  # unaligned, under 64 chunks: still dirty when fsync() starts
        os.pwrite(fd, b'm' * (MIB - 8192), 4096 + i * MIB)
    if refuse:
        busy.write_text('k396')
    drain.write_text('k396')
    th = threading.Thread(target=fsync, daemon=True)
    th.start()
    time.sleep(5)
    drain.unlink()
    try:
        os.pwrite(kick, b'k' * 4096, 0)  # the next allocation is what sees the release
    except OSError as e:
        r['kick'] = errno.errorcode.get(e.errno, str(e.errno))
    th.join(200)
    r['ran_on'] = th.is_alive()
    if refuse:
        busy.unlink()
    elif not r['ran_on']:
        r['intact'] = all(os.pread(fd, MIB - 8192, 4096 + i * MIB) == b'm' * (MIB - 8192) for i in range(6))
    for f in (fd, kick):
        try:
            os.close(f)
        except OSError:
            pass
    return r


try:
    cell.start()
    cell.mount()
    res['clean'] = phase('clean', None)
    res['pulse'] = phase('pulse', (2.0, 3.0))
    res['busy_fsync'] = busy_fsync()
    res['wait_refused'] = wait_refused()
    res['room_ok'] = room('room_ok', False)
    res['room_refused'] = room('room_refused', True)
    res['refused'] = refused()
except BaseException as e:
    res['error'] = f'{type(e).__name__}: {e}'
finally:
    for m in (drain, busy):
        if m.exists():
            m.unlink()
    res['members_alive_at_end'] = [q.poll() is None for q in cell.procs]
    # The stop's own words first: cell.unmount() keeps only its exit status.
    m, t = str(cell.mnts[0]), time.monotonic()
    try:
        r = H.sh(['scripts/client.sh', 'stop', m], cwd=tree, env=cell.env, timeout=700)
        res['stop'] = {'rc': r.returncode, 'at': time.strftime('%H:%M:%S'), 's': round(time.monotonic() - t, 1),
                       'out': (r.stdout + r.stderr)[-3000:]}
    except Exception as e:
        res['stop'] = {'error': str(e)}
    res['unmount_rc'] = cell.unmount()
    t = time.monotonic()
    while H.pids_with(m) and time.monotonic() - t < 300:
        time.sleep(1)
    res['client_after_unmount'] = {'still_running': H.pids_with(m), 'waited_s': round(time.monotonic() - t, 1)}
    res['efsd_rc'] = cell.stop()
    res['cleanup_errors'] = cell.cleanup_errors
    for lg in [*cell.work.glob('*.log'), *Path(a.mount).glob('*.log')]:  # client.sh logs beside the mount
        shutil.copy(lg, out / lg.name)
    (out / 'result.json').write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
