#!/usr/bin/env python3
"""K594 mounted cells on one mount host: three members on the card's address, a writer mount and a reader mount.

Usage: mounted_cell.py ADDRESS          (env: EFS_TRANSPORT=rdma|tcp, EFS_RDMA_DEV, EFS_STORE_ROOT,
                                          EFS_MOUNT_ROOT, TMPDIR under the store root)
Build first: make EFS_FAULTS=1 all tests/faults/efsd. Nothing is removed.

Cells: whole (write, fsync, read on the second mount), stopped (one member SIGSTOPped in mid-write), killed
(the writer SIGKILLed in mid-write; what the file holds is a prefix of what it wrote). The last line gives the
writer mount's transport line and the fault build's counts of fragment sends without and with a copy.
"""
import os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

MIB = 1 << 20


def block(tag, i):
    return k.payload('%s-%d' % (tag, i), MIB)


def writer(path, tag, blocks):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    for i in range(blocks):
        view = memoryview(block(tag, i))
        while view:
            view = view[os.write(fd, view):]
        print(i + 1, flush=True)
    os.fsync(fd)
    os.close(fd)
    print('done', flush=True)


def start_writer(path, tag, blocks, until):
    """The writer in its own process, returned once `until` MiB of its writes have returned."""
    p = subprocess.Popen([sys.executable, __file__, '--writer', str(path), tag, str(blocks)],
                         stdout=subprocess.PIPE, text=True, **k.NO_COPY)
    while True:
        line = p.stdout.readline()
        assert line, 'writer ended early, exit %s' % p.wait()
        if int(line) >= until:
            return p


def finish(p):
    rest = p.stdout.read().split()
    assert p.wait(timeout=600) == 0 and rest[-1:] == ['done'], 'writer exit %s' % p.returncode


def compare(path, tag, size):
    with open(path, 'rb') as f:
        for i in range((size + MIB - 1) // MIB):
            want = block(tag, i)[:size - i * MIB]
            got = f.read(len(want))
            assert got == want, '%s: MiB %d differs (%d bytes read, %d wanted)' % (path.name, i, len(got), len(want))
        assert not f.read(1), '%s: longer than %d' % (path.name, size)


def main():
    address = sys.argv[1]
    env = dict(os.environ)
    transport = env['EFS_TRANSPORT']
    work = Path(tempfile.mkdtemp(prefix='k594-%s-' % transport))
    c = k.Cluster(work, 'c', (1, 2, 3), env, hosts={i: address for i in (1, 2, 3)})
    failed = []
    stopped = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='4G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        m, rd = k.Mount(c, 1, 'mnt'), k.Mount(c, 1, 'rd')

        def cell(name, run):
            t = time.monotonic()
            try:
                note = run() or ''
                print('CELL %s %s PASS %.1fs %s' % (transport, name, time.monotonic() - t, note), flush=True)
            except Exception as e:  # each cell reports; the next still runs
                failed.append(name)
                print('CELL %s %s FAIL %.1fs %r' % (transport, name, time.monotonic() - t, e), flush=True)

        def whole():
            finish(start_writer(m.path / 'whole', 'whole', 64, 1))
            compare(rd.path / 'whole', 'whole', 64 * MIB)
            return '64 MiB'

        def stop_member():
            nonlocal stopped
            p = start_writer(m.path / 'stopped', 'stopped', 256, 32)
            stopped = c.procs[3]
            os.kill(stopped.pid, signal.SIGSTOP)
            assert p.poll() is None, 'the writer had ended before the member was stopped'
            finish(p)
            compare(rd.path / 'stopped', 'stopped', 256 * MIB)
            os.kill(stopped.pid, signal.SIGCONT)
            compare(rd.path / 'stopped', 'stopped', 256 * MIB)
            return '256 MiB, member 3 (pid %d) stopped after 32 MiB, read with it stopped and again after' % stopped.pid

        def kill_writer():
            p = start_writer(m.path / 'killed', 'killed', 512, 48)
            assert p.poll() is None, 'the writer had ended before the kill'
            p.kill()
            returned = max([48] + [int(x) for x in p.stdout.read().split() if x.isdigit()])
            p.wait()
            fd = os.open(m.path / 'killed', os.O_RDONLY)
            os.fsync(fd)
            os.close(fd)
            size = os.stat(rd.path / 'killed').st_size
            assert returned * MIB <= size < 512 * MIB, 'size %d, %d MiB of writes had returned' % (size, returned)
            compare(rd.path / 'killed', 'killed', size)
            finish(start_writer(m.path / 'killed', 'again', 32, 1))
            compare(rd.path / 'killed', 'again', 32 * MIB)
            return '%d bytes kept (%d MiB returned), prefix equal; rewritten and read back' % (size, returned)

        cell('whole', whole)
        cell('stopped', stop_member)
        if stopped:
            os.kill(stopped.pid, signal.SIGCONT)
        cell('killed', kill_writer)
        rd.close()
        m.close()
        text = m.logp.read_text(errors='replace')
        for line in sorted(set(re.findall(r'efs-fuse: (?:transport|fault: RDMA).*', text))):
            print('MOUNT %s %s' % (transport, line), flush=True)
    finally:
        if stopped:
            try:
                os.kill(stopped.pid, signal.SIGCONT)
            except ProcessLookupError:
                pass
        c.stop_all()
    print('RESULT %s %s (work %s)' % (transport, 'FAIL ' + ' '.join(failed) if failed else 'PASS', work), flush=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    if sys.argv[1] == '--writer':
        writer(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        main()
