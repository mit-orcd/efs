#!/usr/bin/env python3
"""K549: what is left to a user with two damaged members, tried on a copy of a kept `upgrade.py ... two` cluster.

  two-left.py KEPT_CLUSTER_DIR [mgmt]     mgmt: only what efs-mgmt reads through member 1
  two-left.py KEPT_CLUSTER_DIR     (this tree built with `make all`; EFS_STORE_ROOT set; KEPT_DIR is only read)

Members 2 and 3 hold the hand-made pair, member 1 is sound. Says, and judges nothing: does --rebuild-kv on a damaged
member refuse (all stopped; then with the two others running) and leave that store's files as they were, and can the
files be read through a read-only mount with member 1 alone and with all three running.
"""
import hashlib, os, re, subprocess, sys, tempfile, time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

k.EFSD, k.MGMT, k.FUSE = root / "efsd", root / "efs-mgmt", root / "efs-fuse"
kept = Path(sys.argv[1]).resolve()
work = Path(tempfile.mkdtemp(prefix='efs-k549-left-'))
env = dict(os.environ)
env['EFS_TRANSPORT'] = k.run_transport(env)
c = k.Cluster(work, 'k549u', [1, 2, 3], env)
subprocess.run(['cp', '-a', f'{kept}/.', str(c.dir)], check=True)
for i in (1, 2, 3):     # the copies name these endpoints
    argv = re.findall(r'^==== start \S+ (.*)$', (c.dir / f'n{i}.log').read_text(errors='replace'), re.M)[-1].split()
    ep = argv[argv.index('--listen') + 1] if '--listen' in argv else argv[1]
    c.ports[i] = int(ep.rsplit(':', 1)[1])


def tree(i):
    """sha256 over every file of member i's store (names and bytes)."""
    h, n = hashlib.sha256(), 0
    for f in sorted(p for p in (c.dir / f'n{i}').rglob('*') if p.is_file()):
        h.update(str(f.relative_to(c.dir)).encode() + b'\0' + hashlib.sha256(f.read_bytes()).digest())
        n += 1
    return n, h.hexdigest()[:16]


def start(*members):
    for i in members:
        c.start(i, init=False, quota='4G')
    time.sleep(30)


def stop():
    for i in list(c.procs):
        c.stop(i)


def rebuild(i, label):
    before = tree(i)
    r = subprocess.run([str(k.EFSD), '--rebuild-kv', str(c.dir / f'n{i}')], env=env, capture_output=True, text=True,
                       timeout=900)
    after = tree(i)
    last = [x for x in (r.stdout + r.stderr).splitlines() if 'refused' in x]
    print(f'{label}: --rebuild-kv n{i}: rc={r.returncode}; store files {before} -> {after}: '
          f'{"unchanged" if before == after else "CHANGED"}; said: {[x[-400:] for x in last[-1:]]}', flush=True)


def groups():
    return [' '.join(x.split())[:110] for x in k.mgmt(c.env, 'raft-status', c.ep(1))[1].splitlines() if 'role=' in x]


def read(label, members):
    """Start the members, mount read-only and read everything; four starts, two attaches each."""
    for attempt in range(1, 9):
        if attempt % 2:
            stop()
            start(*members)
        print(f'{label}: member 1 sees {groups()}', flush=True)
        try:
            m = k.Mount(c, 1, f'ro-{label}-{attempt}', options=('-oro',))
            break
        except AssertionError as e:
            why = re.findall(r'Could not .*', str(e))
            print(f'{label}: mount attempt {attempt} refused: {why[-1:] or str(e)[-200:]}', flush=True)
            time.sleep(10)
    else:
        print(f'{label}: no read-only mount in eight attempts over four starts', flush=True)
        return
    p = subprocess.Popen([sys.executable, '-c', '''
import os, sys
ok = bad = marks = 0
errs = set()
for d, _, files in os.walk(sys.argv[1], onerror=lambda e: errs.add('listdir ' + str(e.errno))):
    for f in files:
        try:
            data = open(os.path.join(d, f), 'rb').read()
            ok += 1
            marks += d.endswith('/marks') and data == b'two-' + f[1:].encode()
        except OSError as e:
            bad += 1
            errs.add('read errno %d' % e.errno)
try:
    open(os.path.join(sys.argv[1], 'new'), 'w')
    errs.add('a write was accepted')
except OSError as e:
    print('create: errno', e.errno)
print('files read', ok, 'failed', bad, 'marks with their bytes', marks, 'of 50; errors', sorted(errs))
''', str(m.path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        print(f'{label}: mounted on attempt {attempt}: {" | ".join(p.communicate(timeout=600)[0].split(chr(10))[-3:])}',
              flush=True)
    except subprocess.TimeoutExpired:
        print(f'{label}: reading did not end in 600 s', flush=True)
        p.kill()
        p.wait(60)
    m.close()


def mgmt_reads(label, members):
    """What efs-mgmt reads through member 1: metadata only (it has no command that returns a file's bytes)."""
    stop()
    start(*members)
    print(f'{label}: member 1 sees {groups()}', flush=True)
    for args in (('raft-readdir', c.ep(1), '1'), ('raft-lookup-path', c.ep(1), '/marks/f1'),
                 ('raft-getattr', c.ep(1), '1')):
        try:
            rc, out = k.mgmt(c.env, *args)
        except subprocess.TimeoutExpired:
            rc, out = -1, 'no answer in 60 s'
        print(f'{label}: efs-mgmt {args[0]} {args[2]}: rc={rc} {" | ".join(out.split(chr(10))[:4])[:300]}', flush=True)


try:
    if sys.argv[2:] == ['mgmt']:
        mgmt_reads('member 1 alone', (1,))
        mgmt_reads('all three running', (1, 2, 3))
        sys.exit(0)
    rebuild(2, 'all stopped')
    rebuild(3, 'all stopped')
    start(1, 3)
    rebuild(2, 'members 1 and 3 running')
    stop()
    start(1, 2)
    rebuild(3, 'members 1 and 2 running')
    read('member 1 alone', (1,))
    read('all three running', (1, 2, 3))
    print('DONE two-left', flush=True)
finally:
    c.stop_all()
    print(f'directory kept: {c.dir.resolve()}', file=sys.stderr)
