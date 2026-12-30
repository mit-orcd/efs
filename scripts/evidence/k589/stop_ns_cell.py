#!/usr/bin/env python3
"""K589 mounted: mkdir() or rename() across the two metadata groups, the handler stopped while its RESOLVE is out.

Argument `mkdir` or `rename`. Three members; member 1 leads group 0 (the root's) and member 3 leads group 2. A directory
whose inode is in group 2 is chosen (mkdir: its name is made again; rename: a file of the root, inode also in group 2, is
moved into it). Members 1 and 3 are armed to hold a forwarded RESOLVE (command 7: one participant in that group). The one
that holds it is frozen and the other, which runs the call (member 1 for mkdir, member 3 for this rename), gets SIGTERM.
The holder is continued and the held copy released once that one has exited.

PASS (exit 0): the call returned 0 and the change is there once. RED (exit 1): the call failed although the change is
there. NOTRUN (exit 77): no RESOLVE was held, or the change is not there.

With a second argument `dead` the holder is not continued before the call returns, so two of three members are gone and no
member can answer. PASS: EIO (the stop cut the request, so the outcome is unknown), mkdir within 45 s, rename within 20 s.
`dead` then restarts the member and prints what both mounts see and what the same call answers again. With `paused` all
three members are stopped before the call and nothing is cut. PASS: EIO, mkdir after 30 to 45 s, rename after 60 to 75 s.

Built tree (make all tests/faults/efsd), EFS_STORE_ROOT set to the run's directory on the data volume:
    python3 scripts/evidence/k589/stop_ns_cell.py mkdir
"""
import os, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

OP = sys.argv[1]
DEAD = sys.argv[2:] == ['dead']   # no member can answer: the holder stays frozen until the call ends
PAUSED = sys.argv[2:] == ['paused']
LIMITS_MS = {('mkdir', True): (29000, 45000), ('rename', True): (59000, 75000), ('mkdir', False): (0, 45000),
             ('rename', False): (0, 20000)}[(sys.argv[1], sys.argv[2:] == ['paused'])]
assert OP in ('mkdir', 'rename'), OP

# Its own process: the driver must stay free to stop the member.
CALL = r'''
import errno, os, sys, time
start = time.monotonic()
try:
    os.mkdir(sys.argv[2]) if sys.argv[1] == 'mkdir' else os.rename(sys.argv[2], sys.argv[3]); got = '0'
except OSError as e:
    got = errno.errorcode[e.errno]
print('%s %s after %d ms' % (sys.argv[1], got, (time.monotonic() - start) * 1000), flush=True)
'''


def unanswered(said):
    ok = f'{OP} EIO ' in said and LIMITS_MS[0] <= int(said.split()[-2]) <= LIMITS_MS[1]
    print(f'K589 ns cell {"PASS" if ok else "RED"}: with no member to answer, {OP}() ended as above')
    return 0 if ok else 1


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k589-', dir=os.environ.get('TMPDIR')))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    if env['EFS_TRANSPORT'] == 'rdma':  # the members listen on the RDMA device's address
        k.HOST = env.get('EFS_TEST_HOST') or env.get('RDMA_IP') or k.HOST
    gate, fifo = work / 'gate', work / 'held'
    os.mkfifo(fifo)
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    frozen = call = None
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(gate)} if n != 2 else None)
        c.wait_members([1, 2, 3], 3)
        k.place_leaders(c, 1, groups=(0,))
        k.place_leaders(c, 3, groups=(2,))
        m = k.Mount(c, 2, 'w', env=env)
        for i in range(64):   # a name's directory lands on the same shard each time it is made
            d = m.path / f'd{i}'
            os.mkdir(d)
            if not os.stat(d).st_ino & 1:   # even inode: group 2
                break
        else:
            print('K589 ns cell NOTRUN: no directory in group 2')
            return 77
        if OP == 'mkdir':
            os.rmdir(d)
            args = [str(d)]
        else:
            for j in range(64):   # its inode in the handler's group 2, so group 0 has one participant and a bare RESOLVE
                f = m.path / f'f{j}'
                f.write_bytes(b'x')
                if not os.stat(f).st_ino & 1:
                    break
            args = [str(f), str(d / 'g')]
            print(f'moved file ino={os.stat(f).st_ino}', flush=True)
        time.sleep(2)   # earlier transactions' RESOLVEs are out before the hold is armed
        k.place_leaders(c, 1, groups=(0,))
        k.place_leaders(c, 3, groups=(2,))
        if PAUSED:
            for p in c.procs.values():
                p.send_signal(signal.SIGSTOP)
            said = subprocess.run([sys.executable, '-c', CALL, OP, *args], capture_output=True, text=True, timeout=120).stdout
            for p in c.procs.values():
                p.send_signal(signal.SIGCONT)
            print(said, end='')
            m.close()
            return unanswered(said)
        gate.write_text(f'95 1 7 {fifo}\n')   # EFS_MSG_RAFT_MKFS, body[1] = EFS_MD_CMD_RESOLVE
        call = subprocess.Popen([sys.executable, '-c', CALL, OP, *args], stdout=subprocess.PIPE, text=True)
        holder, end = None, time.monotonic() + 30
        while not holder and time.monotonic() < end:
            holder = next((n for n in (1, 3) if 'EFS_FAULT_HOLD_REQUEST_FILE holds type=95' in c.last_run(n)), None)
            time.sleep(0.05)
        if not holder:
            print(call.communicate(timeout=60)[0], end='')
            print('K589 ns cell NOTRUN: no forwarded RESOLVE was held')
            return 77
        leaver = 4 - holder
        print(f'member {holder} holds the RESOLVE; member {leaver} runs the call', flush=True)
        frozen = c.procs[holder]
        frozen.send_signal(signal.SIGSTOP)
        leaving = c.procs.pop(leaver)
        print(f'SIGTERM pid={leaving.pid}', flush=True)
        leaving.send_signal(signal.SIGTERM)
        rc = leaving.wait(timeout=60)
        if DEAD:
            said = call.communicate(timeout=120)[0]
            print(said, end='')
            frozen.send_signal(signal.SIGCONT)
            os.close(os.open(fifo, os.O_WRONLY))
            for x in m.logp.read_text(errors='replace').splitlines():
                if 'inode-rpc: slow-ok' in x or 'inode-rpc: retry' in x or 'outcome' in x or 'lost exchange' in x:
                    print('mount:', x[:200])
            c.start(leaver)
            c.wait_members([1, 2, 3], 3)
            time.sleep(8)
            m2 = k.Mount(c, holder, 'x', env=env)
            for which, at in (('first', m.path), ('second', m2.path)):
                if OP == 'mkdir':
                    print(f'{which} mount: the name is {"there" if d.name in os.listdir(at) else "not there"}')
                else:
                    print(f'{which} mount: old name {"there" if f.name in os.listdir(at) else "not there"}, '
                          f'new name {"there" if "g" in os.listdir(at / d.name) else "not there"}')
            again = subprocess.run([sys.executable, '-c', CALL, OP, *args], capture_output=True, text=True, timeout=120)
            print(f'repeated: {again.stdout}', end='')
            m2.close()
            m.close()
            return unanswered(said)
        frozen.send_signal(signal.SIGCONT)
        continued = time.monotonic()
        os.close(os.open(fifo, os.O_WRONLY))
        print(f'member {leaver} exited rc={rc}; member {holder} continued', flush=True)
        said = call.communicate(timeout=120)[0]
        print(said, end='')
        print(f'returned {int((time.monotonic() - continued) * 1000)} ms after member {holder} continued')
        for x in m.logp.read_text(errors='replace').splitlines():
            if 'inode-rpc: slow-ok' in x or 'inode-rpc: retry' in x or 'outcome' in x or 'lost exchange' in x:
                print('mount:', x[:200])
        time.sleep(8)   # past HOST_REC_AGE_NS: what the cut left is resolved
        if OP == 'mkdir':
            there = [x for x in os.listdir(m.path) if x == d.name] == [d.name] and d.is_dir()
        else:
            there = os.listdir(d) == ['g'] and f.name not in os.listdir(m.path)
        cut = [x for x in c.last_run(leaver).splitlines() if 'forward-cut' in x and 'why=stop' in x]
        for x in cut:
            print(f'member {leaver}:', x[:200])
        print(f'change there once: {there}')
        m.close()
        if not there:
            print('K589 ns cell NOTRUN: the change was not made')
            return 77
        if f'{OP} 0 ' not in said:
            print(f'K589 ns cell RED: {OP}() failed although the change was made')
            return 1
        if not cut:   # a build without the repair prints none: its failure is the red above
            print('K589 ns cell NOTRUN: no forward was cut')
            return 77
        print(f'K589 ns cell PASS: {OP}() returned 0 and the change is there once')
        return 0
    finally:
        if frozen and frozen.poll() is None:
            frozen.send_signal(signal.SIGCONT)
        if call and call.poll() is None:
            call.kill()
        c.stop_all()
        print(f'logs: {work}')


if __name__ == '__main__':
    sys.exit(main())
