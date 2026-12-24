#!/usr/bin/env python3
"""K31 gated RDMA mount cell: stat(), mkdir() and a 1 MiB write() with exact read-back.

Mount mode: the cell does not mount. The caller mounts each path with
scripts/client.sh WITHOUT -f, so efs-fuse daemonizes and forks (the K31 defect
path: the mount command returns while the forked daemon keeps serving). Running
the cell against a -f (foreground) mount does not exercise that path. Every step
is a plain syscall on the mount; a failure reports the step, errno and the byte
count.

By-hand run (generic; <dev> is the RDMA device, <member-a>/<member-b> the
member addresses, <mnt-a>/<mnt-b> two mount paths):
  EFS_TRANSPORT=rdma EFS_RDMA_DEV=<dev> scripts/client.sh <member-a>:<port> <mnt-a>
  EFS_TRANSPORT=rdma EFS_RDMA_DEV=<dev> scripts/client.sh <member-b>:<port> <mnt-b>
  python3 tests/k31_rdma_mount_cell.py <mnt-a> <mnt-b> --run-tag TAG
  Stop each mount with: efs-fuse --stop <mnt>, then fusermount3 -u <mnt>.

Usage: k31_rdma_mount_cell.py MOUNT [MOUNT2] [--run-tag TAG]
  MOUNT2, if given, reads the payload back through a second mount.
The qualification suite supplies --rdma-dev to require active hardware and
two live, daemonized mounts configured for strict RDMA. Hardware port
counters must account for at least the payload size during the write/fsync
and the read through the peer mount. Exit 77 is NOTRUN.

--one-host says the members run on the mounts' host. The HCA then counts
their traffic in port_rcv_data only (port_xmit_data does not move), so the
port_xmit_data check is NOTRUN and a further 16 MiB transfer is measured
instead: port_rcv_data must grow by 16 MiB or more over the write with fsync
on MOUNT and again over the read on MOUNT2. The counter is port-wide (idle
traffic reached 1 MB in 0.25 s between transfers; other RDMA users add), so before each
window it is sampled for 0.25 s with no test traffic (scaled up if the
transfer took longer): more than a tenth of 16 MiB and the verdict is NOTRUN.
Valid only on a host held alone. The 1 MiB write and read print their
port_rcv_data figures without a limit.
"""
import argparse
import hashlib
import json
import os
import stat
import sys
import time
from pathlib import Path

SIZE = 1024 * 1024  # one 1 MiB write(), as in the K31 invariant
ONE_HOST_SIZE = 16 * SIZE  # large against what a TCP mount and idle members put on the port
IDLE_SECONDS = 0.25  # the 16 MiB write takes 0.04 to 0.11 s


def result(verdict, **kw):
    kw['verdict'] = verdict
    print(json.dumps(kw, sort_keys=True))
    sys.exit({'PASS': 0, 'FAIL': 1, 'NOTRUN': 77}[verdict])


def fail(step, exc, **kw):
    result('FAIL', step=step, errno=getattr(exc, 'errno', None),
           error=str(exc) if exc is not None else None, **kw)


def read_all(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
        return b''.join(chunks)
    finally:
        os.close(fd)


def rdma_ports(device):
    hca = Path('/sys/class/infiniband') / device
    ports = sorted(state.parent for state in hca.glob('ports/*/state')
                   if state.read_text().startswith('4: ACTIVE'))
    if not (hca / 'device').exists() or not ports:
        result('NOTRUN', reason=f'no active hardware RDMA device {device}')
    try:
        port_data_bytes(ports, 'port_xmit_data')
        port_data_bytes(ports, 'port_rcv_data')
    except (OSError, ValueError) as exc:
        result('NOTRUN', reason=f'hardware RDMA data counters unavailable on {device}: {exc}')
    return ports


def port_data_bytes(ports, counter):
    # Linux InfiniBand port data counters count 32-bit words.
    return {port.name: 4 * int((port / 'counters' / counter).read_text()) for port in ports}


def measure_port_data(ports, counter, previous=None):
    try:
        current = port_data_bytes(ports, counter)
    except (OSError, ValueError) as exc:
        fail('sample hardware RDMA data counter', exc, counter=counter)
    if previous is None:
        return current
    deltas = {port: current[port] - previous[port] for port in current}
    if any(delta < 0 for delta in deltas.values()) or max(deltas.values()) < SIZE:
        fail('verify hardware RDMA data counter delta', None, counter=counter,
             before_bytes=previous, after_bytes=current, delta_bytes=deltas,
             expected_min_bytes_on_one_port=SIZE)
    return deltas


def judge(moved, idle):
    """One window of the one-host form: port_rcv_data bytes over the transfer and over an idle time before it."""
    if moved < ONE_HOST_SIZE:
        return 'FAIL'  # other traffic only adds, so this is short whatever the port was doing
    return 'NOTRUN' if 10 * idle > ONE_HOST_SIZE else 'PASS'


def one_host_transfer(ports, mnt, peer, name):
    """16 MiB written and fsynced on mnt, read and compared on peer; port_rcv_data proves each."""
    data = os.urandom(ONE_HOST_SIZE)
    path = os.path.join(mnt, name, 'counter.bin')

    def write():
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)

    def read():
        got = read_all(os.path.join(peer, name, 'counter.bin'))
        if got != data:
            fail('counter read-back', None, bytes_read=len(got), bytes_wanted=ONE_HOST_SIZE)

    seen = {}
    for step, transfer in (('write', write), ('read', read)):
        rest = measure_port_data(ports, 'port_rcv_data')
        time.sleep(IDLE_SECONDS)  # the idle sample, not a wait for anything
        before = measure_port_data(ports, 'port_rcv_data')
        start = time.monotonic()
        try:
            transfer()
        except OSError as exc:
            fail('counter %s' % step, exc, path=path)
        seconds = time.monotonic() - start
        after = measure_port_data(ports, 'port_rcv_data')
        moved, idle = max((after[p] - before[p], before[p] - rest[p]) for p in after)
        idle = int(idle * max(1, seconds / IDLE_SECONDS))
        seen[step] = dict(bytes=moved, idle_bytes=idle, seconds=round(seconds, 3))
    verdicts = [judge(v['bytes'], v['idle_bytes']) for v in seen.values()]
    for verdict, reason in (('FAIL', 'port_rcv_data grew by less than the bytes transferred'),
                            ('NOTRUN', 'idle port_rcv_data is more than a tenth of 16 MiB: '
                                       'somebody else is on the port')):
        if verdict in verdicts:
            result(verdict, step='one-host RDMA counter', reason=reason, floor_bytes=ONE_HOST_SIZE,
                   port_rcv_data=seen)
    return seen


def rdma_mounts(device, paths):
    # Use the same mount table and process identity helpers as client.sh.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    from client_processes import canonical, mounts, owned_processes, stat_fields

    proc = Path('/proc')
    paths = [canonical(path) for path in paths]
    mounted = {row[0] for row in mounts(proc)}
    if not set(paths) <= mounted:
        fail('verify efs-fuse mounts', None, missing=sorted(set(paths) - mounted))
    found = {path: [] for path in paths}
    for pid in owned_processes(proc, os.getuid()):
        directory = proc / str(pid)
        try:
            if (directory / 'comm').read_text().strip() != 'efs-fuse':
                continue
            argv = (directory / 'cmdline').read_bytes().split(b'\0')
            matched = set(paths).intersection(map(os.fsdecode, argv[1:]))
            if not matched or b'-f' in argv or b'--foreground' in argv:
                continue
            if stat_fields(proc, pid)[3] != str(pid):  # setsid() in the forked child
                continue
            env = (directory / 'environ').read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        if b'EFS_TRANSPORT=rdma' in env and b'EFS_RDMA_DEV=' + os.fsencode(device) in env:
            for path in matched:
                found[path].append(int(pid))
    if any(len(pids) != 1 for pids in found.values()):
        fail('verify forked strict-RDMA clients', None, device=device, clients=found)
    return {path: pids[0] for path, pids in found.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mount')
    parser.add_argument('peer_mount', nargs='?')
    parser.add_argument('--run-tag', default='k31')
    parser.add_argument('--rdma-dev')
    parser.add_argument('--one-host', action='store_true')
    args = parser.parse_args()
    mnt, mnt2 = args.mount, args.peer_mount
    clients = {}
    ports = []
    if args.rdma_dev:
        if '/' in args.rdma_dev or args.rdma_dev in ('.', '..'):
            parser.error('--rdma-dev must be an HCA name')
        if not mnt2 or os.path.realpath(mnt) == os.path.realpath(mnt2):
            parser.error('--rdma-dev needs two distinct mounts')
        ports = rdma_ports(args.rdma_dev)
        clients = rdma_mounts(args.rdma_dev, (mnt, mnt2))
    name = '%s-%d' % (args.run_tag, os.getpid())

    try:
        st = os.stat(mnt)
    except OSError as e:
        fail('stat(mount)', e, path=mnt)
    if not stat.S_ISDIR(st.st_mode):
        fail('stat(mount)', None, path=mnt, mode=oct(st.st_mode))

    d = os.path.join(mnt, name)
    try:
        os.mkdir(d, 0o755)
    except OSError as e:
        fail('mkdir', e, path=d)
    try:
        dst = os.stat(d)
    except OSError as e:
        fail('stat(mkdir result)', e, path=d)
    if not stat.S_ISDIR(dst.st_mode):
        fail('stat(mkdir result)', None, path=d, mode=oct(dst.st_mode))

    # 1 MiB of deterministic bytes, distinct per run
    seed = hashlib.sha256(name.encode()).digest()
    data = (seed * (SIZE // len(seed) + 1))[:SIZE]
    path = os.path.join(d, 'payload.bin')
    far = [] if args.one_host else ports  # the 1 MiB counter checks need the members elsewhere
    tx_before = measure_port_data(far, 'port_xmit_data') if far else {}
    one_mib = {}  # --one-host: the 1 MiB figures, no limit
    if ports and args.one_host:
        one_mib['write'] = measure_port_data(ports, 'port_rcv_data')
    try:
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
    except OSError as e:
        fail('open(O_CREAT)', e, path=path)
    written = 0
    try:
        view = memoryview(data)
        while written < SIZE:
            n = os.write(fd, view[written:])
            if n <= 0:
                fail('write', None, path=path, bytes_written=written)
            written += n
        os.fsync(fd)
    except OSError as e:
        fail('write/fsync', e, path=path, bytes_written=written, bytes_wanted=SIZE)
    finally:
        os.close(fd)

    tx_delta = measure_port_data(far, 'port_xmit_data', tx_before) if far else {}
    if one_mib:
        now = measure_port_data(ports, 'port_rcv_data')
        one_mib['write'] = {p: now[p] - v for p, v in one_mib['write'].items()}
    digest = hashlib.sha256(data).hexdigest()
    readers = [('mount1', mnt)] + ([('mount2', mnt2)] if mnt2 else [])
    seen = {}
    rx_delta = {}
    for label, root in readers:
        if ports and label == 'mount2':
            rx_before = measure_port_data(ports, 'port_rcv_data')
        p = os.path.join(root, name, 'payload.bin')
        try:
            got = read_all(p)
        except OSError as e:
            fail('read-back(%s)' % label, e, path=p)
        if len(got) != SIZE:
            fail('read-back(%s)' % label, None, path=p, bytes_read=len(got), bytes_wanted=SIZE)
        if got != data:
            first = next(i for i in range(SIZE) if got[i] != data[i])
            fail('read-back(%s)' % label, None, path=p, first_diff_offset=first, bytes_read=len(got))
        if far and label == 'mount2':
            rx_delta = measure_port_data(ports, 'port_rcv_data', rx_before)
        elif one_mib and label == 'mount2':
            now = measure_port_data(ports, 'port_rcv_data')
            one_mib['read'] = {p: now[p] - v for p, v in rx_before.items()}
        seen[label] = hashlib.sha256(got).hexdigest()

    proof = {}
    if args.one_host and ports:
        proof = dict(one_mib_port_rcv_data=one_mib, port_rcv_data=one_host_transfer(ports, mnt, mnt2, name),
                     port_xmit_data='NOTRUN: members on the mounts\' host, the port does not count it')
    if args.rdma_dev:
        if rdma_mounts(args.rdma_dev, (mnt, mnt2)) != clients:
            fail('verify original RDMA clients still serving', None, clients=clients)
        proof.update(rdma_dev=args.rdma_dev, daemon_pids=clients)
        if not args.one_host:
            proof.update(rdma_write_xmit_delta_bytes=tx_delta, rdma_peer_read_rcv_delta_bytes=rx_delta)
    result('PASS', dir=d, bytes=SIZE, sha256=digest, readback=seen, **proof)


if __name__ == '__main__':
    main()
