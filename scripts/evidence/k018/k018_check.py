#!/usr/bin/env python3
"""K018 gate checks, DRAFT (never run). Manifest written by the load, last line per path wins:
    F <path relative to the mount> <length> <sha256>
    D <path relative to the mount>

  k018_check.py verify MOUNT MANIFEST          cold read: length and SHA-256; deleted names are ENOENT
  k018_check.py inventory STORE OUT.json       on a member: every fragment record in its store
  k018_check.py scan MOUNT MANIFEST MGMT EP,EP,EP ID=inv.json...   stores against metadata
"""
import hashlib, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import b_checks as b  # noqa: E402


def manifest(path):
    out = {}
    for line in Path(path).read_text().splitlines():
        f = line.split()
        out[f[1]] = (int(f[2]), f[3]) if f[0] == 'F' else None
    assert any(out.values()) and None in out.values(), 'manifest needs both live and deleted names'
    return out


def verify(mount, man):
    bad = []
    for name, want in sorted(manifest(man).items()):
        path = os.path.join(mount, name)
        if want is None:
            try:
                os.lstat(path)
                bad.append(f'{name}: deleted name still exists')
            except FileNotFoundError:
                pass
            continue
        h, n = hashlib.sha256(), 0
        with open(path, 'rb') as f:
            for block in iter(lambda: f.read(1 << 22), b''):
                h.update(block)
                n += len(block)
        if (n, h.hexdigest()) != want or os.stat(path).st_size != want[0]:
            bad.append(f'{name}: length {n} sha {h.hexdigest()[:16]}, want {want[0]} {want[1][:16]}')
    return bad


def scan(mount, man, mgmt, eps, invs):
    eps = eps.split(',')
    cluster = b.Cluster(mgmt, eps[0])
    members = [1, 2, 3]
    rows_by_file, bad, live = {}, [], set()
    for name, want in manifest(man).items():
        if want is None:
            continue
        ino = os.stat(os.path.join(mount, name)).st_ino
        rows = cluster.chunks(ino, eps)
        rows_by_file[name, ino] = rows
        bad += b.check_rows(name, want[0], rows, members, b.CHUNK)
        for r in rows:
            for gen, _ in ([] if r['packed'] else b.row_objects(r)):
                live.add((ino, r['ci'], gen))
    inv = {int(i): json.loads(Path(p).read_text()) for i, p in (x.split('=', 1) for x in invs)}
    assert sorted(inv) == members, sorted(inv)
    wrong, checked = b.inventory_check(rows_by_file, inv)
    bad += wrong
    # the cluster holds only this load, so a data fragment no live row names was not reclaimed
    for nid, recs in inv.items():
        bad += [f'node {nid}: unreferenced {r["path"]}' for r in recs
                if r['kind'] == 1 and (r['object'], r['ci'], r['gen']) not in live]
    assert checked, 'no fragment was compared'
    print(f'scan: files={len(rows_by_file)} fragments_checked={checked}')
    return bad


if __name__ == '__main__':
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == 'inventory':
        Path(args[1]).write_text(json.dumps(b.store_inventory(args[0])))
        sys.exit(0)
    found = verify(*args) if cmd == 'verify' else scan(*args[:4], args[4:]) if cmd == 'scan' else sys.exit(__doc__)
    print('\n'.join(found[:200]))
    print(f'{cmd}: findings={len(found)}')
    sys.exit(1 if found else 0)
