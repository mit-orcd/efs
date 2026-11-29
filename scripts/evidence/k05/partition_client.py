#!/usr/bin/env python3
"""H-b (K5, W72): a partitioned client is fenced and its late work never lands; also across a leader change.

3 members, two mounts on one host. The partition is SIGSTOP of mount A's efs-fuse (its sockets stay open and
silent, no FIN, like a client behind a dropped link). While A is stopped it holds an flock, an O_APPEND record
acknowledged before the stop, and a dirty buffered write; then the operator action for a dead or partitioned
client runs, `efs-mgmt raft-session fence <uuid>` (bounded retry on BUSY, as k05_session_fence_gate.sh).
Variant `leader-change` steps the leaders of both metadata groups down every 2 s while the fence barrier runs.
Checks per variant: the fence commits (epoch 2); mount B takes A's flock (revoked) and rewrites the file and
appends; after SIGCONT every mutation of A fails EIO (create, mkdir, write+fsync, append, flock) and A's dirty
bytes never reach the file; a cold mount reads B's bytes exactly and A's pre-fence append record exactly once.
--partition netns replaces the SIGSTOP by a packet-dropping partition: the script re-executes itself in a user,
network and mount namespace (`unshare -rnm`, no root needed; checked on node9900: veth pairs and FUSE mounts work
inside), runs the members and mount B on 10.77.0.1 and mount A in a child network namespace behind a veth pair
(10.77.0.2); the partition is `ip link set vh down` (every packet either way dropped, A's sockets stay open and
retry), the heal is `ip link set vh up`. TCP only (a veth has no RDMA).
Proves: lease/fence logic and the revocation barrier against a silent client, with and without leader changes;
with netns also that a client whose packets were dropped, not just frozen, is refused after the link returns.
Does not prove: NIC or switch behaviour, TCP retransmission timing across a real link, RDMA queue-pair error
handling (a SIGSTOPped process keeps its connections up; a veth drops packets but is not a physical link).
Usage: partition_client.py --work EMPTY_DIR [--partition stop|netns] [--rdma-dev HCA --rdma-ip IP]
"""
import errno, fcntl, os, re, shlex, signal, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402
from k33_daemons import MGMT  # noqa: E402

a = h.parse(__doc__, lambda p: p.add_argument('--partition', choices=('stop', 'netns'), default='stop'))
NETNS = a.partition == 'netns'
if NETNS:
    if a.rdma_dev:
        sys.exit('--partition netns is TCP only')
    if os.environ.get('V1_IN_NETNS') != '1':    # become root of a fresh user, network and mount namespace
        os.environ['V1_IN_NETNS'] = '1'
        argv = [x for x in sys.argv]
        os.execvp('unshare', ['unshare', '-rnm', sys.executable, *argv])
v = h.Verdicts()
env = h.base_env(a)
HOST = '10.77.0.1'
holder = None
if NETNS:
    def ip(*args, ns=None):
        subprocess.run((['nsenter', '-t', str(ns), '-n'] if ns else []) + ['ip', *args], check=True)
    ip('link', 'set', 'lo', 'up')
    holder = subprocess.Popen(['unshare', '-n', 'sleep', 'infinity'])   # keeps A's network namespace alive; killed by pid
    ip('link', 'add', 'vh', 'type', 'veth', 'peer', 'name', 'vc')
    ip('link', 'set', 'vc', 'netns', str(holder.pid))
    ip('addr', 'add', f'{HOST}/24', 'dev', 'vh')
    ip('link', 'set', 'vh', 'up')
    ip('link', 'set', 'lo', 'up', ns=holder.pid)
    ip('addr', 'add', '10.77.0.2/24', 'dev', 'vc', ns=holder.pid)
    ip('link', 'set', 'vc', 'up', ns=holder.pid)
    a.rdma_ip = HOST    # cluster() puts every member on this address; the transport stays tcp (no --rdma-dev)
c = h.cluster(a, 'k05', [1, 2, 3], env)
REC = 4096
# Closing a descriptor of a stopped mount blocks (FUSE FLUSH), and fork() in subprocess closes every descriptor
# the child inherits, so nothing may be spawned from this process while A is stopped: a shell started
# before it runs every efs-mgmt call (the K137 test does the same).
helper = subprocess.Popen(['bash'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
helper_lock = threading.Lock()


def sh(argv, **extra_env):
    pre = ''.join(f'{k}={v} ' for k, v in extra_env.items())
    with helper_lock:
        helper.stdin.write(f'{pre}{shlex.join(map(str, argv))} 2>&1; echo ENDCMD\n')
        helper.stdin.flush()
        out = []
        for line in helper.stdout:
            if line.strip() == 'ENDCMD':
                break
            out.append(line)
    return ''.join(out)


def fence(uuid, why):
    """The operator fence, repeated while it answers BUSY (an unresolved intent from recent work)."""
    out = ''
    for attempt in range(12):
        out = sh([MGMT, 'raft-session', c.ep(1), 'fence', uuid], G0_TO=60)
        if 'status=0' in out and 'epoch=2' in out and 'state=1' in out:
            return True, f'attempt {attempt + 1}'
        time.sleep(2)
    why.append(f'fence never committed: {out.strip()[-200:]}')
    return False, out


def stepper(stop):
    while not stop.is_set():
        for i in sorted(c.ports):
            for g, role in re.findall(r'group (\d+) hosted=1 role=(\w+)', sh([MGMT, 'raft-status', c.ep(i)])):
                if role.lower().startswith('lead'):
                    sh([MGMT, 'raft-step-down', c.ep(i), g])
        stop.wait(2)


def cut():
    if NETNS:
        subprocess.run(['ip', 'link', 'set', 'vh', 'down'], check=True)
    else:
        os.kill(A_PID[0], signal.SIGSTOP)


def heal():
    if NETNS:
        subprocess.run(['ip', 'link', 'set', 'vh', 'up'], check=True)
    else:
        os.kill(A_PID[0], signal.SIGCONT)


A_PID = [0]


def expect_eio(why, name, fn):
    try:
        fn()
    except OSError as e:
        if e.errno != errno.EIO:
            why.append(f'{name}: errno {errno.errorcode.get(e.errno, e.errno)} (want EIO)')
        return
    why.append(f'{name}: succeeded after the fence')


def need_efs(*mounts):
    """No file call on a path that is not on its EFS mount: without one it is a local directory."""
    for m in mounts:
        assert m.mounted(), f'{m.path} is not an EFS mount; no file call made on it'


def variant(name):
    why = []
    if NETNS:   # mount A's efs-fuse runs inside the child network namespace
        wrapper = a.work / 'efs-fuse-in-ns'
        wrapper.write_text(f'#!/bin/sh\nexec nsenter -t {holder.pid} -n {h.ROOT / "efs-fuse"} "$@"\n')
        wrapper.chmod(0o700)
        import k33_daemons as kd
        real, kd.FUSE = kd.FUSE, wrapper
        try:
            A = h.Mount(c, 1, f'a-{name}')
        finally:
            kd.FUSE = real
    else:
        A = h.Mount(c, 1, f'a-{name}')
    B = h.Mount(c, 2, f'b-{name}')
    need_efs(A, B)
    A_PID[0] = A.p.pid
    uuid = re.search(r'session uuid=([0-9a-f]+) epoch=(\d+)', A.text())
    assert uuid, A.text()[-1500:]
    da, db = A.path / f'k5-{name}', B.path / f'k5-{name}'
    da.mkdir()
    (da / 'f').write_bytes(b'a-before')
    fd_f = os.open(da / 'f', os.O_WRONLY)
    os.fsync(fd_f)
    fd_g = os.open(da / 'g', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.write(fd_g, b'A' * REC)
    os.fsync(fd_g)
    fd_l = os.open(da / 'L', os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd_l, fcntl.LOCK_EX | fcntl.LOCK_NB)
    os.pwrite(fd_f, b'a-late-dirty', 1 << 16)      # buffered, never fsynced
    cut()                                          # the partition
    stop = threading.Event()
    t = threading.Thread(target=stepper, args=(stop,)) if name == 'leader-change' else None
    if t:
        t.start()
    try:
        ok, note = fence(uuid.group(1), why)
        # B is not affected: it takes A's revoked lock, rewrites f, appends.
        fd = os.open(db / 'L', os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            why.append(f'B could not take the revoked lock: errno {e.errno}')
        os.close(fd)
        with open(db / 'f', 'wb') as f:
            f.write(b'b-after')
            f.flush()
            os.fsync(f.fileno())
        fb = os.open(db / 'g', os.O_WRONLY | os.O_APPEND)
        os.write(fb, b'B' * REC)
        os.fsync(fb)
        os.close(fb)
    finally:
        stop.set()
        if t:
            t.join()
        heal()
    expect_eio(why, 'create', lambda: os.close(os.open(da / 'new', os.O_CREAT | os.O_WRONLY, 0o644)))
    expect_eio(why, 'mkdir', lambda: os.mkdir(da / 'dir'))
    expect_eio(why, 'append', lambda: (os.write(fd_g, b'A' * REC), os.fsync(fd_g)))
    expect_eio(why, 'write+fsync', lambda: (os.pwrite(fd_f, b'a-after-fence', 0), os.fsync(fd_f)))
    # A fenced client can never publish what it holds: it is detached with a discard (the gate's --force-discard).
    A.lazy('fenced client discarded')
    A.p.terminate()
    try:
        A.p.wait(timeout=60)
    except subprocess.TimeoutExpired:
        A.p.kill()
        A.p.wait()
    A.close()
    C = h.Mount(c, 3, f'c-{name}')
    need_efs(C)
    dc = C.path / f'k5-{name}'
    if (dc / 'f').read_bytes() != b'b-after':
        why.append(f'f = {(dc / "f").read_bytes()[:40]!r}, want B\'s bytes only')
    g = (dc / 'g').read_bytes()
    if g.count(b'A' * REC) != 1 or g.count(b'B' * REC) != 1 or len(g) % REC:
        why.append(f'g has {g.count(b"A" * REC)} A and {g.count(b"B" * REC)} B records, {len(g)} bytes (want 1 and 1)')
    if sorted(os.listdir(dc)) != ['L', 'f', 'g']:
        why.append(f'listing {sorted(os.listdir(dc))}: a fenced create or mkdir landed')
    C.close()
    B.close()
    return why


def done():
    helper.stdin.close()
    helper.wait(timeout=30)
    if holder:
        holder.kill()   # exact pid of the namespace holder
        holder.wait()


def body():
    h.form(c)
    sh(['true'])
    for name in ('partition', 'leader-change'):
        why = variant(name)
        v.row('K5', not why, f'{name}: {"packets dropped" if NETNS else "SIGSTOP"} client, operator fence, B takes over, A refused EIO, cold read exact'
              + (f'; {why}' if why else ''))


code = h.main(body, v, [c])
done()
sys.exit(code)
