"""K549 on separate hosts: k33_daemons starts its efsd members through agent.py, one per server host.

K549_AGENTS=CMD1,CMD2,CMD3 (each host's command directory, shared) and K549_IPS=IP1,IP2,IP3. Mounts and efs-mgmt
stay local. attach() changes the harness module; nothing else in it changes.
"""
import json, os, re, signal, subprocess, time, uuid
from pathlib import Path

AGENTS = [Path(p) for p in os.environ['K549_AGENTS'].split(',')]
IPS = dict(enumerate(os.environ['K549_IPS'].split(','), 1))


def send(i, **c):
    ident = f'{time.time():.3f}-{uuid.uuid4().hex[:8]}'
    tmp = AGENTS[i - 1] / f'{ident}.tmp'
    tmp.write_text(json.dumps(c))
    tmp.rename(AGENTS[i - 1] / f'{ident}.cmd')
    return ident


def answered(i, ident):
    # A listing, not a stat: a shared file system caches that a name was missing, for up to a minute.
    return f'{ident}.rc' in os.listdir(AGENTS[i - 1])


def answer(i, ident, timeout):
    rc = AGENTS[i - 1] / f'{ident}.rc'
    end = time.monotonic() + timeout
    while not answered(i, ident):
        if time.monotonic() > end:
            raise subprocess.TimeoutExpired(f'member {i} command {ident}', timeout)
        time.sleep(0.2)
    return json.loads(rc.read_text())


def parse(argv):
    """(member number, shared cluster directory) from the store argument .../<cluster>/n<i>."""
    for a in argv:
        m = re.fullmatch(r'(/.*)/n(\d)', str(a))
        if m:
            return int(m[2]), m[1]
    raise ValueError(f'no member store in {argv}')


def efs_env(env):
    return {k: v for k, v in (env or {}).items() if k.startswith('EFS_')}


class Proc:
    pid = None

    def __init__(self, argv, stdout, env):
        self.args, self.returncode = argv, None
        self.i, shared = parse(argv)
        (Path(shared) / f'n{self.i}' / '.started').touch()   # the harness reads an empty store as a new member
        self.ident = send(self.i, op='start', argv=argv, env=efs_env(env), shared=shared, log=stdout.name)

    def poll(self):
        rc = AGENTS[self.i - 1] / f'{self.ident}.rc'
        if self.returncode is None and answered(self.i, self.ident):
            self.returncode = json.loads(rc.read_text())
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = answer(self.i, self.ident, timeout or 600)
        return self.returncode

    def send_signal(self, sig):
        send(self.i, op='signal', of=self.ident, sig=int(sig))

    def terminate(self):
        self.send_signal(signal.SIGTERM)

    def kill(self):
        self.send_signal(signal.SIGKILL)


class Shim:
    """subprocess, except that a command whose program is efsd goes to its member's host."""
    def __init__(self, k):
        self.k = k

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def Popen(self, argv, *a, **kw):
        if str(argv[0]) == str(self.k.EFSD):
            return Proc([str(x) for x in argv], kw['stdout'], kw.get('env'))
        return subprocess.Popen(argv, *a, **kw)

    def run(self, argv, *a, **kw):
        if str(argv[0]) != str(self.k.EFSD):
            return subprocess.run(argv, *a, **kw)
        argv = [str(x) for x in argv]
        i, shared = parse(argv)
        ident = send(i, op='run', argv=argv, env=efs_env(kw.get('env')), shared=shared)
        rc, out, err = answer(i, ident, kw.get('timeout') or 600)
        return subprocess.CompletedProcess(argv, rc, out, err)


def fragments(cluster_dir, ino):
    s = f'{ino:020d}'
    part = '/' + '/'.join(s[n:n + 4] for n in range(0, 20, 4)) + '/'
    return sum(answer(i, send(i, op='frags', shared=str(cluster_dir), node=f'n{i}', part=part), 120) for i in IPS)


def attach(k):
    # The harness's directory here holds logs only, on the shared home; the stores are agent.py's, which takes a data
    # slot and nothing else. So EFS_STORE_ROOT stays unset and the harness's own store check does not apply here.
    assert not os.environ.get('EFS_STORE_ROOT')
    k.store_root = lambda: None
    mounts = os.environ['EFS_MOUNT_ROOT']   # the mount host's mount_root; never beside the logs on the shared home
    k.mount_path = lambda work: Path(mounts) / Path(work).name
    guard = k.guard
    k.guard = lambda kind, value: None if value is None else guard(kind, value)
    k.subprocess = Shim(k)
