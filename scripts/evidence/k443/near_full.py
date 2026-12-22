#!/usr/bin/env python3
"""K443 near-full run: statvfs() f_bavail on a mount versus what fsync() can still store.

Three private members (2+1 quorum not needed: one seed and two joiners, TCP on the host's own address) keep their
stores on a small data volume (default /data2) that is filled with one ballast file until about 300 MiB remain above
the write guard's reserve (max(5 % of the file system, 1 GiB) + 256 MiB). One mount then writes 1 MiB at a time, each
followed by fsync(), until fsync() or write() fails. Before every write the script records statvfs() f_bavail times
f_frsize on the mount and the free bytes of the data volume.

Runs in a screen on the test host. Everything the run creates is removed at the end by exact path (ballast, stores,
mount point, logs stay under --out).

usage: near_full.py --efsd BIN --fuse BIN --host ADDR --run NAME --out DIR [--data /data2] [--ports 18431,18432,18433]
                    [--member-quota 512M] [--keep]
"""
import argparse, errno, json, os, shutil, subprocess, sys, time
from pathlib import Path

MiB = 1 << 20
GiB = 1 << 30


def free_bytes(path):
    s = os.statvfs(path)
    return s.f_bavail * s.f_frsize, s.f_blocks * s.f_frsize


def reserve_for(total):
    return max(total // 20, GiB) + 256 * MiB


def wait_for(pred, timeout, what):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if pred():
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise SystemExit(f'timed out waiting for {what}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--efsd', required=True)
    ap.add_argument('--fuse', required=True)
    ap.add_argument('--host', required=True, help='the host address the members listen on (tracker tcp_addr)')
    ap.add_argument('--run', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--data', default='/data2')
    ap.add_argument('--mounts', default='/data1/efs/mounts')
    ap.add_argument('--ports', default='18431,18432,18433')
    ap.add_argument('--member-quota', default='512M')
    ap.add_argument('--keep', action='store_true', help='leave ballast, stores and mount for inspection')
    a = ap.parse_args()

    ports = [int(p) for p in a.ports.split(',')]
    assert len(ports) == 3 and all(not (17000 <= p <= 17999) and p not in (27432, 27433) for p in ports)
    data_root = Path(a.data) / 'efs' / 'k443' / a.run
    stores = [data_root / f'm{i}' for i in (1, 2, 3)]
    mnt = Path(a.mounts) / a.run / 'mnt'
    out = Path(a.out) / a.run
    out.mkdir(parents=True, exist_ok=True)
    ballast = data_root / 'ballast.bin'
    assert os.path.ismount(a.data), f'{a.data} is not a mount point'

    for s in stores:
        s.mkdir(parents=True, exist_ok=True)
    mnt.mkdir(parents=True, exist_ok=True)
    eps = [f'{a.host}:{p}' for p in ports]
    members, logs = [], []
    common = ['--quota', a.member_quota, '--writers', '2', '--discovery-port', '0']
    for i, (ep, st) in enumerate(zip(eps, stores)):
        log = open(out / f'm{i + 1}.log', 'w')
        logs.append(log)
        argv = [a.efsd, ep, str(st), *common] if i == 0 else [a.efsd, '--join', eps[0], '--listen', ep, str(st), *common]
        members.append(subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT))
    # Mount only after the three members have formed one voter set (the client discovers the cluster once).
    mgmt = str(Path(a.efsd).with_name('efs-mgmt'))
    def formed():
        for ep, log in zip(eps, logs):
            if subprocess.run([mgmt, 'raft-status', ep], capture_output=True, text=True).returncode:
                return False
        rc = subprocess.run([mgmt, 'raft-status', eps[0]], capture_output=True, text=True).stdout
        return 'voters=0x7' in rc
    wait_for(formed, 120, 'the three members to form a voter set')
    mlog = open(out / 'mount.log', 'w')
    # The harness's default transport (EFS_TRANSPORT unset means tcp); the client's own default would pick RDMA.
    env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT', 'tcp'))
    fuse = subprocess.Popen([a.fuse, eps[0], str(mnt), '-f', '-ofsname=none,subtype=efs-fuse'],
                            stdout=mlog, stderr=subprocess.STDOUT, env=env)
    try:
        wait_for(lambda: os.path.ismount(mnt), 90, 'the mount')

        # Fill the data volume: ballast until about 300 MiB remain above the reserve.
        free, total = free_bytes(a.data)
        target = reserve_for(total) + 300 * MiB
        n = max(0, free - target)
        fd = os.open(ballast, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        os.posix_fallocate(fd, 0, n)
        os.close(fd)
        setup = {'data_total': total, 'reserve': reserve_for(total), 'free_before_ballast': free,
                 'ballast': n, 'free_after_ballast': free_bytes(a.data)[0], 'host': a.host, 'ports': ports}
        (out / 'setup.json').write_text(json.dumps(setup, indent=1))

        # The write loop: 1 MiB, fsync(), until a call fails.
        buf = b'\0' * MiB
        fdw = os.open(mnt / 'k443.dat', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        rows, accepted, end = [], 0, None
        for step in range(2000):
            bav, _ = free_bytes(str(mnt))
            dfree, _ = free_bytes(a.data)
            row = {'step': step, 'f_bavail_mount': bav, 'data_free': dfree, 'accepted': accepted}
            try:
                os.write(fdw, buf)
            except OSError as e:
                row.update(call='write', errno=errno.errorcode.get(e.errno, str(e.errno)))
                rows.append(row)
                end = 'write'
                break
            try:
                os.fsync(fdw)
            except OSError as e:
                row.update(call='fsync', errno=errno.errorcode.get(e.errno, str(e.errno)))
                rows.append(row)
                accepted += MiB
                end = 'fsync'
                break
            row.update(call='ok')
            rows.append(row)
            accepted += MiB
        try:
            os.close(fdw)
            close_err = None
        except OSError as e:
            close_err = errno.errorcode.get(e.errno, str(e.errno))
        final = {'end': end, 'accepted_bytes': accepted, 'close_errno': close_err,
                 'f_bavail_mount_at_end': free_bytes(str(mnt))[0], 'data_free_at_end': free_bytes(a.data)[0]}
        (out / 'rows.json').write_text(json.dumps(rows, indent=0))
        (out / 'result.json').write_text(json.dumps(final, indent=1))
        print(json.dumps(final))
    finally:
        if not a.keep:
            (mnt / 'k443.dat').unlink(missing_ok=True)
            subprocess.run(['umount', str(mnt)], stderr=subprocess.DEVNULL)
            try:
                fuse.wait(timeout=30)
            except subprocess.TimeoutExpired:
                fuse.kill()
            for m in members:
                m.terminate()
            for m in members:
                try:
                    m.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    m.kill()
            for f in logs:
                f.close()
            mlog.close()
            ballast.unlink(missing_ok=True)
            for s in stores:
                shutil.rmtree(s, ignore_errors=True)
            shutil.rmtree(data_root, ignore_errors=True)
            shutil.rmtree(mnt.parent, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
