#!/usr/bin/env python3
"""K498: can confirmed data be lost when the first server starts on an empty directory?

Three private members. The files are in the root directory, whose inode 1 puts them in raft
group 0, the only one an unformed seed hosts. 5 files are written with all three up. Member 3 is stopped; 50 files are written, one old
file is overwritten, each fsync()ed, and the directory too. Member 1 is stopped, member 3 is started and member 2
is SIGKILLed at once, so 3 has not caught up. Member 1 is started on an empty directory (arm `empty`) or on its own
(arm `control`, the only difference). Members 3 and 2 are restarted with their first command line (--join member 1). The files are read through 3; member 2 is started again and they are read
through 3 and through 2. It prints what happens; it asserts only the set-up.

Run from a tree built with `make all tests/faults/efsd`:
EFS_STORE_ROOT=<dir on the data volume> EFS_MOUNT_ROOT=<mount dir> TMPDIR=<dir under the data volume> \\
python3 scripts/evidence/k498/empty_voter_cell.py empty|control [runs]
"""
import hashlib, os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path

# The reader: a process of its own, one thread per name, so a hung call costs one deadline for all and can be killed.
READER = r'''
import errno, hashlib, os, sys, threading
d, names = sys.argv[1], sys.argv[2:]
def say(*a):
    print(*a, flush=True)
def one(n):
    p = os.path.join(d, n)
    try:
        st = os.stat(p)
        say('STAT', n, st.st_size, st.st_ino)
    except OSError as e:
        say('STAT', n, 'errno', errno.errorcode.get(e.errno, e.errno))
    try:
        with open(p, 'rb') as f:
            say('READ', n, hashlib.sha256(f.read()).hexdigest())
    except OSError as e:
        say('READ', n, 'errno', errno.errorcode.get(e.errno, e.errno))
def listing():
    try:
        say('LIST', *sorted(os.listdir(d)))
    except OSError as e:
        say('LISTERR', errno.errorcode.get(e.errno, e.errno))
ts = [threading.Thread(target=listing)] + [threading.Thread(target=one, args=(n,)) for n in names]
for t in ts:
    t.start()
for t in ts:
    t.join()
'''
LINES = (r'vote (granted|refused)|became leader|leader steps down|rejecting AE|resync|AE conflict|INSTALLED|'
         r'refused|halted|fenced')


def body(name, gen):   # the overwrite has another size, so a rolled-back file shows without reading its bytes
    return hashlib.shake_256(f'{name}.{gen}'.encode()).digest(8192 if gen == 1 else 4096)


def position(k, c, i, group):
    try:
        return k.kv_position(c, i, group)
    except (RuntimeError, AssertionError) as e:
        return 'no answer: ' + str(e)[-80:]


def status(k, c, i):
    """(group-0 leader as member i sees it, its raft-status lines for groups 0 and 2)."""
    out = k.mgmt(c.env, 'raft-status', c.ep(i))[1]
    lead = re.search(r'leaders.* group0=node(\d+)', out)
    said = [' '.join(re.findall(r'(?:group \d+|role=\w+|leader=-?\d+|term=\d+|commit=\d+|last=\d+|last_term=\d+)', x))
            for x in out.splitlines() if re.match(r'\s+group [02] ', x)]
    return int(lead.group(1)) if lead else 0, said


def show(k, c, ids, tag):
    for i in ids:
        lead, said = status(k, c, i)
        print(f'  [{tag}] member {i}: group 0 leader = node {lead}; ' + ' | '.join(said), flush=True)


def read_all(k, c, via, want, tag, env):
    """One mount through member `via`; returns after at most 90 s."""
    try:
        m = k.Mount(c, via, tag, env=env)
    except AssertionError as e:
        print(f'  [{tag}] mount through member {via} did not come up: {str(e).splitlines()[0]}', flush=True)
        return
    out = c.dir / f'{tag}.out'
    with open(out, 'w') as f:
        p = subprocess.Popen([sys.executable, '-c', READER, str(m.path), *want], stdout=f, stderr=f)
        try:
            p.wait(timeout=90)
        except subprocess.TimeoutExpired:
            p.kill()
    lines = [x.split() for x in out.read_text().splitlines()]
    listed = next((x[1:] for x in lines if x and x[0] == 'LIST'), None)
    stats = {x[1]: x[2:] for x in lines if x and x[0] == 'STAT'}
    reads = {x[1]: x[2:] for x in lines if x and x[0] == 'READ'}
    n = dict.fromkeys(('name_ok', 'ENOENT', 'wrong_size', 'stat_errno', 'stat_timeout',
                       'bytes_ok', 'bytes_other', 'read_errno', 'read_timeout'), 0)
    errnos = {}
    for name, (gen, digest) in want.items():
        s, r = stats.get(name), reads.get(name)
        if s is None:
            n['stat_timeout'] += 1
        elif s[0] == 'errno':
            n['ENOENT' if s[1] == 'ENOENT' else 'stat_errno'] += 1
            errnos['stat ' + s[1]] = errnos.get('stat ' + s[1], 0) + 1
        else:
            n['name_ok' if int(s[0]) == len(body(name, gen)) else 'wrong_size'] += 1
        if r is None:
            n['read_timeout'] += 1
        elif r[0] == 'errno':
            n['read_errno'] += 1
            errnos['read ' + r[1]] = errnos.get('read ' + r[1], 0) + 1
        else:
            n['bytes_ok' if r[0] == digest else 'bytes_other'] += 1
            if r[0] != digest:
                print(f'  [{tag}] {name}: OTHER bytes' + (' (the old ones)' if r[0] == hashlib.sha256(
                    body(name, 1)).hexdigest() else ''), flush=True)
    missing = None if listed is None else sorted(set(want) - set(listed))
    print(f'  [{tag}] through {via}: listing ' + (
        'failed or timed out ' + ' '.join(x[1] for x in lines if x and x[0] == 'LISTERR') if listed is None else
        f'{len(listed)} names, {len(missing)} of {len(want)} missing {missing[:4]}') +
        f'; {", ".join(f"{a}={b}" for a, b in n.items() if b)}; {errnos}', flush=True)
    for grp in (0, 2):   # which raft group holds each file's inode row: odd inode shard = group 0
        names = [a for a, s in stats.items() if s and s[0] != 'errno' and (int(s[1]) & 1) == (grp == 0)]
        print(f'  [{tag}]   inodes of group {grp} that answered stat: {len(names)}', flush=True)
    p = subprocess.run(['fusermount3', '-u', str(m.path)], capture_output=True)
    if p.returncode:
        subprocess.run(['fusermount3', '-uz', str(m.path)], capture_output=True)
    m.p.kill()
    m.p.wait()
    m.closing = True
    c.mounts.remove(m)


def say_lines(c, ids, tag):
    for i in ids:
        got = [x for x in c.last_run(i).splitlines() if re.search(LINES, x)]
        for x in got[:10]:
            print(f'  [{tag}] m{i}: {x[:250]}')
        if len(got) > 10:
            print(f'  [{tag}] m{i}: ... {len(got) - 10} more, last: {got[-1][:250]}')
    sys.stdout.flush()


def run(k, work, arm, r, env):
    print(f'RUN {arm} {r}', flush=True)
    c = k.Cluster(work, f'{arm}{r}', [1, 2, 3], env)
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        want = {}

        def write(m, name, gen):
            fd = os.open(m.path / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            try:
                os.write(fd, body(name, gen))
                os.fsync(fd)
            finally:
                os.close(fd)
            want[name] = (gen, hashlib.sha256(body(name, gen)).hexdigest())

        def sync_dir(m):
            fd = os.open(m.path, os.O_RDONLY | os.O_DIRECTORY)
            os.fsync(fd)
            os.close(fd)

        m = k.Mount(c, 2, 'w1', env=env)
        for j in range(5):
            write(m, f'before{j}', 1)
        sync_dir(m)
        m.close()
        print('  member 3 before its stop (applied, commit): g0', position(k, c, 3, 0), 'g2', position(k, c, 3, 2))
        c.stop(3)
        m = k.Mount(c, 2, 'w2', env=env)
        for j in range(50):
            write(m, f'f{j:02d}', 1)
        write(m, 'before0', 2)   # an overwrite that 3 never saw
        sync_dir(m)
        m.close()
        print('  all fsync()s returned 0; member 2 then: g0', position(k, c, 2, 0), 'g2', position(k, c, 2, 2), flush=True)

        c.stop(1)
        if arm == 'empty':
            (c.dir / 'n1').rename(c.dir / 'n1.aside')
        c.start(3, join=1)
        c.stop(2, signal.SIGKILL)
        c.start(1)
        c.wait_log(1, r'listening on ', timeout=60)
        end = time.time() + 30   # an election shows within seconds; this is the observation window
        while time.time() < end and not status(k, c, 3)[0]:
            time.sleep(0.5)
        time.sleep(3)   # what a new leader and member 1 then say to each other
        show(k, c, (1, 3), 'step c')
        print('  fragment files per store:', {d.name: k.fragments(d) for d in sorted(c.dir.glob('n*')) if d.is_dir()})
        table = k.mgmt(c.env, 'status', c.ep(1))[1]   # where member 1 can send a reply to
        print('  [step c] member 1 node table:', re.findall(r'Cluster nodes \(\d+\)|^\s+node \d+: \S+', table, re.M))
        say_lines(c, (1, 3), 'c')
        read_all(k, c, 3, want, f'{arm}{r}-c3', env)

        c.start(2, join=1)
        c.wait_log(2, r'listening on ', timeout=60)
        time.sleep(10)   # elections and catch-up after 2 is back
        show(k, c, (1, 2, 3), 'step d')
        say_lines(c, (1, 2, 3), 'd')
        read_all(k, c, 3, want, f'{arm}{r}-d3', env)
        read_all(k, c, 2, want, f'{arm}{r}-d2', env)
        print(f'  logs: {c.dir}', flush=True)
    finally:
        c.stop_all()


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
    import k33_daemons as k
    arm, runs = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1
    assert arm in ('empty', 'control'), __doc__
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    work = Path(tempfile.mkdtemp(prefix='efs-k498-', dir=os.environ.get('TMPDIR')))
    for r in range(1, runs + 1):
        try:
            run(k, work, arm, r, env)
        except (AssertionError, OSError, RuntimeError) as e:
            print(f'RUN {arm} {r} DID NOT FINISH: {type(e).__name__}: {str(e)[:1500]}', flush=True)


if __name__ == '__main__':
    main()
