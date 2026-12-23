#!/usr/bin/env python3
"""K234 follow-up (tech lead): a second mount on the files of a killed mount. No tc rule, no root.

Mount A (node 1) writes N files. The first half is written, fsync()ed and closed (group F: published before the
end). The second half is written and left open, not fsync()ed (group U: unpublished). Then mount A ends:
  K2KM_MODE=kill   efs-fuse A is SIGKILLed (the defect cell)
  K2KM_MODE=clean  A's fds are closed and A is unmounted properly (the control: every file must answer at once)
Mount B (node 2) then opens and reads each file at once and again every K2KM_INTERVAL s, up to K2KM_DEADLINE s.

Per group, prints the answered count and the longest time until open() succeeded and until read() succeeded.
For group F the bytes read after the end must equal what A wrote after fsync() (the POSIX and Linux promise);
for group U only that the call answers is recorded (ok, or the errno it returned).

Usage: killed_mount.py [N]   (env: K2KM_MODE=kill|clean, K2KM_INTERVAL=10, K2KM_DEADLINE=900, K2KM_SIZE=4096,
K2KM_KEEP=0). Run on fcstor004, 005 or 006 (activity cluster) with checkout.sh; TMPDIR is the host's run tree.
"""
import os
import sys
import time
import shutil
import tempfile
import errno as errno_mod
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / 'tests'))  # k33_daemons: the cluster and mount fixtures
from k33_daemons import Cluster, Mount  # noqa: E402
import k33_daemons  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 100
MODE = os.environ.get('K2KM_MODE', 'kill')
INTERVAL = float(os.environ.get('K2KM_INTERVAL', '10'))
DEADLINE = float(os.environ.get('K2KM_DEADLINE', '900'))
SIZE = int(os.environ.get('K2KM_SIZE', '4096'))
assert MODE in ('kill', 'clean'), MODE


def errname(e):
    return errno_mod.errorcode.get(e, str(e))


def probe(path):
    """One open() + read() at once: returns (open_ok, read_ok, data_or_None, open_err, read_err, open_s, read_s)."""
    t0 = time.monotonic()
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError as e:
        return False, False, None, errname(e.errno), None, round(time.monotonic() - t0, 3), None
    t1 = time.monotonic()
    try:
        data = os.read(fd, SIZE + 1)
        return True, True, data, None, None, round(t1 - t0, 3), round(time.monotonic() - t1, 3)
    except OSError as e:
        return True, False, None, None, errname(e.errno), round(t1 - t0, 3), round(time.monotonic() - t1, 3)
    finally:
        os.close(fd)


def report(label, names, first_open, first_read, want_bytes, bad):
    if not names:
        return
    opened = [n for n in names if n in first_open]
    readok = [n for n in names if n in first_read]
    lo = max((first_open[n] for n in opened), default=None)
    lr = max((first_read[n] for n in readok), default=None)
    print(f'GROUP {label}: {len(names)} files; open() answered {len(opened)}; read() answered {len(readok)}; '
          f'longest until open() ok {lo} s, until read() ok {lr} s; '
          f'bytes differing from the fsynced write: {bad}', flush=True)


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k234km-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k234km', [1, 2, 3], env)
    keep = os.environ.get('K2KM_KEEP') == '1'
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota=os.environ.get('K234_QUOTA', '8G'))
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        a = Mount(c, 1, 'kma')
        want = (bytes(range(256)) * (SIZE // 256 + 1))[:SIZE]
        names = [f'f{n:03d}' for n in range(N)]
        fsynced, unpub = names[:N // 2], names[N // 2:]
        held = {}
        for n in fsynced:  # group F: written, fsync()ed, closed before the end
            fd = os.open(a.path / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            assert os.write(fd, want) == SIZE
            os.fsync(fd)
            os.close(fd)
        for n in unpub:  # group U: written, not fsync()ed, held open until the end
            held[n] = os.open(a.path / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            assert os.write(held[n], want) == SIZE
        t_end = time.monotonic()
        if MODE == 'kill':
            # The harness watchdog (k33_daemons _watch) skips a mount whose closing flag is set. A's death is the
            # defect under test, not a harness failure: without the flag the watchdog interrupts this process.
            a.closing = True
            a.p.kill()  # SIGKILL: the kernel drops A's fds; nothing of group U is flushed by A
            a.p.wait()
        else:
            for fd in held.values():
                os.close(fd)
            a.close()  # control: A's fds closed, then a proper unmount
        print(f'ENDED mount A ({MODE}) with {len(fsynced)} fsynced and {len(unpub)} unpublished files; '
              f'INTERVAL={INTERVAL} DEADLINE={DEADLINE}', flush=True)
        b = Mount(c, 2, 'kmb')
        # One thread per file: a blocked open() (the defect) must not stop the other files being probed or reported.
        import threading
        lock = threading.Lock()
        first_open, first_read, errs, first_len, first_ret = {}, {}, {n: [] for n in names}, {}, {}
        bad_bytes = set()

        def watch(n):
            while time.monotonic() - t_end < DEADLINE:
                rel = round(time.monotonic() - t_end, 1)
                oko, rdo, data, oe, re_, _, _ = probe(b.path / n)
                ret = round(time.monotonic() - t_end, 1)  # when the call returned (rel above is when it started)
                with lock:
                    if oko and n not in first_open:
                        first_open[n] = rel
                    if oe or re_:
                        errs[n].append((rel, oe or 'open ok', re_ or 'read ok'))
                    if rdo:
                        first_read[n] = rel
                        first_ret[n] = ret
                        first_len[n] = len(data)
                        if data != want:
                            bad_bytes.add(n)
                        return
                time.sleep(INTERVAL)

        threads = [threading.Thread(target=watch, args=(n,), daemon=True) for n in names]
        for t in threads:
            t.start()
        if MODE == 'kill' and os.environ.get('K2KM_FENCE', '1') == '1':
            def fence():  # the operator's fence (D92, P25) of A's session, 60 s after the kill
                time.sleep(max(0.0, t_end + 60 - time.monotonic()))
                uuid, _epoch = re.search(r'session uuid=([0-9a-f]{32}) epoch=(\d+)', a.text()).groups()
                rc, out = k33_daemons.mgmt(c.env, 'raft-session', c.ep(1), 'fence', uuid)
                print(f'FENCE at {round(time.monotonic() - t_end, 1)} s after the kill: efs-mgmt raft-session fence '
                      f'{uuid} rc={rc} {out.strip()[-160:]!r}', flush=True)
            threading.Thread(target=fence, daemon=True).start()
        while any(t.is_alive() for t in threads) and time.monotonic() - t_end < DEADLINE + 30:
            time.sleep(1)
        with lock:
            print(f'STATE at {round(time.monotonic() - t_end, 1)} s: read ok {len(first_read)}/{N}; '
                  f'open ok {len(first_open)}/{N}; blocked or pending {N - len(first_read)}', flush=True)
        report('fsynced before the end', fsynced, first_open, first_read, True, sum(1 for n in fsynced if n in bad_bytes))
        report('unpublished at the end', unpub, first_open, first_read, True, sum(1 for n in unpub if n in bad_bytes))
        lens = sorted({first_len[n] for n in unpub if n in first_len})
        print(f'RETURN: the read() that succeeded returned at {max(first_ret[n] for n in unpub if n in first_ret)} s '
              f'after the kill (last), started at {max(first_read[n] for n in unpub if n in first_read)} s (last start)', flush=True)
        print(f'UNPUBLISHED bytes read back: lengths {lens} (written {SIZE} each); first bytes of f{N - len(unpub):03d}: '
              f'{"(not read)" if unpub[0] not in first_len else "see bytes check"}', flush=True)
        for n in names:
            if n not in first_read:
                print(f'FILE {n} not read in {DEADLINE} s; errors {errs[n][-3:]}', flush=True)
        print(f'RESULT mode={MODE} read ok {len(first_read)}/{N} within {round(time.monotonic() - t_end, 1)} s', flush=True)
        sys.stdout.flush()
        os._exit(0)  # a blocked FUSE call must not hold the exit; the mounts are reported above
    finally:
        for m in list(c.mounts):
            try:
                m.close()
            except AssertionError as e:
                print(f'NOTE {e}', flush=True)
            if m.mounted():  # close() may leave a killed mount behind: unmount it here, by its own path
                subprocess.run(['fusermount3', '-u', str(m.path)], capture_output=True)
                print(f'NOTE {m.path}: unmounted by the driver, now {"MOUNTED" if m.mounted() else "gone"}', flush=True)
        c.stop_all()
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
