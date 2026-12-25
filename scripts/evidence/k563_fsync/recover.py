#!/usr/bin/env python3
"""K563: ways to bring back the refused member without a new tool, on copies of this run's own cut store.
EFS_STORE_ROOT=... python3 recover.py TREE durable_shim.so PROBE_EFSD [cut]   (cut: the Raft log is cut before the hold)
Members 2 and 3 run throughout."""
import os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

tree, shim = Path(sys.argv[1]).resolve(), str(Path(sys.argv[2]).resolve())
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402
k.EFSD = Path(sys.argv[3]).resolve()
CUT = 'cut' in sys.argv[4:]

work = Path(tempfile.mkdtemp(prefix='k563rec-', dir=os.environ['TMPDIR']))
env = dict(os.environ, EFS_TRANSPORT='tcp', LD_PRELOAD=shim, **({'EFS_FAULT_SNAP_BYTES': '4096'} if CUT else {}))
menv = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', [1, 2, 3], env)
ctl = {i: work / f'ctl{i}' for i in (1, 2, 3)}


def mgmt(op, *a):
    return k.mgmt(menv, f'raft-{op}', c.ep(1), *map(str, a))[1]


def status():
    return {int(g): (int(a), int(b)) for g, a, b in
            re.findall(r'group (\d+) hosted=1 .*?commit=(\d+) applied=(\d+)', mgmt('status'))}


def create(name):
    return subprocess.Popen([str(k.MGMT), 'raft-create', c.ep(1), '1', name, str(0o100644)], env=menv,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def answers(inos):
    """how many of inos member 1 itself answers with status 0 (a redirect does not count)"""
    got = [re.search(r'status=(\d+)', mgmt('getattr', i)) for i in inos]
    seen = {}
    for m in got:
        seen[m[1] if m else 'none'] = seen.get(m[1] if m else 'none', 0) + 1
    return f'getattr status counts at member 1: {seen} of {len(inos)}'


try:
    for i in (1, 2, 3):
        ctl[i].mkdir()
        c.start(i, join=1 if i > 1 else None, extra_env={'K563_DIR': str(ctl[i])}, quota='256M')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    print('leaders', k.place_leaders(c, 1), 'log cut wanted', CUT, 'work', work, flush=True)
    inos = []
    for n in range(120 if CUT else 10):
        out = create(f'before{n}').communicate(timeout=60)[0]
        inos.append(int(re.search(r'ino=(\d+)', out)[1]))
    time.sleep(4)
    inos = inos[:10]
    print('before the cut,', answers(inos))
    before = status()
    (ctl[1] / 'hold').touch()
    p = create('heldentry')
    while not any(status()[g][1] > before[g][1] for g in before):
        time.sleep(0.1)
    time.sleep(3)
    argv = c.procs[1].args
    c.stop(1, signal.SIGKILL)
    p.kill()
    p.wait()
    (ctl[1] / 'hold').unlink()
    store = Path(argv[-1] if argv[-1].endswith('/n1') else [a for a in argv if a.endswith('/n1')][-1])
    for note in ctl[1].glob('*.path'):
        path = Path(note.read_text())
        if path.exists():
            shutil.copyfile(note.with_suffix('.durable'), path)
    cut = work / 'n1.cut'
    shutil.copytree(store, cut, symlinks=True)
    tries = [0]

    def variant(label, change, then=None):
        tries[0] += 1
        if store.exists():
            store.rename(work / f'n1.try{tries[0]}.before')
        shutil.copytree(cut, store, symlinks=True)
        change(store / 'mdraft')
        log = work / f'try{tries[0]}.log'
        with open(log, 'w') as f:
            d = subprocess.Popen(argv, stdout=f, stderr=subprocess.STDOUT, env=env | {'K563_DIR': str(ctl[1])})
        try:
            d.wait(timeout=12)
        except subprocess.TimeoutExpired:
            pass
        said = [l.split('Z ', 1)[-1] for l in log.read_text().splitlines()
                if re.search(r'attach failed|K563PROBE group|KV behind|raft-snap|halted', l)]
        print(f'== {label}: running {d.poll() is None}', *said[:12], sep='\n  ')
        if d.poll() is None:
            print('  applied', status(), '\n ', answers(inos))
            time.sleep(15)  # after that first read: has the member caught up, and by what
            print('  15 s later: applied', status(), 'images installed:',
                  log.read_text().count('import installed'), '\n ', answers(inos))
            if then:
                then(log)
            d.kill()
            d.wait()

    def rm(*names):
        def change(md):
            for n in names:
                for path in md.glob(n):
                    path.rename(work / f'aside{tries[0]}.{path.name}')
        return change

    def resync(log):
        print('  resync:', *[mgmt('resync', g).strip().splitlines()[-1] for g in (0, 2)])
        time.sleep(12)
        print('  applied', status(), '\n ', answers(inos))
        print(*['  ' + l.split('Z ', 1)[-1] for l in log.read_text().splitlines()
                if re.search(r'import installed|resync: installed', l)][:4], sep='\n')

    def donor(md):
        c.stop(3)
        shutil.copyfile(c.dir.resolve() / 'n3/mdraft/log/raft.log', md / 'log/raft.log')
        c.restart(3, extra_env={'K563_DIR': str(ctl[3])}, quota='256M')
        time.sleep(3)

    print('layout of the cut store:', sorted(str(p.relative_to(cut)) for p in cut.glob('*'))[:8],
          sorted(str(p.relative_to(cut / 'mdraft')) for p in (cut / 'mdraft').rglob('*'))[:12])
    variant('as cut', lambda md: None)
    variant('applied.* aside', rm('applied.*'))
    variant('member 3 raft.log copied over', donor)
    variant('kv and applied.* aside', rm('kv', 'applied.*'), resync)
    variant('kv, applied.* and log aside (identity kept)', rm('kv', 'applied.*', 'log'))
finally:
    c.stop_all()
