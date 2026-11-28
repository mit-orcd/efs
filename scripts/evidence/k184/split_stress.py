#!/usr/bin/env python3
"""K184 load shape: many directories that spread while creates run, on two mounts of a 3-member cluster.
Run from the tree under test: run.py split_stress.py unique|contended. Env: K184_DIRS (40), K184_FILES (160).
unique: 8 writers (4 per mount) create FILES distinct names per directory. contended: the same names are offered to a
writer on each mount with O_CREAT|O_EXCL, so each name must succeed exactly once. The load stops at the first create
that fails with anything but EEXIST (on a blocked mount each further one takes 30 s). Prints one K184-RESULT line;
exit 1 if a create failed that way, a name was won twice, or a directory check failed.
K184_OP=mkdir (K189): the same shape with mkdir() instead of O_CREAT|O_EXCL; the directory's st_nlink is checked."""
import collections, errno, os, sys, tempfile, threading
from pathlib import Path

sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k

mode = sys.argv[1]
dirs = int(os.environ.get('K184_DIRS', 40))
files = int(os.environ.get('K184_FILES', 160))
mkdir = os.environ.get('K184_OP') == 'mkdir'
fixture = Path(tempfile.mkdtemp(prefix='efs-k184-load-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='64', EFS_OPID_TRACE='1', EFS_TXN_TRACE_STALE='1')
c = k.Cluster(fixture, 'cluster', (1, 2, 3), env)
count = collections.Counter()
bad = []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    mounts = [k.Mount(c, 1, 'mnt'), k.Mount(c, 2, 'mnt2')]
    k.place_leaders(c, 1, groups=(0,), timeout=15)
    k.place_leaders(c, 2, groups=(2,), timeout=15)
    stop = threading.Event()
    for d in range(dirs):
        if stop.is_set():
            break
        (mounts[0].path / f'd{d}').mkdir()
        results = [[] for _ in range(8)]  # one list per writer: no shared counter to lose a double win in

        def write(w):
            base = mounts[w % 2].path / f'd{d}'
            # contended: writers 2j and 2j+1 (one per mount) walk the same names
            mine = range(w // 2, files, 4) if mode == 'contended' else range(w, files, 8)
            for n in mine:
                if stop.is_set():
                    return
                try:
                    if mkdir:
                        os.mkdir(base / f'f{n}')
                    else:
                        os.close(os.open(base / f'f{n}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
                    results[w].append((f'f{n}', 'ok'))
                except OSError as e:
                    results[w].append((f'f{n}', errno.errorcode.get(e.errno, str(e.errno))))
                    if e.errno != errno.EEXIST:
                        stop.set()

        threads = [threading.Thread(target=write, args=(w,), daemon=True) for w in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(90)
        count.update(rc for r in results for _, rc in list(r))
        count['dirs_done'] += 1
        assert not any(t.is_alive() for t in threads), 'a create did not return within 90 s'
        c.check_alive()
        won = collections.Counter(n for r in results for n, rc in r if rc == 'ok')
        listing = os.listdir(mounts[1].path / f'd{d}')
        twice = [n for n, v in won.items() if v > 1]
        inos = [os.stat(mounts[1].path / f'd{d}' / n).st_ino for n in listing]
        if twice:
            count['name_won_twice'] += len(twice)
        nlink = os.stat(mounts[1].path / f'd{d}').st_nlink
        if mkdir and nlink != 2 + len(set(listing)):
            bad.append(f'd{d}: st_nlink {nlink} with {len(set(listing))} subdirectories')
        if len(listing) != len(set(listing)):
            bad.append(f'd{d}: a name is listed twice')
        if len(inos) != len(set(inos)):
            bad.append(f'd{d}: two names share an inode')
        if set(won) - set(listing):
            bad.append(f'd{d}: created but absent {sorted(set(won) - set(listing))[:5]}')
        count['listed_not_won'] += len(set(listing) - set(won))
    for m in mounts:
        m.close()
    k.assert_replicas_identical(c)
    count['replicas_identical'] = 1
finally:
    c.stop_all()
    logs = ''.join(c.log(i) for i in (1, 2, 3))
    client = ''.join((c.dir / f'{m}.log').read_text(errors='replace') for m in ('mnt', 'mnt2')
                     if (c.dir / f'{m}.log').exists())
    count['client_stale_submit'] = client.count('rc=-14 probe=0')
    count['server_route_sealed'] = logs.count('create-retained route moved')
    count['server_txn_stale_version'] = logs.count('txn-stale-version')
    print('K184-RESULT', mode, 'mkdir' if mkdir else 'create', 'dirs', dirs, 'files', files, dict(count), 'bad', bad[:5], 'fixture', fixture, flush=True)
failed = set(count) & set(errno.errorcode.values()) - {'EEXIST'}
sys.exit(1 if failed or bad or count['name_won_twice'] else 0)
