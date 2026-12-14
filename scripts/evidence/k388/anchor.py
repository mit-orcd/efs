#!/usr/bin/env python3
# K388 experiment cases (needs hold.py and, for the fix arm, proto.py with K388_TURN=DIR). Run from the tree root:
#   anchor.py held held-append appenders idle umount kill   (umount and kill last: each ends mount A)
import mmap, os, signal, subprocess, sys, tempfile, shutil, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount
k33_daemons.EFSD = k33_daemons.root / 'efsd'
MIB = 1 << 20
work = Path(tempfile.mkdtemp(prefix='k388a-')).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
if env.get('K388_TURN'):
    env['K388_TURN'] = str(work)
c, mounts = Cluster(work, 'k388a', [1, 2, 3], env), []
hold = str(work / 'hold')


def aligned(byte, n):
    m = mmap.mmap(-1, n)
    m[:] = byte * n
    return memoryview(m)


def size_of(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.fstat(fd).st_size
    finally:
        os.close(fd)


def start(fn):
    out = []

    def run():
        t = time.monotonic()
        try:
            out.append((fn(), time.monotonic() - t))
        except OSError as e:
            out.append((-e.errno, time.monotonic() - t))
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th, out


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        k33_daemons.place_leaders(c, to, groups=(g,))
    mounts = [Mount(c, 1, 'a-1', env=dict(env, K388_HOLD=hold, K388_HOLD_OFF=str(5 * MIB))),
              Mount(c, 2, 'a-2', env=env), Mount(c, 3, 'a-3', env=env)]
    A, B, C = mounts
    for n, case in enumerate(sys.argv[1:]):
        for s in ('.go', '.held'):
            Path(hold + s).unlink(missing_ok=True)
        name = f'f{n}'
        (A.path / name).write_bytes(b'')
        sh = None
        if case == 'umount':  # started before the file is open: on el9 the close at exec would wait for A's write()
            sh = subprocess.Popen(['sh'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        bfd = os.open(B.path / name, os.O_WRONLY | os.O_APPEND)
        if case in ('appenders', 'idle'):
            Path(hold + '.go').touch()  # nothing is held
        if case == 'appenders':  # both O_APPEND, 2 MiB records, at once
            fds = {b'a': os.open(A.path / name, os.O_WRONLY | os.O_APPEND), b'b': bfd}
            ths = [start(lambda fd=fd, m=m: sum(os.write(fd, aligned(m, 2 * MIB)) for _ in range(10))) for m, fd in fds.items()]
            for th, _ in ths:
                th.join(300)
            stuck = sum(th.is_alive() for th, _ in ths)
            for fd in fds.values():
                os.close(fd)
            data = (C.path / name).read_bytes()
            torn = sum(data[i:i + 2 * MIB].count(data[i]) != 2 * MIB for i in range(0, len(data), 2 * MIB))
            print(f'CASE {case}: writers stuck {stuck}; returned {[o for _, o in ths]}; size {len(data)} of {40 * MIB}; '
                  f'records torn {torn} of 20', flush=True)
            continue
        os.write(bfd, b'b' * (4 * MIB if case == 'held-append' else 4096))
        os.fsync(bfd)
        append = os.O_APPEND if case == 'held-append' else 0
        afd = os.open(A.path / name, os.O_WRONLY | append)
        os.fstat(afd)  # A's kernel size is current: an O_APPEND call starts at it
        if case == 'idle':  # K236's case: A's call ended, B appends at once
            os.pwrite(afd, aligned(b'a', 2 * MIB), 4 * MIB)
            t = time.monotonic()
            os.write(bfd, b'c' * 4096)
            took = time.monotonic() - t
            os.fsync(bfd)
            data = (C.path / name).read_bytes()
            print(f'CASE {case}: B write() {took * 1000:.1f} ms, at {data.find(b"c")}; A bytes wrong '
                  f'{2 * MIB - data[4 * MIB:6 * MIB].count(b"a")}', flush=True)
            os.close(afd)
        else:
            wa, a_out = start(lambda: os.write(afd, aligned(b'a', 2 * MIB)) if append else
                              os.pwrite(afd, aligned(b'a', 2 * MIB), 4 * MIB))
            t0 = time.monotonic()
            while not Path(hold + '.held').exists() and time.monotonic() - t0 < 30:
                time.sleep(0.01)
            assert Path(hold + '.held').exists(), 'the second request never came'
            if case == 'umount':  # unmount of A while its probe waits for the inode lock
                time.sleep(1)
                sh.stdin.write(f'fusermount3 -u {A.path} 2>/dev/null; echo $?; read go; fusermount3 -u {A.path}; echo $?\n')
                sh.stdin.flush()
                busy = sh.stdout.readline().strip()
                Path(hold + '.go').touch()  # the held request is released
                wa.join(60)
                os.close(afd)
                os.close(bfd)
                sh.stdin.write('go\n')
                sh.stdin.close()
                again = sh.stdout.read().strip()
                A.closing = True
                try:
                    A.p.wait(30)
                except Exception:
                    pass
                print(f'CASE {case}: fusermount3 -u rc {busy} while held, {again} after; A pwrite() {a_out}; daemon exit {A.p.poll()}; '
                      f'size seen by C {size_of(C.path / name)}', flush=True)
                continue
            if case == 'kill':  # A's daemon dies while its probe waits for the inode lock
                time.sleep(1)
                A.p.send_signal(signal.SIGKILL)
                wa.join(15)
                try:
                    A.p.wait(5)
                    state = 'exited'
                except Exception:
                    state = [ln for ln in open(f'/proc/{A.p.pid}/status') if ln.startswith('State')][0].strip()
                print(f'CASE {case}: daemon {state}; A pwrite() returned: {a_out}', flush=True)
                if state != 'exited':
                    dev = os.stat(C.path).st_dev
                    for d in Path('/sys/fs/fuse/connections').iterdir():
                        if int((d / 'waiting').read_text()) and int(d.name) != os.minor(dev):
                            (d / 'abort').write_text('1')
                            print(f'CASE {case}: aborted connection {d.name}', flush=True)
                    wa.join(15)
                    print(f'CASE {case}: after abort A pwrite() returned: {a_out}', flush=True)
                os.close(bfd)
                continue
            wb, b_out = start(lambda: os.write(bfd, b'c' * 4096))
            wb.join(5)
            waited = wb.is_alive()
            Path(hold + '.go').touch()
            wa.join(60)
            wb.join(60)
            os.fsync(bfd)
            os.close(afd)
            data = (C.path / name).read_bytes()
            print(f'CASE {case}: B still waiting after 5 s {waited}; A {a_out} B {b_out}; size {len(data)}; A bytes wrong '
                  f'{2 * MIB - data[4 * MIB:6 * MIB].count(b"a")}, B record at {data.find(b"c")} '
                  f'({data.count(b"c")} of 4096 bytes)', flush=True)
        os.close(bfd)
    for f in c.mount_logs:
        s = Path(f).read_text(errors='replace')
        print(Path(f).name, {k: s.count('K388 ' + k) for k in ('take', 'probe-fsync', 'probe-failed')},
              'longest wait_us', max([int(x.split('waited_us=')[1].split()[0]) for x in s.splitlines() if 'waited_us=' in x], default=0))
finally:
    Path(hold + '.go').touch()
    for m in mounts:
        m.closing = True
        try:
            m.close()
        except Exception as e:
            print('close', e)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
