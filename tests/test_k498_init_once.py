#!/usr/bin/env python3
"""K498: forming a cluster is a one-time act: efsd --init-cluster, and a unit for each refusal.

No cluster is formed except for the two cells that need one. Each refusal must end with exit 1 and change nothing.
Red before: a plain start on an empty directory comes up as the seed of a new cluster.

Needs the built tests/faults/efsd and efs-mgmt; EFS_STORE_ROOT set.
"""
import hashlib
import os, re, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

PROTOCOL = 27  # EFS_PROTOCOL_VERSION

env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k498-init-', dir=os.environ.get('TMPDIR'))).resolve()
c = k.Cluster(work, 'init', [1, 2, 3], env)


def run(*args, cwd=None, **extra):
    """rc and output of one efsd that is expected to end; None when it is still running after 15 s."""
    try:
        p = subprocess.run([str(k.EFSD), *map(str, args), '--writers', '2', '--discovery-port', '0'],
                           cwd=cwd, env=dict(env, **extra), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
    except subprocess.TimeoutExpired as e:
        return None, (e.output or b'').decode(errors='replace')
    return p.returncode, p.stdout.decode(errors='replace')


def init(store, *more, **extra):
    return run('--init-cluster', c.ep(1), store, *more, **extra)


def tree(d):
    return sorted(str(p.relative_to(d)) for p in d.rglob('*'))


def refused(what, result, *words, keep=None, before=None):
    rc, out = result
    assert rc == 1 and all(w in out for w in words), f'{what}: exit {rc}:\n{out[-1500:]}'
    if keep is not None:
        assert tree(keep) == before, f'{what}: the refusal changed {keep}: {before} -> {tree(keep)}'
    print(f'K498: {what}: refused PASS')


def fresh(name):
    d = c.dir / name
    d.mkdir()
    return d


try:
    d = fresh('empty')
    rc, out = run(c.ep(1), d)
    want = (f'{d} has no member identity, so this server is not a member of any cluster.\n'
            f'If this server was a member before, its store is missing: check that its drives are mounted at {d}. '
            'If the store is lost, do not use --init-cluster (it would found a second, separate cluster), and do not '
            'join it as a new server: this version rebuilds nothing onto it and cannot remove the lost member. Keep '
            "the other members running; see the operations guide, 'A member whose store is lost'.\n"
            'To add a new server to an existing cluster: efsd --join SEED STORAGE.\n'
            'Only for the first server of a new cluster, once: efsd --init-cluster ADDR:PORT STORAGE.\n')
    said = re.sub(r'(?m)^\d{4}-\d\d-\d\dT[\d:.]+Z ', '', out)   # the daemon's log stamps every line
    assert rc == 1 and want in said, f'plain start on an empty directory: exit {rc}:\n{out[-1500:]}'
    assert not tree(d), f'the refused start left {tree(d)}'
    print('K498: plain start on an empty directory: refused, word for word, nothing left PASS')

    refused('--init-cluster with --join', init(d, '--join'), 'cannot be used with --join', keep=d, before=[])

    full = fresh('full')
    (full / 'somebody').write_text('x')
    (full / 'log').mkdir()
    refused('(d) a directory that is not empty', init(full), 'is not empty (', 'somebody', 'log',
            keep=full, before=tree(full))

    lf = fresh('lostfound')
    (lf / 'lost+found').mkdir()
    rc, out = init(lf)
    assert rc == 0 and 'founded cluster ' in out and 'Run this once only' in out, f'init: exit {rc}:\n{out[-800:]}'
    print('K498: --init-cluster on a directory with lost+found only PASS')
    refused('(f) a second --init-cluster', init(lf), 'already has a member identity (cluster ', 'state seed',
            'nothing was changed', keep=lf, before=tree(lf))

    # (e): a stand-in mount table says there is a mount beside the store, and none at it
    plain, table = fresh('plain'), work / 'mounts'
    table.write_text(f'/dev/x {plain.parent}/other ext4 rw 0 0\n')
    fault = {'EFS_FAULT_MOUNTS_FILE': str(table)}
    refused('(e) a plain directory beside mount points', init(plain, **fault), 'is not a mount point',
            'give its path once more', keep=plain, before=[])
    rc, out = init(plain, f'{plain}/', **fault)
    assert rc == 0, f'(e) with the path repeated: exit {rc}:\n{out[-800:]}'
    print('K498: (e) the path repeated founds the cluster PASS')

    # (e) from higher up, as /data1/01/NAME with /data1/02 mounted; a relative path that is not there yet
    deep = fresh('walk')
    (deep / '01').mkdir()
    table.write_text(f'/dev/x {deep}/02 ext4 rw 0 0\n')
    refused('(e) a sibling of a directory above', init(deep / '01' / 'name', **fault), 'is not a mount point',
            keep=deep, before=['01'])
    table.write_text('/dev/x /nk498/b ext4 rw 0 0\n')
    refused('(e) a path whose first component is missing', init('/nk498/a/store', **fault), 'is not a mount point')
    table.write_text(f'/dev/x {deep}/02 ext4 rw 0 0\n')
    refused('(e) a relative path not there yet', run('--init-cluster', c.ep(1), 'walk/01/name', cwd=c.dir, **fault),
            'is not a mount point', keep=deep, before=['01'])
    table.write_text(f'tmpfs {deep}/02 tmpfs rw 0 0\nproc {deep}/03 proc rw 0 0\n/dev/y /boot ext4 rw 0 0\n')
    rc, out = run('--init-cluster', c.ep(1), 'walk/01/name', cwd=c.dir, **fault)
    assert rc == 0, f'(e) pseudo file systems and a mount directly under / must not count: {rc}\n{out[-800:]}'
    print('K498: (e) no block or network file system beside, none directly under / : founds PASS')

    # Only the separate metadata directory has a mount point beside it.
    mw, data_root = fresh('metawalk'), fresh('meta-apart-root')
    apart = mw / 'metadata'
    apart.mkdir()
    table.write_text(f'/dev/x {mw}/other ext4 rw 0 0\n')
    refused('(e) --meta-storage beside mount points', init(data_root, '--meta-storage', apart, **fault),
            'is not a mount point', 'give its path once more', f'appending {apart}', 'keeping all options',
            keep=apart, before=[])
    assert not tree(data_root), 'the refusal changed the data root'
    rc, out = init(data_root, apart, '--meta-storage', apart, **fault)
    assert rc == 0, f'(e) --meta-storage with the path repeated: exit {rc}:\n{out[-800:]}'
    print('K498: (e) repeating the separate metadata path founds the cluster PASS')

    # a probe that fails is not "no identity": the path and the error, no advice
    if os.geteuid():
        shut = fresh('shut')
        (shut / 'mdraft').mkdir()
        (shut / 'mdraft').chmod(0)
        for what, got in (('plain start', run(c.ep(1), shut)), ('--init-cluster', init(shut))):
            refused(f'an identity that cannot be read, {what}', got, 'identity.bin: Permission denied')
            assert '--join' not in got[1] and '--init-cluster ADDR' not in got[1], got[1]
        (shut / 'mdraft').chmod(0o755)

    # The root must stay unchanged even on a join, which can prepare an empty store.
    linked, target = fresh('linked'), fresh('target')
    (linked / 'mdraft').symlink_to(target, target_is_directory=True)
    refused('linked control directory', run('--join', c.ep(1), linked, '--listen', c.ep(2)),
            'invalid control directory', keep=linked, before=['mdraft'])
    assert os.readlink(linked / 'mdraft') == str(target) and not tree(target)

    # The version check must precede endpoint and founding checks.
    ten = fresh('ten')
    shutil.copytree(Path(__file__).resolve().parent / 'fixtures' / 'k498-10-seed', ten / 'mdraft')
    old = 'another version (16, this build reads 18)'
    before = tree(ten)
    refused('a store of a 1.0 seed, plain start', run(c.ep(1), ten), old, keep=ten, before=before)
    refused('a store of a 1.0 seed, --init-cluster', init(ten), old, keep=ten, before=before)
    separate = fresh('join-meta')
    files = {p: p.read_bytes() for p in (ten / 'mdraft').iterdir()}
    refused('old data root with separate metadata', run('--join', c.ep(1), ten, '--listen', c.ep(2),
            '--meta-storage', separate), old, keep=ten, before=before)
    assert not tree(separate) and all(p.read_bytes() == data for p, data in files.items())

    # Form a current member to distinguish a missing identity (K498) from missing storage (K494).
    meta, root = fresh('member-meta'), fresh('member-root')
    f = k.Cluster(work, 'member', [1, 2, 3], env)
    try:
        f.start(1, store=root, args=('--meta-storage', str(meta)))
        for i in (2, 3):
            f.start(i, join=1)
        f.wait_log(1, r'raft-host: formed: 3 members', timeout=60)
    finally:
        f.stop_all()
    argv = [str(k.EFSD), f.ep(1), str(root), '--meta-storage', str(meta), '--writers', '2', '--discovery-port', '0']
    with open(work / 'member.log', 'w') as log:
        p = subprocess.Popen(argv, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        due = time.monotonic() + 60
        while 'listening on ' not in (said := (work / 'member.log').read_text()):
            assert p.poll() is None and time.monotonic() < due, f'the member did not start: {said[-1500:]}'
            time.sleep(0.2)
    finally:
        p.terminate()
        p.wait(60)
    assert '(3 committed members)' in said and 'no member identity' not in said, said[-1500:]
    print('K498: a formed member with --meta-storage starts PASS')

    def one(name, data, ident, word, other):
        for d, there in ((root, data), (meta, ident)):
            if not there:
                d.rename(d.with_name(d.name + '.away'))
                d.mkdir()
        p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)
        for d, there in ((root, data), (meta, ident)):
            if not there:
                shutil.rmtree(d)
                d.with_name(d.name + '.away').rename(d)
        assert p.returncode == 1 and word in p.stderr and other not in p.stderr, f'{name}: {p.stderr[-1500:]}'
        return p.stderr

    k494, k498 = 'no storage directory has a root marker', 'no member identity'
    one('storage drive missing', False, True, k494, k498)
    one('metadata drive missing', True, False, k498, k494)
    both = one('both missing', False, False, k498, k494)
    assert f'mounted at {meta} and at {root}.' in both, both[-1500:]
    print('K498/K494: one refusal for each missing drive, naming it PASS')

    refused('--join-with-member-down without --join', run(c.ep(1), d, '--join-with-member-down'),
            'goes with --join', keep=d, before=[])

    # a contact that answers the declaration but never the member list: no HELLO may leave the newcomer
    seen = []
    # Keep the test listener inside the same assigned range as the members.
    port, fake = k.claim_port('127.0.0.1')
    fake.listen()
    print(f'K498: test listener on 127.0.0.1:{port}', flush=True)

    def take(s, n):
        got = b''
        while len(got) < n and (more := s.recv(n - len(got))):
            got += more
        return got

    def serve():
        while True:
            try:
                s = fake.accept()[0]
            except OSError:
                return
            with s:
                while len(head := take(s, 5)) == 5:
                    size, kind = struct.unpack('>IB', head)
                    take(s, size - 1)
                    seen.append(kind)
                    if kind != 165:      # only CLIENT_HELLO is answered
                        break
                    s.sendall(struct.pack('>IB', 17, 166) + struct.pack('=iIQ', 0, PROTOCOL, 0))
    threading.Thread(target=serve, daemon=True).start()
    lone = fresh('lone')
    with open(work / 'lone.log', 'w') as log:
        p = subprocess.Popen([str(k.EFSD), '--join', '127.0.0.1:%d' % fake.getsockname()[1], '--listen', c.ep(2),
                              str(lone), '--discovery-port', '0'], env=dict(env, EFS_TRANSPORT='tcp'),
                             stdout=log, stderr=subprocess.STDOUT)
        try:
            due = time.monotonic() + 30
            while seen.count(245) < 3:   # MEMBERSHIP_READ, asked again after each silence
                assert time.monotonic() < due and p.poll() is None, (seen, (work / 'lone.log').read_text()[-800:])
                time.sleep(0.1)
        finally:
            p.kill()
            p.wait()
            fake.close()
    assert 2 not in seen, seen           # HELLO
    print('K498: a contact that gives no member list never gets a HELLO PASS')

    half = fresh('half')
    rc, out = init(half, EFS_FAULT_MEMBER_EXIT='before-identity')
    assert rc not in (0, 1) and (half / 'mdraft' / 'boot.bin').exists(), f'fault not reached: {rc}\n{out[-800:]}'
    rc, out = run(c.ep(1), half)
    assert rc == 1 and not (half / 'mdraft' / 'identity.bin').exists(), f'after a stopped init: {rc}\n{out[-800:]}'
    (half / 'mdraft' / 'other').write_bytes(b'x')
    refused('a stopped --init-cluster with something else beside it', init(half), 'is not empty (mdraft)')
    (half / 'mdraft' / 'other').unlink()
    rc, out = init(half)
    assert rc == 0 and 'founded cluster ' in out, f'a stopped --init-cluster run again: {rc}\n{out[-800:]}'
    print('K498: a founding cut short is finished by running it again PASS')

    # a cluster of three: the root marker and a member's state
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    due = time.monotonic() + 60     # a fourth server is added to a formatted cluster only
    while (got := k.mgmt(env, 'raft-mkfs', c.ep(1)))[0] != 0:
        assert time.monotonic() < due, got[1]
        time.sleep(0.5)             # no leader yet, as the launchers' retry
    c.stop(1)
    store = c.dir / 'n1'
    refused('(f) on a member of a formed cluster', init(store), 'already has a member identity', ', state ', 'nothing was changed')
    marked = fresh('marked')
    shutil.copy(store / '.efs-engine', marked / '.efs-engine')
    refused('a directory with a root marker', init(marked), 'it has a root marker', keep=marked,
            before=tree(marked))
    c.restart(1)
    c.wait_log(1, r'raft-host: up ')

    # a store that holds data and lost its identity keeps its own words, and nothing changes
    (store / 'mdraft' / 'identity.bin').rename(c.dir / 'identity.saved')
    before = tree(store)
    got = run(c.ep(1), store)
    refused('a store with data and no identity.bin', got, 'lost identity.bin', keep=store, before=before)
    assert '--join' not in got[1], got[1]
    (store / 'mdraft').rename(c.dir / 'mdraft.saved')
    before = tree(store)
    got = run(c.ep(1), store)
    refused('a store with a root marker and no mdraft', got, 'holds EFS data but no member identity',
            keep=store, before=before)
    assert '--join' not in got[1], got[1]

    # what the message tells the owner of a lost store: not at its old address, at a new one as a new member
    c.stop(3)
    shutil.rmtree(c.dir / 'n3')
    c.expected.add(3)
    # an empty store at the lost member's own ADDR:PORT: refused at the first look, and no HELLO
    c.start(3, join=2)
    assert c.wait_exit(3) == 1
    said = c.last_run(3)
    assert re.search(r'join refused: member 3 of cluster [0-9a-f]{16} is recorded at this address', said), said[-1500:]
    assert 'join waits' not in said and 'can never be a member' not in said, said[-1500:]
    print('K498: a new store at a lost member\'s own endpoint is refused at once, no HELLO PASS')
    c.start(3, join=2, args=('--join-with-member-down',))
    c.wait_log(3, r'can never be a member')   # told to all the same, the cluster still refuses that endpoint
    c.stop(3)
    shutil.rmtree(c.dir / 'n3')
    c.ports[3], held = k.claim_port()
    c.held.append(held)
    hellos = sum(c.log(i).count('joining store') for i in (1, 2))
    def receivers():    # the records a declaration could change, and what the members hold open
        return ([hashlib.sha256((c.dir / f'n{i}' / 'mdraft' / n).read_bytes()).hexdigest()
                 for i in (2,) for n in ('identity.bin', 'boot.bin')],   # an earlier cell moved member 1's files
                [len(os.listdir(f'/proc/{c.procs[i].pid}/fd')) for i in (1, 2)])

    before = receivers()
    c.start(3, join=2)
    c.wait_log(3, r'join waits: .*member 3 at ')
    time.sleep(10)
    early = receivers()[1]   # after the restart's own connections have come up
    time.sleep(31)   # thirty more passes of the join loop
    after = receivers()
    assert after[0] == before[0], 'a waiting joiner changed a member record'
    assert all(a <= b + 5 for a, b in zip(after[1], early)), (early, after[1])   # one kept per pass would be 30
    print('K498: thirty passes: member records unchanged, descriptors', early, after[1])
    assert c.alive(3) and c.last_run(3).count('join waits:') == 1, c.last_run(3)[-1500:]
    assert sum(c.log(i).count('joining store') for i in (1, 2)) == hellos   # no HELLO reached a member
    c.expected.add(3)
    c.procs[3].terminate()
    assert c.wait_exit(3) == 1
    print('K498: a join with a listed member down waits, says so once and sends no HELLO PASS')
    c.start(3, join=2, args=('--join-with-member-down',))
    c.wait_log(3, r'is being added')   # accepted as a new member; the addition itself takes about 30 s
    print('K498: a lost store is refused at its old address; a new one joins only with the flag PASS')

    # added, and its daemon never serves: the next joiner waits for it, and joins only when told to
    c.stop_all()
    c = k.Cluster(work, 'never', [1, 2, 3, 4, 5, 6], env)
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    due = time.monotonic() + 60
    while (got := k.mgmt(env, 'raft-mkfs', c.ep(1)))[0] != 0:
        assert time.monotonic() < due, got[1]
        time.sleep(0.5)             # no leader yet, as the launchers' retry

    # a frozen member accepts the connection and says nothing: not answering; the wait ends when it answers again
    hellos = sum(c.log(i).count('joining store') for i in (1, 2, 3))
    c.procs[2].send_signal(signal.SIGSTOP)
    try:
        c.start(4, join=1)
        c.wait_log(4, r'join waits: .*member 2 at ')
        time.sleep(3)
        assert c.alive(4) and sum(c.log(i).count('joining store') for i in (1, 2, 3)) == hellos   # no HELLO while waiting
    finally:
        c.procs[2].send_signal(signal.SIGCONT)
    c.wait_log(4, r'join: all listed members answer, joining', timeout=60)
    c.wait_members([1, 2, 3, 4], 4, timeout=120)
    print('K498: a frozen member counts as not answering PASS')

    c.expected.add(5)
    c.start(5, join=1, extra_env={'EFS_FAULT_MEMBER_EXIT': 'before-learn'})
    c.wait_exit(5, timeout=60)
    c.start(6, join=1)
    c.wait_log(6, r'join waits: .*member \d+ at %s' % re.escape(c.ep(5)), timeout=60)
    assert c.alive(6)
    c.expected.add(6)
    c.stop(6)
    c.start(6, join=1, args=('--join-with-member-down',))
    c.wait_log(6, r'is being added', timeout=60)
    print('K498: a member added that never serves makes the next joiner wait PASS')
finally:
    c.stop_all()
