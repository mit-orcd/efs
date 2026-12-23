#!/usr/bin/env python3
"""K492: which metadata rows stay after files are removed or renamed over. Row counts per kind, not speed.

Three members on one host (TCP, fault build), one mount on member 1, store under EFS_STORE_ROOT.
  plain     N files of 4 KiB created and unlinked in a LOCAL directory, then N renames over an existing name
  hashed    the same with every directory HASHED (EFS_FAULT_DIR_SPREAD_MIN=4)
  snapshot  member 3 is stopped before N files are created and unlinked, the retained log is shrunk
            (EFS_FAULT_SNAP_BYTES), and member 3 is continued: its counts then come from the snapshot
  unmount   N files created and unlinked, then counted again after the unmount and after a clean restart of the
            members (which rows belong to the live mount)
Counts are `efs-mgmt kvdigest` per member, both groups summed, taken when two samples 5 s apart agree.
The bytes of a version row are its key plus the 8-byte version (src/meta/txn.c resolve).

Usage (from a built tree; make all tests/faults/efsd):
  EFS_STORE_ROOT=<run> TMPDIR=<run>/tmp EFS_MOUNT_ROOT=<mount root> python3 scripts/evidence/k492/rows.py plain [N]
"""
import collections, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

layout = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 2000
assert layout in ('plain', 'hashed', 'snapshot', 'unmount')
work = Path(tempfile.mkdtemp(prefix='efs-k492-', dir=os.environ.get('TMPDIR')))
env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_TEST_')}
env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
if layout == 'hashed':
    env['EFS_FAULT_DIR_SPREAD_MIN'] = '4'
if layout == 'snapshot':
    env['EFS_FAULT_SNAP_BYTES'] = str(1 << 20)
ids = [1, 2, 3]
c = k.Cluster(work, 'c', ids, env)


def sample(members):
    out = {}
    for i in members:
        total = collections.Counter()
        for g in (0, 2):
            for kind, (n, _) in k.kv_digest(c, i, g)['kinds'].items():
                total[kind] += n
        out[i] = dict(sorted(total.items()))
    return out


def settled(label, members=ids):
    last = None
    for _ in range(60):
        time.sleep(5)
        now = sample(members)
        if now == last:
            break
        last = now
    else:
        print(f'{label}: NOT SETTLED after 300 s', flush=True)
    for i in members:
        print(f'COUNT {layout} {label} member={i} ' + ' '.join(f'kind{a}={b}' for a, b in now[i].items()), flush=True)


def key_bytes(kind):
    """Key lengths of one row kind on member 1 (value lengths are fixed by the source)."""
    sizes = collections.Counter()
    for g in (0, 2):
        after = ''
        while True:
            d = k.kv_digest(c, 1, g, kind, after)
            for keyhex, _ in d['listed']:
                sizes[len(keyhex) // 2] += 1
            if not d['listed'] or not d['more']:
                break
            after = d['listed'][-1][0]
    for klen, n in sorted(sizes.items()):
        print(f'KEY {layout} kind={kind} key_bytes={klen} rows={n}', flush=True)


def version_row_bytes():
    sizes = collections.Counter()
    for g in (0, 2):
        after = ''
        while True:
            d = k.kv_digest(c, 1, g, 7, after)
            for keyhex, _ in d['listed']:
                key = bytes.fromhex(keyhex)
                sizes[(key[3], len(key))] += 1
            if not d['listed'] or not d['more']:
                break
            after = d['listed'][-1][0]
    for (kind, klen), n in sorted(sizes.items()):
        print(f'VERROW {layout} of_kind={kind} key_bytes={klen} value_bytes=8 row_bytes={klen + 8} rows={n}', flush=True)


m = None
ok = False
try:
    c.start(1, quota='8G')
    for i in ids[1:]:
        c.start(i, join=1, quota='8G')
    c.wait_voters(ids, lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'm')
    d = m.path / 'd'
    d.mkdir()
    body = b'x' * 4096

    def create(prefix):
        for n in range(N):
            (d / f'{prefix}{n:05d}').write_bytes(body)

    def unlink(prefix):
        for n in range(N):
            (d / f'{prefix}{n:05d}').unlink()

    settled('before')
    if layout == 'snapshot':
        os.kill(c.procs[3].pid, signal.SIGSTOP)
        create('f')
        unlink('f')
        # further load until both leaders have cut their log well past member 3
        for r in range(4):
            create(f'g{r}-')
            unlink(f'g{r}-')
        settled('before-restore', [1, 2])
        os.kill(c.procs[3].pid, signal.SIGCONT)
        end = time.time() + 600
        while c.log(3).count('INSTALLED') < 2 and time.time() < end:
            time.sleep(2)
        print(f'INSTALLED lines on member 3: {c.log(3).count("INSTALLED")}', flush=True)
        for line in c.log(3).splitlines():
            if 'INSTALLED' in line:
                print(line[:200], flush=True)
        settled('after-restore')
        for i in ids:
            for g in (0, 2):
                print(f'GROUP member={i} group={g} kind7={k.kv_digest(c, i, g)["kinds"].get(7, (0,))[0]}', flush=True)
    elif layout == 'unmount':
        create('f')
        unlink('f')
        settled('after-unlinks')
        subprocess.run(['fusermount3', '-u', str(m.path)], check=True)
        m = None
        settled('after-unmount')
        for i in reversed(ids):
            c.stop(i)
        for i in ids:
            c.restart(i, quota='8G')
        c.wait_voters(ids, lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        settled('after-restart')
    else:
        create('f')
        settled('after-creates')
        unlink('f')
        settled('after-unlinks')
        create('a')
        create('b')
        for n in range(N):
            os.rename(d / f'a{n:05d}', d / f'b{n:05d}')
        settled('after-renames')
    version_row_bytes()
    key_bytes(67)
    key_bytes(69)
    ok = True
finally:
    if m is not None:
        subprocess.run(['fusermount3', '-u', str(m.path)], check=False)
    c.stop_all()
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print(f'kept {work}', flush=True)
