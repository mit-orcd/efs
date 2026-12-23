#!/usr/bin/env python3
"""K20 (W42, B5) on distinct hosts, TCP or RDMA: capacity is the 3-of-N bound at 3 to 8 members, and a full member makes no silent debt.

Phase `grow` (3 members with --quota 1G, one more joins at a time up to the members given, 3..8): after each size the driver
scripts/b_checks.py runs on the mount's host (B1-B5, all must PASS) and this cell checks independently: `efs-mgmt status` reports the
same usable capacity on every member and it equals the 3-of-N bound over the members' capacities (b_checks.capacity_logical); statfs()
on the mount returns f_blocks*f_frsize == capacity//512*512 (df equals status); with equal 1 GiB quotas the capacity is 2 GiB at three
and +715,827,882 B (2/3 GiB, floor, +-2) per addition.
Phase `full` (members 1-3, member 3 with --quota 16M, then member 4 joins): write() of 1 MiB files returns the full count until one
write() returns -1 ENOSPC (never a two-fragment success), the same write again is ENOSPC, status shows usable free 0 and
`Degraded chunks: 0`, the client log has no `degraded for rebuild`, df free is 0 and total equals status; after member 4 joins capacity
grows and free > 0, eight more 1 MiB writes return the full count, `Degraded chunks: 0`, node 3's `used` bytes do not change (nothing
was placed on the full member), no degraded acknowledgement; every file reads exact through a fresh mount.
Linux/xfs: write() on a full filesystem returns ENOSPC, statfs() f_bavail 0; never EIO or a short count presented as success.
Usage: distinct_hosts.py --phase grow|full --ssh PROG --src DIR --bin DIR --run NAME --out NEW_DIR --member HOST=IP (x3..8) --client HOST
   [--transport tcp|rdma --rdma-dev HCA]
"""
import errno, json, re, sys, time
from pathlib import Path
here = Path(__file__).resolve()
sys.path.insert(0, str(here.parents[1] / 'cells_lib'))
sys.path.insert(0, str(here.parents[2]))
from supervised import Supervised as RC
from rc import argparser  # noqa: E402
import b_checks  # noqa: E402

p = argparser(__doc__)
p.add_argument('--phase', choices=('grow', 'full'), required=True)
a = p.parse_args()
n_all = len(a.member)
assert 21000 <= a.port <= 21999 and (3 <= n_all <= 8 if a.phase == 'grow' else n_all >= 4)
c = RC(a)
c.quota = '1G'
G = 1 << 30
files, step_log = {}, {}


def st():
    return b_checks.parse_status(c.status())


def caps_ok(n, what):
    """status on every running member identical and equal to the 3-of-N bound; df on the mount equal to status."""
    views = [b_checks.parse_status(c.status(i)) for i in sorted(c.alive)]
    assert len(views) == n and all(len(v['members']) == n for v in views), f'{what}: members {[len(v["members"]) for v in views]}'
    want = b_checks.capacity_logical(b_checks.member_caps(views[0]['members'][k])[0] for k in sorted(views[0]['members']))
    for v in views:
        assert v['usable']['capacity'] == want, f'{what}: usable capacity {v["usable"]} != 3-of-N bound {want}'
    end = time.monotonic() + 30
    while True:
        df = c.py(c.client, f's = os.statvfs("{c.mnt_dir}")\nprint(json.dumps(dict(total=s.f_blocks * s.f_frsize, free=s.f_bavail * s.f_frsize)))')
        if df['total'] == want // 512 * 512 or time.monotonic() > end:
            break
        time.sleep(1)
    assert df['total'] == want // 512 * 512, f'{what}: df total {df["total"]} != status capacity {want}'
    return want, df


def write(name, size=1 << 20):
    """[write() count, errno of the first failing call (0 if none), 'open'|'write'|'fsync'|'']: write and fsync errnos are told apart."""
    code = (f'call = "open"\ntry:\n    fd = os.open("{c.mnt_dir}/{name}", os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o644)\n    b = payload("{name}", {size})\n'
            '    call = "write"; n = os.write(fd, b)\n    call = "fsync"; os.fsync(fd); call = "close"; os.close(fd); print(json.dumps([n, 0, ""]))\n'
            'except OSError as e:\n    print(json.dumps([-1, e.errno, call]))')
    r = c.py(c.client, code)
    print(name, r, flush=True)
    if r[1] == 0:
        assert r[0] == size, f'{name}: short write {r[0]} of {size}'
        files[name] = size
    return r


def dfnow():
    return c.py(c.client, f's = os.statvfs("{c.mnt_dir}")\nprint(json.dumps(dict(total=s.f_blocks * s.f_frsize, free=s.f_bavail * s.f_frsize)))')


def placements(name):
    """Node ids of every stripe of a file from raft-getchunks (b_checks.parse_getchunks), via the first running member."""
    ino = c.py(c.client, f'print(os.stat("{c.mnt_dir}/{name}").st_ino)')
    via = min(c.alive)
    out = c.sh(c.client, f'EFS_MGMT_CHUNKS=1000 {a.bin}/efs-mgmt raft-getchunks {c.eps[via]} {ino} 0 2>&1', 60, check=False)[1]
    st_, rows = b_checks.parse_getchunks(out)
    assert st_ == 0 and rows, f'{name}: raft-getchunks {out[-400:]}'
    stripes = [nodes for r in rows for _, nodes in b_checks.row_objects(r)]
    assert stripes, f'{name}: raft-getchunks lists no stripe for the file: {out[-400:]}'
    return stripes


try:
    if a.phase == 'grow':
        c.form(3)
        c.mount(0, 'mnt')
        prev, covered = None, []
        for n in range(3, n_all + 1):
            if n > 3:
                c.start(n - 1, c.eps[1])
                c.wait_status(f'Cluster state: OK ({n} up, 0 down)', timeout=180)
            out = c.sh(c.client, f'cd {c.logs} && python3 {a.src}/scripts/b_checks.py --keep --mount {c.mnt_dir} --seed {c.eps[1]} --mgmt {a.bin}/efs-mgmt '
                       f'--out {c.logs}/b-{n}.json --pack-wait 90 --expect-members {n} >{c.logs}/b-{n}.out 2>&1; echo rc=$?; cat {c.logs}/b-{n}.json', 900)
            rc = int(re.match(r'rc=(\d+)', out).group(1))
            res = json.loads(out[out.index('{'):])
            bad = {k: v.get('verdict') for k, v in res['items'].items() if v.get('verdict') != 'PASS'}
            assert rc == 0 and res['verdict'] == 'PASS' and not bad and set(res['items']) >= {'B1', 'B2', 'B3', 'B4', 'B5'}, f'{n} members: b_checks rc={rc} {bad} {res.get("notrun")}'
            want, df = caps_ok(n, f'{n} members')
            if prev is not None:
                assert abs(want - prev - 715827882) <= 2, f'{n} members: capacity grew by {want - prev}'
            prev = want
            step_log[f'{n} members'] = f'b_checks B1-B5 PASS, capacity {want} on every member, df total {df["total"]}'
            covered.append(n)
        # the 3-to-8 range is owed for every size this run did not reach (Codex 591: 3-5 alone is not the acceptance range)
        c.result['covered_members'] = covered
        c.result['owed_members'] = [n for n in range(3, 9) if n not in covered]
    else:
        for i in range(3):
            c.start(i, c.eps[0] if i else None, quota='16M' if i == 2 else None)
        c.wait_status('Cluster state: OK (3 up, 0 down)', timeout=120)
        c.mount(0, 'mnt')
        s0 = st()
        assert s0['usable']['capacity'] == 2 * (16 << 20), s0['usable']
        d0 = dfnow()
        assert d0['total'] == s0['usable']['capacity'] // 512 * 512 and d0['free'] > 0, (d0, s0['usable'])   # before: df == status, room left
        k, err = 0, None
        while k < 200:
            r = write(f'fill-{k}')
            if r[1]:
                err = r
                break
            k += 1
        assert err is not None, f'{k} MiB written on a 16 MiB member without ENOSPC'
        assert err[1] == errno.ENOSPC and err[2] in ('write', 'fsync'), f'{k} files, then {err[2]}() returned -1 errno {err[1]}, want ENOSPC from write() or fsync()'
        again = write('again')
        assert again[1] == errno.ENOSPC and again[2] in ('write', 'fsync'), f'the same write after ENOSPC returned {again}, want -1 ENOSPC'
        c.until('status shows free 0 and no degraded chunks', lambda: (lambda s, t: s['usable']['free'] == 0 and re.search(r'^Degraded chunks: 0 ', t, re.M))(st(), c.status()), 60)
        clog = lambda: c.sh(c.client, f'cat {c.logs}/fuse-mnt.log')
        assert 'degraded for rebuild' not in clog(), 'a full member caused a degraded acknowledgement'
        df = c.py(c.client, f's = os.statvfs("{c.mnt_dir}")\nprint(json.dumps(dict(total=s.f_blocks * s.f_frsize, free=s.f_bavail * s.f_frsize)))')
        s1 = st()
        assert df['free'] == 0 and df['total'] == s1['usable']['capacity'] // 512 * 512, (df, s1['usable'])
        print("full", df, s1["usable"], flush=True)
        used3 = s1['members'][3]['used']
        step_log['full at three'] = f'{k} MiB written (df==status before and after), then {err[2]}() ENOSPC twice, free 0, df == status, no degraded acknowledgement'
        c.start(3, c.eps[1])
        c.wait_status('Cluster state: OK (4 up, 0 down)', timeout=180)
        c.until('capacity grew and free > 0', lambda: (lambda s: s['usable']['capacity'] > 2 * (16 << 20) and s['usable']['free'] > 0)(st()), 90)
        df = c.py(c.client, f's = os.statvfs("{c.mnt_dir}")\nprint(json.dumps(dict(total=s.f_blocks * s.f_frsize, free=s.f_bavail * s.f_frsize)))')
        assert df['total'] == st()['usable']['capacity'] // 512 * 512, df
        for j in range(8):
            r = write(f'after-{j}')
            assert r == [1 << 20, 0, ''], f'after-{j}: write() returned {r} with member 3 full and member 4 joined'
        assert 'degraded for rebuild' not in clog(), 'degraded acknowledgement with a full member at four'
        for j in range(8):
            for nodes in placements(f'after-{j}'):
                assert len(set(nodes)) == 3 and 3 not in nodes and set(nodes) <= {1, 2, 4}, f'after-{j}: stripe on nodes {nodes}; want three distinct of 1,2,4 and none on full node 3'
        s2 = st()
        print("after join", df, s2["usable"], used3, s2["members"][3]["used"], flush=True)
        assert re.search(r'^Degraded chunks: 0 ', c.status(), re.M), c.status()
        assert s2['members'][3]['used'] == used3, f'node 3 used {used3} -> {s2["members"][3]["used"]}: data was placed on the full member'
        assert s2['members'][4]['used'] > 0, 'nothing reached member 4'
        keep = c.mnt_dir
        d = c.mount(2, f'v{int(time.time())}')
        bad = c.py(c.client, f'bad = []\nfor n, s in {json.dumps(files)}.items():\n    try:\n        g = open("{d}/" + n, "rb").read()\n'
                   f'    except OSError as e:\n        bad.append([n, e.errno]); continue\n    if g != payload(n, s): bad.append([n, "bytes", len(g)])\nprint(json.dumps(bad))')
        assert not bad, f'fresh mount: {bad[:5]}'
        assert c.unmount() == 0
        c.mnt_dir, c.mounted = keep, True
        step_log['four members'] = f'8 MiB written with member 3 full, every stripe on three distinct of nodes 1,2,4 (raft-getchunks), none on node 3 (used unchanged), Degraded chunks 0, {len(files)} files exact'
except BaseException as exc:
    c.why.append(f'{type(exc).__name__}: {exc}')
c.result['steps'] = step_log
sys.exit(c.close())
