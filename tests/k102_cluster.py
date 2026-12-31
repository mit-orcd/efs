"""What the K102 join reds share: three loopback efsd, calls made with efs-mgmt (no mount), offline row damage."""
import os, re, shlex, socket, struct, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
from sanitize_env import cflags, libefs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
QUOTA = os.environ.get('K102_QUOTA', '256M')   # small: these hold a few dozen inodes



def build(work, name):
    out = Path(work) / name
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=gnu11', '-D_GNU_SOURCE', '-I' + str(ROOT / 'include'), str(ROOT / 'tests' / f'{name}.c'), libefs(),
        '-pthread', '-lm', '-ldl', *([] if sys.platform != 'linux' else ['-libverbs']), '-o', str(out)], check=True)
    return str(out)


VERSION = int(re.search(r'define EFS_PROTOCOL_VERSION +(\d+)u', (ROOT / 'include/efs/protocol.h').read_text()).group(1))
HELLO = struct.pack('>IB', 25, 165) + b'EFSP' + struct.pack('=IQQ', 33, 2, 0)   # as tests/test_expiry_policy_live.py
PUT, PUT_REPLY, GCSEG, GCSEG_REPLY, GEOMETRY = 157, 158, 161, 162, 8192


def exact(s, n):
    b = b''
    while len(b) < n:
        part = s.recv(n - len(b))
        assert part, 'connection closed'
        b += part
    return b


def ask(port, kind, body):
    with socket.create_connection(('127.0.0.1', port), timeout=200) as s:
        s.sendall(HELLO)
        exact(s, struct.unpack('>I', exact(s, 4))[0])
        s.sendall(struct.pack('>IB', len(body) + 1, kind) + body)
        reply = exact(s, struct.unpack('>I', exact(s, 4))[0])
        return reply[0], reply[1:]


def cut_logs():
    """For a rebuild arm, before Three(): a small snapshot window, so the member's log no longer holds its history. With
    the whole log a rebuild comes out right even without the import marks."""
    os.environ['EFS_FAULT_SNAP_BYTES'] = '4096'


class Three:
    def __init__(self, name, extra_env=None):
        for b in (k.EFSD, k.MGMT):
            if not b.exists():
                sys.exit(f'{b} missing: run make tests/faults/efsd efs-mgmt first')
        self.work = Path(tempfile.mkdtemp(prefix=f'efs-{name}-', dir=os.environ.get('TMPDIR')))
        self.env = dict(os.environ, EFS_TRANSPORT='tcp')
        self.tool = build(self.work, 'k102_rows')
        self.c = k.Cluster(self.work, name, [1, 2, 3], self.env)
        for i in (1, 2, 3):
            self.c.start(i, join=1 if i > 1 else None, extra_env=extra_env, quota=QUOTA)
        for i in (1, 2, 3):
            self.c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
        self.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        print(f'[{name}] work {self.work}', flush=True)

    def group(self, ino):
        return int(subprocess.check_output([self.tool, 'group', str(ino)]))

    def damage(self, how, i, ino):
        """Member i must be stopped."""
        kv = [p for p in (self.c.dir / f'n{i}').rglob('mdraft/kv') if p.is_dir()]
        assert len(kv) == 1, kv
        subprocess.run([self.tool, how, str(kv[0]), str(ino)], check=True)

    def call(self, i, op, *args):
        """(status or None, primary node id, raw output) of one efs-mgmt raft-<op> at member i."""
        rc, out = k.mgmt(self.env, f'raft-{op}', self.c.ep(i), *map(str, args))
        m = re.search(r'status=(\d+)(?: primary=(\d+))?', out)   # readdir prints no primary
        return (int(m.group(1)), int(m.group(2) or 0), out) if m else (None, 0, out)

    def make(self, i, parent, name, mode=0o100644, timeout=30):
        end = time.monotonic() + timeout * k.SLOW
        while True:
            st, primary, out = self.call(i, 'create', parent, name, mode)
            if st == 7 and primary:
                i = next(j for j in (1, 2, 3) if self.c.node_id(j) == primary)
            if st == 0:
                return int(re.search(r'ino=(\d+)', out).group(1))
            assert time.monotonic() < end, out
            time.sleep(0.2)

    def one_per_group(self, parent=1, mode=0o040755, prefix='g'):  # directories spread over the shards
        got = {}
        for n in range(64):
            ino = self.make(1, parent, f'{prefix}{n}', mode)
            got.setdefault(self.group(ino), ino)
            if len(got) == 2:
                return got
        raise AssertionError(f'64 creates gave inodes of one group only: {got}')

    def read_at(self, i, ino, timeout=30):
        """True once member i itself answers a GETATTR of ino with status 0."""
        end = time.monotonic() + timeout * k.SLOW
        while time.monotonic() < end:
            if self.call(i, 'getattr', ino)[0] == 0:
                return True
            time.sleep(0.2)
        return False

    def fill(self, dirs, n=100):
        """n files in each group's directory; they are part of what a rebuilt member must answer for."""
        return [self.make(1, dirs[g], f'fill{k_}') for g in (0, 2) for k_ in range(n)]

    def rebuild(self, i, dirs, present, gone=()):
        """K548 on the failed member i: the status sends here; `efsd --rebuild-kv` with i stopped; it starts, takes both
        images, acknowledges writes, then leads both groups and answers for every ino of `present` and none of `gone`.
        Returns what failed."""
        out = k.mgmt(self.env, 'raft-status', self.c.ep(i))[1]
        if out.count('rebuild from a sound member: efsd --rebuild-kv') != 2:
            return ['the status of the failed member does not send to --rebuild-kv for both groups']
        snaps = [int(x) for x in re.findall(r'group \d+ hosted=1 .*? snap=(\d+)', out)]
        if len(snaps) != 2 or not all(snaps):
            return [f'not proven: member {i} has not cut its log (snap={snaps})']
        self.c.stop(i)
        store = [p for p in (self.c.dir / f'n{i}').rglob('mdraft') if p.is_dir()][0].parent
        r = subprocess.run([str(k.EFSD), '--rebuild-kv', str(store)], capture_output=True, text=True, env=self.env,
                           timeout=120 * k.SLOW)
        if r.returncode:
            return [f'--rebuild-kv rc={r.returncode}: {r.stderr.strip()[-300:]}']
        self.restart(i)
        end = time.monotonic() + 60 * k.SLOW
        while True:
            said, theirs, lead = self.applied(i), self.applied(1), k.mgmt(self.env, 'raft-status', self.c.ep(i))[1]
            if 'halted:' not in lead and all(g in said and said[g][1] >= theirs[g][0] for g in (0, 2)):
                break
            if time.monotonic() > end:
                return [f'member {i} did not catch up in time: {said} against {theirs}']
            time.sleep(0.5)
        print(f'member {i} after --rebuild-kv: (commit, applied)={said}, not halted')
        j, bad = next(n for n in (2, 3) if n != i), []
        self.c.stop(j)   # a commit now needs member i
        for g in (0, 2):
            try:
                present = [*present, self.make(1, dirs[g], f'rebuilt{g}')]
            except AssertionError as e:
                bad.append(f'group {g}: no create with member {j} stopped: {e}')
        self.restart(j)
        k.place_leaders(self.c, i)
        miss = next((n for n in present if not self.read_at(i, n)), None)   # the first miss: each one waits its bound
        if miss is not None:
            bad.append(f'member {i} as leader does not answer for ino {miss}')
        bad += [f'member {i} still has the unlinked ino {n}' for n in gone if self.call(i, 'getattr', n)[0] == 0]
        if set(self.c.leader_placement(1).values()) != {self.c.node_id(i)}:
            bad.append(f'member {i} did not lead both groups while it was read')
        return bad

    def restart(self, i, **kw):
        self.c.restart(i, quota=QUOTA, **kw)

    def applied(self, i):
        """{group: (commit, applied)} as member i reports them."""
        rc, out = k.mgmt(self.env, 'raft-status', self.c.ep(i))
        return {int(g): (int(a), int(b))
                for g, a, b in re.findall(r'group (\d+) hosted=1 .*?commit=(\d+) applied=(\d+)', out)}

    def sample(self, want, bound):
        """Ask every {(member, label): (op, args_of(n))} until each was answered or bound seconds passed.

        Answered: status 0 from the member, or a refusal naming another member which then answers 0. Returns
        ({key: {(status, primary): times}}, set of answered keys)."""
        t0, seen, ok, n = time.monotonic(), {}, set(), 0
        while ok != set(want) and time.monotonic() - t0 < bound * k.SLOW:
            for key, (op, args) in sorted(want.items()):
                i = key[0]
                n += 1
                st, primary, _ = self.call(i, op, *args(n))
                seen.setdefault(key, {}).setdefault((st, primary), 0)
                seen[key][(st, primary)] += 1
                if st == 7 and primary and primary != self.c.node_id(i):
                    other = next(j for j in (1, 2, 3) if self.c.node_id(j) == primary)
                    n += 1
                    st = self.call(other, op, *args(n))[0]
                if st == 0:
                    ok.add(key)
            time.sleep(0.2)
        for key, v in sorted(seen.items()):
            print(f'member {key[0]} {key[1]:10s} (status, primary) -> times: {v}')
        return seen, ok

    def stop(self):
        self.c.stop_all()
