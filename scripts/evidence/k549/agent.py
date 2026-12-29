#!/usr/bin/env python3
"""K549 on separate hosts: one per server host, in its own screen; runs the daemon commands remote.py leaves in the
shared home (the hosts cannot ssh to each other).

  agent.py CMDDIR LOCAL     CMDDIR: this host's command directory (shared). LOCAL: the run's directory on a data slot.

A command's cluster directory (shared: logs only) is mapped to LOCAL/<its name>, where the stores are. The daemon's
output goes to a local file and is appended to the shared log as it grows. It signals only processes it started.
"""
import json, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path

cmds, local = Path(sys.argv[1]), Path(sys.argv[2])
assert local.is_dir() and re.match(r'/data1/\d\d/', str(local)) and os.path.ismount(local.parent), f'not on a data slot: {local}'
procs, seen = {}, set()   # id -> [Popen, local log, offset, shared log, cluster dir shared, mapped, store arg]


def mapped(argv, shared):
    out = [a.replace(shared, str(local / Path(shared).parent.name)) for a in argv]
    store = [a for a in out if a.startswith(f'{local}/')]
    assert store and not any(shared in a for a in out), f'a store outside {local}: {argv}'
    Path(store[0]).mkdir(parents=True, exist_ok=True)
    return out, store[0]


def put(path, text):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(text)
    tmp.rename(path)


def copy_log(x):
    with open(x[1], 'rb') as f:
        f.seek(x[2])
        data = f.read()
    if data:
        with open(x[3], 'ab') as f:
            f.write(data)
        x[2] += len(data)


print('agent up', os.uname().nodename, local, flush=True)
while True:
    for f in sorted(cmds.glob('*.cmd')):
        if f.name in seen:
            continue
        seen.add(f.name)
        c = json.loads(f.read_text())
        ident, op = f.stem, c['op']
        env = dict(os.environ, **c.get('env', {}))
        if op == 'quit':
            for x in procs.values():
                if x[0].poll() is None:
                    x[0].terminate()
                    x[0].wait(60)
            sys.exit(0)
        elif op == 'run':
            argv, _ = mapped(c['argv'], c['shared'])
            r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=300)
            put(cmds / f'{ident}.rc', json.dumps([r.returncode, r.stdout, r.stderr]))
        elif op == 'start':
            argv, store = mapped(c['argv'], c['shared'])
            out = f'{store}.out'
            with open(out, 'ab') as log:
                offset = log.tell()
                p = subprocess.Popen(argv, env=env, stdout=log, stderr=subprocess.STDOUT)
            shared_store = [a for a in c['argv'] if a.startswith(c['shared'])][0]
            procs[ident] = [p, out, offset, c['log'], store, shared_store]
        elif op == 'signal':
            x = procs.get(c['of'])
            if x and x[0].poll() is None:
                x[0].send_signal(c['sig'])
        elif op == 'frags':     # fragment files of one inode under this member's drive
            data = local / Path(c['shared']).parent.name / c['node'] / 'data'
            put(cmds / f'{ident}.rc', json.dumps(sum(c['part'] in str(p) for p in data.rglob('*') if p.is_file())))
    for ident, x in list(procs.items()):
        rc = x[0].poll()
        copy_log(x)
        if rc is not None:
            exit_file = Path(x[4]) / 'log' / 'efsd.exit'
            if exit_file.exists():
                (Path(x[5]) / 'log').mkdir(exist_ok=True)
                shutil.copyfile(exit_file, Path(x[5]) / 'log' / 'efsd.exit')
            put(cmds / f'{ident}.rc', json.dumps(rc))
            del procs[ident]
    time.sleep(0.2)
