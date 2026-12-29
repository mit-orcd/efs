#!/usr/bin/env python3
"""K589 mounted: a member stopped in order while it forwards a PUT ticket ADMIT must not fail the writer's fsync().

Three members. Member 3 leads both groups and a mount writes once, so it asks member 3. The program writes again and
leadership moves to member 1, which is armed to hold the next forwarded PUT_TICKET_ADMIT (EFS_FAULT_HOLD_REQUEST_FILE).
fsync() sends the ADMIT to member 3, which forwards it. Once member 1 holds it, member 1 is frozen (SIGSTOP) and member 3
gets SIGTERM, which cuts the forward (K268). Member 1 is continued and released once member 3 has exited.

With the argument `report`, the command held is the REPORT's publication (EFS_MD_CMD_REPORT_PUBLISH) instead. The mount
sends a REPORT to member 1 (the first member that holds both groups), so here member 1 leads the file's inode group and is
the one stopped, and member 3 leads the other group, where chunk 1's mapping lives (an odd lane), and is the one that
holds and is frozen. A build without the repair prints no cut line and fsync() gives EIO: the red.

PASS (exit 0): member 3 logged the cut and fsync() returned 0. RED (exit 1): fsync() failed. NOTRUN (exit 77): no
forward was cut. A build without the repair prints no cut line: its failure is the red.

Built tree (make all tests/faults/efsd), EFS_STORE_ROOT set to the run's directory on the data volume:
    python3 scripts/evidence/k589/stop_fsync_cell.py
"""
import errno, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

# Its own process: a driver holding descriptors on the mount stalls its own Popen (K395).
REPORT = sys.argv[1:] == ['report']
AT = 131072 if REPORT else 0   # chunk 1: an odd lane, so the other group than the inode's
HOLDER, LEAVER = (3, 1) if REPORT else (1, 3)

WRITER = r'''
import errno, os, sys, time
fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o644)
at = int(sys.argv[2])
os.pwrite(fd, b'a' * 4096, at); os.fsync(fd)
print('ready', flush=True)
sys.stdin.readline()
os.pwrite(fd, b'b' * 4096, at)   # fetches the chunk list while every member answers
print('written', flush=True)
sys.stdin.readline()
start = time.monotonic()
try:
    os.fsync(fd); got = '0'
except OSError as e:
    got = errno.errorcode[e.errno]
print('fsync %s after %d ms' % (got, (time.monotonic() - start) * 1000), flush=True)
try:
    ok = os.pread(fd, 4096, at) == b'b' * 4096
except OSError as e:
    ok = errno.errorcode[e.errno]
print('read back %s' % ok, flush=True)
'''


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k589-', dir=os.environ.get('TMPDIR')))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    if env['EFS_TRANSPORT'] == 'rdma':  # the members listen on the RDMA device's address
        k.HOST = env.get('EFS_TEST_HOST') or env.get('RDMA_IP') or k.HOST
    gate, fifo = work / 'gate', work / 'held'
    os.mkfifo(fifo)
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    frozen = writer = None
    try:
        for n in (1, 2, 3):
            # only the holder is armed: the mount's own ADMIT to member 3 has the same type and byte
            c.start(n, join=None if n == 1 else 1, extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(gate)} if n == HOLDER else None)
        c.wait_members([1, 2, 3], 3)
        k.place_leaders(c, 3)
        m = k.Mount(c, 2 if REPORT else 3, 'w', env=env)
        writer = subprocess.Popen([sys.executable, '-c', WRITER, str(m.path / 'f'), str(AT)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        assert writer.stdout.readline() == 'ready\n'
        writer.stdin.write('write\n')
        writer.stdin.flush()
        assert writer.stdout.readline() == 'written\n'
        if REPORT:
            home = 0 if os.stat(m.path / 'f').st_ino & 1 else 2   # odd inode: group 0
            k.place_leaders(c, 3, groups=(2 - home,))
            k.place_leaders(c, 1, groups=(home,))
            print(f'inode group {home} led by 1, group {2 - home} by 3', flush=True)
        else:
            k.place_leaders(c, 1)
        # EFS_MSG_RAFT_MKFS 95, body[1] = EFS_MD_CMD_PUT_TICKET_ADMIT 39 or EFS_MD_CMD_REPORT_PUBLISH 41
        gate.write_text(f'95 1 {41 if REPORT else 39} {fifo}\n')
        writer.stdin.write('go\n')
        writer.stdin.flush()
        c.wait_log(HOLDER, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=95')
        frozen = c.procs[HOLDER]
        frozen.send_signal(signal.SIGSTOP)
        leaving = c.procs.pop(LEAVER)
        print(f'SIGTERM pid={leaving.pid}', flush=True)
        leaving.send_signal(signal.SIGTERM)
        rc = leaving.wait(timeout=60)
        frozen.send_signal(signal.SIGCONT)
        continued = time.monotonic()
        os.close(os.open(fifo, os.O_WRONLY))   # the held copy runs late; a repeated ADMIT is harmless
        print(f'member {LEAVER} exited rc={rc}; member {HOLDER} continued', flush=True)
        said = writer.communicate(timeout=120)[0]
        print(said, end='')
        print(f'returned {int((time.monotonic() - continued) * 1000)} ms after member {HOLDER} continued')
        for x in m.logp.read_text(errors='replace').splitlines():
            if 'inode-rpc: slow-ok' in x or 'inode-rpc: retry' in x or 'lost exchange' in x:
                print('mount:', x[:200])
        cut = [x for x in c.last_run(LEAVER).splitlines() if 'forward-cut' in x and 'why=stop' in x]
        for x in cut:
            print(f'member {LEAVER}:', x[:200])
        for x in m.logp.read_text(errors='replace').splitlines():
            if re.search(r'put-ticket|reply-eio|I/O error|report-split.*rc=-|stage=', x):
                print('mount:', x[:200])
        m.close()
        if 'fsync 0 ' not in said or 'read back True' not in said:
            print('K589 cell RED: fsync() or read() failed')
            return 1
        if REPORT:
            if not cut:
                print('K589 report cell NOTRUN: no forward was cut')
                return 77
            print('K589 report cell PASS: the publication was held, member 1 stopped and fsync() returned 0')
            return 0
        if not cut:
            print('K589 cell NOTRUN: no forward was cut')
            return 77
        print('K589 cell PASS: the forward was cut and fsync() returned 0')
        return 0
    finally:
        if frozen and frozen.poll() is None:
            frozen.send_signal(signal.SIGCONT)
        if writer and writer.poll() is None:
            writer.kill()
        c.stop_all()
        print(f'logs: {work}')


if __name__ == '__main__':
    sys.exit(main())
