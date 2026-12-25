#!/usr/bin/env python3
"""K563: a leader applies what its two followers committed before its own log fsync; power is then cut.
Three real efsd on loopback, no mount. From a tree with efsd (tests/faults/efsd), efs-mgmt and libefs built:
    cc -shared -fPIC -O2 -pthread -o durable_shim.so durable_shim.c -ldl
    EFS_STORE_ROOT=... EFS_EVIDENCE_PORTS=19100-19199 python3 red.py TREE durable_shim.so [efsd]
Exits 0 while the defect is there: member 1 refuses to start from the synced files and starts from the files as
written. A fix turns the first of these round. NOHOLD=1 is the shim's own control (no log fsync held, same kill and
restore: must start, exit 0)."""
import os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

tree, shim = Path(sys.argv[1]).resolve(), str(Path(sys.argv[2]).resolve())
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402
if len(sys.argv) > 3:
    k.EFSD = Path(sys.argv[3]).resolve()

work = Path(tempfile.mkdtemp(prefix='k563fs-', dir=os.environ['TMPDIR']))
env = dict(os.environ, EFS_TRANSPORT='tcp', LD_PRELOAD=shim)
menv = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', [1, 2, 3], env)
ctl = {i: work / f'ctl{i}' for i in (1, 2, 3)}


def status(i):
    rc, out = k.mgmt(menv, 'raft-status', c.ep(i))
    return {int(g): (int(a), int(b)) for g, a, b in re.findall(r'group (\d+) hosted=1 .*?commit=(\d+) applied=(\d+)', out)}


def create(name, **kw):
    return subprocess.Popen([str(k.MGMT), 'raft-create', c.ep(1), '1', name, str(0o100644)], env=menv,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)


try:
    for i in (1, 2, 3):
        ctl[i].mkdir()
        c.start(i, join=1 if i > 1 else None, extra_env={'K563_DIR': str(ctl[i])}, quota='256M')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    print('leaders', k.place_leaders(c, 1), 'work', work, 'stores', c.dir.resolve(), flush=True)
    for n in range(5):
        out = create(f'before{n}').communicate(timeout=60)[0]
        assert 'status=0' in out, out
    time.sleep(3)
    before = status(1)
    nohold = os.environ.get('NOHOLD') == '1'
    if not nohold:
        (ctl[1] / 'hold').touch()
    p = create('heldentry')
    end = time.monotonic() + 30
    while True:
        now = status(1)
        if any(now[g][1] > before[g][1] for g in now):
            break
        assert time.monotonic() < end, f'applied did not move under the hold: {before} {now}'
        time.sleep(0.1)
    time.sleep(3)
    print(f'member 1 log fsync {"not " if nohold else ""}held: (commit, applied) {before} -> {status(1)}; '
          f'client answered: {p.poll() is not None}')
    print('at the kill: member 2', status(2), 'member 3', status(3))
    argv = c.procs[1].args
    c.stop(1, signal.SIGKILL)
    p.kill()
    p.wait()
    (ctl[1] / 'hold').unlink(missing_ok=True)
    store = Path(argv[[i for i, a in enumerate(argv) if a.endswith('/n1')][-1]])
    written = work / 'n1.written'
    shutil.copytree(store, written, symlinks=True)
    for note in ctl[1].glob('*.path'):
        path = Path(note.read_text())
        if path.exists():
            shutil.copyfile(note.with_suffix('.durable'), path)
            if path.name == 'raft.log':
                shutil.copyfile(path, work / 'raft.log.synced')  # for records.py
            print('cut to synced content:', path.relative_to(path.parents[2]))

    def start(secs):
        log = work / 'start.log'
        with open(log, 'w') as f:
            d = subprocess.Popen(argv, stdout=f, stderr=subprocess.STDOUT, env=env | {'K563_DIR': str(ctl[1])})
        try:
            rc = d.wait(timeout=secs)
        except subprocess.TimeoutExpired:
            return d, None, log.read_text()
        return d, rc, log.read_text()

    d, rc, text = start(60)
    said = [l for l in text.splitlines() if re.search(r'attach failed|start failed|K563PROBE|KV behind|raft-snap', l)]
    print('CUT start: exit', rc, *said, sep='\n  ')
    refused = rc not in (None, 0)
    if d.poll() is None:
        d.kill()
        d.wait()
    store.rename(work / 'n1.cut-start')  # the failing start's store is kept
    shutil.copytree(written, store, symlinks=True)
    d, rc, text = start(15)
    now = status(1)
    print('AS WRITTEN start (control): running', rc is None, '(commit, applied)', now)
    d.kill()
    d.wait()
    ok = (refused != nohold) and rc is None and bool(now)
    print(('CONTROL PASS' if ok else 'CONTROL FAIL') if nohold else ('RED' if ok else 'NOT REPRODUCED'))
    sys.exit(0 if ok else 1)
finally:
    c.stop_all()
