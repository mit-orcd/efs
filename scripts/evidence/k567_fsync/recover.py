#!/usr/bin/env python3
"""K567: ways to bring back the refused member with what 8bf5a1cf3fb3 has, on copies of this run's own cut store,
each checked by comparing every row of both groups with a healthy member's.
EFS_STORE_ROOT=... python3 recover.py TREE durable_shim.so PROBE_EFSD KVDUMP
The Raft log is cut (small window) before the fsync is held. Members 2 and 3 are healthy."""
import os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

tree, shim = Path(sys.argv[1]).resolve(), str(Path(sys.argv[2]).resolve())
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402
k.EFSD = Path(sys.argv[3]).resolve()
KVDUMP = str(Path(sys.argv[4]).resolve())

work = Path(tempfile.mkdtemp(prefix='k567rec-', dir=os.environ['TMPDIR']))
env = dict(os.environ, EFS_TRANSPORT='tcp', LD_PRELOAD=shim, EFS_FAULT_SNAP_BYTES='4096')
menv = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', [1, 2, 3, 4], env)
ctl = {i: work / f'ctl{i}' for i in (1, 2, 3, 4)}
serial = [0]


def up(i):
    return c.procs.get(i) is not None and c.procs[i].poll() is None


def status(i):
    out = k.mgmt(menv, 'raft-status', c.ep(i))[1]
    return {int(g): (int(a), int(v, 16)) for g, a, v in
            re.findall(r'group (\d+) hosted=1 .*?applied=(\d+) voters=(0x[0-9a-f]+)', out)}


def create(name):
    end = time.monotonic() + 60
    while True:
        for i in (2, 3, 4, 1):
            if i in c.ports and (i == 1 or up(i)):
                out = k.mgmt(menv, 'raft-create', c.ep(i), '1', name, str(0o100644))[1]
                if 'status=0' in out:
                    return
        assert time.monotonic() < end, out
        time.sleep(0.2)


def traffic(n):
    for _ in range(n):
        serial[0] += 1
        create(f'f{serial[0]}')


def settle(members):
    """the members' applied indexes, once equal; None if they never are"""
    end = time.monotonic() + 30
    while time.monotonic() < end:
        time.sleep(1)
        got = [{g: a for g, (a, _) in status(i).items()} for i in members]
        if all(len(x) == 2 and x == got[0] for x in got):
            return got[0]
    print('  applied never equal:', dict(zip(members, got)))
    return None


def rows(members):
    """stop them all and compare each one's rows with the first's"""
    for i in members:
        c.stop(i)
    got = {}
    for i in members:
        out = work / f'rows{serial[0]}-{i}'
        copy = work / f'kvcopy{serial[0]}-{i}'
        shutil.copytree(c.dir.resolve() / f'n{i}/mdraft/kv', copy)
        subprocess.run([KVDUMP, str(copy), str(out)], check=True)
        got[i] = [Path(f'{out}.{g}').read_bytes() for g in (0, 2)]
    a = members[0]
    return ', '.join(f'member {i} vs {a}: group0 {"SAME" if got[i][0] == got[a][0] else "DIFFER"} '
                     f'({len(got[i][0])}/{len(got[a][0])} B), group2 {"SAME" if got[i][1] == got[a][1] else "DIFFER"} '
                     f'({len(got[i][1])}/{len(got[a][1])} B)' for i in members[1:])


def restart(*members):
    for i in members:
        c.restart(i, extra_env={'K567_DIR': str(ctl[i])}, quota='256M')
    time.sleep(3)


try:
    for i in (1, 2, 3):
        ctl[i].mkdir()
        c.start(i, join=1 if i > 1 else None, extra_env={'K567_DIR': str(ctl[i])}, quota='256M')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    port4 = c.ports.pop(4)  # place_leaders asks every listed member; 4 is not started yet
    print('leaders', k.place_leaders(c, 1), 'work', work, flush=True)
    c.ports[4] = port4
    traffic(120)
    time.sleep(4)
    before = status(1)
    (ctl[1] / 'hold').touch()
    p = subprocess.Popen([str(k.MGMT), 'raft-create', c.ep(1), '1', 'heldentry', str(0o100644)], env=menv,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while not any(status(1)[g][0] > before[g][0] for g in before):
        time.sleep(0.1)
    time.sleep(3)
    argv = c.procs[1].args
    c.stop(1, signal.SIGKILL)
    p.kill()
    p.wait()
    (ctl[1] / 'hold').unlink()
    store = Path([a for a in argv if a.endswith('/n1')][-1])
    for note in ctl[1].glob('*.path'):
        path = Path(note.read_text())
        if path.exists():
            shutil.copyfile(note.with_suffix('.durable'), path)
    cut = work / 'n1.cut'
    shutil.copytree(store, cut, symlinks=True)
    print('control, members 2 and 3 after the cut:', settle([2, 3]), rows([2, 3]))
    restart(2, 3)
    tries = [0]

    def start_one(label, change):
        tries[0] += 1
        if store.exists():
            store.rename(work / f'n1.try{tries[0]}.before')
        shutil.copytree(cut, store, symlinks=True)
        change(store / 'mdraft')
        log = work / f'try{tries[0]}.log'
        with open(log, 'w') as f:
            d = subprocess.Popen(argv, stdout=f, stderr=subprocess.STDOUT, env=env | {'K567_DIR': str(ctl[1])})
        c.expected.add(1)  # its refusal is what is looked for: not the harness's alarm
        c.procs[1] = d
        try:
            d.wait(timeout=12)
        except subprocess.TimeoutExpired:
            pass
        said = [l.split('Z ', 1)[-1] for l in log.read_text().splitlines()
                if re.search(r'attach failed|start failed|K567PROBE group|refus|lost|identity', l)]
        print(f'== {label}: running {up(1)}', *said[:6], sep='\n  ', flush=True)
        return log

    def variant(label, change, after=None):
        log = start_one(label, change)
        if not up(1):
            return
        if after:
            after()
        traffic(20)
        same = settle([2, 3, 1])
        print('  images installed:', log.read_text().count('import installed'), 'applied:', same or status(1))
        print(' ', rows([2, 3, 1]))
        restart(2, 3)

    def rm(*names):
        def change(md):
            for n in names:
                for path in md.glob(n):
                    path.rename(work / f'aside{tries[0]}.{path.name}')
        return change

    def resync():
        for g in (0, 2):
            print('  resync:', k.mgmt(menv, 'raft-resync', c.ep(1), str(g))[1].strip().splitlines()[-1][:110])
        time.sleep(8)

    def donor(md):
        c.stop(3)
        shutil.copyfile(c.dir.resolve() / 'n3/mdraft/log/raft.log', md / 'log/raft.log')
        restart(3)

    variant('as cut', lambda md: None)
    variant('member 3 raft.log copied over, at once', donor)
    variant('kv and applied.* aside, raft-resync 0 and 2', rm('kv', 'applied.*'), resync)
    variant('metadata emptied, identity kept (kv, applied.*, log aside)', rm('kv', 'applied.*', 'log'))
    variant('metadata emptied, identity kept, then raft-resync', rm('kv', 'applied.*', 'log'), resync)
    variant('whole mdraft aside (identity too), same start command', lambda md: md.rename(work / f'aside{tries[0]}.md'))
    traffic(300)
    variant('member 3 raft.log copied over, after 300 more creates', donor)

    # replacement: member 1 stays refused, a new member 4 takes its votes
    start_one('member 1 stays refused', lambda md: None)
    ctl[4].mkdir()
    c.start(4, join=2, extra_env={'K567_DIR': str(ctl[4])}, quota='256M', args=('--join-with-member-down',))
    time.sleep(8)
    print('== replace member 1 by member 4: status of 4 after joining', status(4))
    for g in (0, 2):
        for i in (2, 3):
            out = k.mgmt(menv, 'raft-change', c.ep(i), str(g), '14')[1].strip()
            print(f'  raft-change group {g} voters 0xe at member {i}:', out.splitlines()[-1][:150])
            if 'status=0' in out or 'rc=0' in out:
                break
    traffic(20)
    same = settle([2, 3, 4])
    print('  applied equal:', same, 'voters at member 4:', {g: hex(v) for g, (_, v) in status(4).items()})
    print(' ', rows([2, 3, 4]))
    restart(3, 4)
    traffic(5)
    print('  member 2 also stopped, members 3 and 4 alone take 5 creates:', settle([3, 4]))
finally:
    c.stop_all()
