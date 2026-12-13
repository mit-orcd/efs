#!/usr/bin/env python3
"""K018 gate checks. The manifest is k018_load.py's (I intent, F file, D deleted; last line per name wins).

  k018_check.py verify MOUNT MANIFEST [FOLDS.json]   cold read: length and SHA-256; deleted names are ENOENT; no
                                                    other name under k018/; every folded file read and named
  k018_check.py selfcheck MOUNT MANIFEST OUTDIR      verify must report one altered hash and one removed name
  k018_check.py replay LOGDIR MANIFEST               k018_conc.py's per-writer logs into a manifest
  k018_check.py scanself OUTDIR ROWS.txt ID=FRAGS.txt ...   scan must report one dropped fragment, one altered
                                                    checksum and one unnamed file, and nothing else
  k018_check.py inos MOUNT MANIFEST                  inode numbers of the live files
  k018_check.py scan ROWS.txt ID=FRAGS.txt ...       k018_rows output: every fragment metadata names is on the member
                                                    it is placed on with the right length and sum, and every file in
                                                    a store is named (run it only with reclaim's queue empty)
"""
import hashlib, json, os, random, sys
from pathlib import Path

FRAGMENT = 64 * 1024   # a 128 KiB chunk object in two data fragments and parity


def content(key, length):
    """The bytes a k018_conc.py write with this key holds."""
    return random.Random(key).randbytes(length)


def replay(logdir, out):
    files, doubt = {}, set()
    for log in sorted(Path(logdir).glob('*.ops')):   # creates sort before changes; shared regions never overlap
        pending = None
        for text in log.read_text().splitlines():
            if text.startswith('I '):
                pending = text[2:].split()
                continue
            op, name, *a = pending
            pending = None
            if op == 'N':
                files[name] = bytearray()
            elif op == 'D':
                files[name] = None
            elif op == 'T':
                n = int(a[0])
                del files[name][n:]
                files[name].extend(bytes(n - len(files[name])))
            else:
                off, n = int(a[0]), int(a[1])
                if len(files[name]) < off:
                    files[name].extend(bytes(off - len(files[name])))
                files[name][off:off + n] = content(a[2], n)
        if pending:
            doubt.add(pending[1])
    lines = [f'I {n} - -' if n in doubt else f'D {n}' if d is None else f'F {n} {len(d)} {hashlib.sha256(d).hexdigest()}'
             for n, d in sorted(files.items())]
    Path(out).write_text('\n'.join(lines) + '\n')
    live = [d for d in files.values() if d is not None]
    print(f'replay: live={len(live)} live_bytes={sum(map(len, live))} deleted={len(files) - len(live)} doubt={len(doubt)}')


def manifest(path):
    out = {}
    for text in Path(path).read_text().splitlines():
        f = text.split()
        out[f[1]] = None if f[0] == 'D' else (f[0], f[2], f[3])
    return out


def verify(mount, man, folds=None):
    bad, entries, live = [], manifest(man), 0
    for name, want in sorted(entries.items()):
        path = os.path.join(mount, name)
        if want is None:
            try:
                os.lstat(path)
                bad.append(f'{name}: deleted name still exists')
            except FileNotFoundError:
                pass
            continue
        if want[0] != 'F':
            bad.append(f'{name}: in doubt, the run stopped inside its last operation')
            continue
        try:
            data = Path(path).read_bytes()
            size = os.stat(path).st_size
        except OSError as e:
            bad.append(f'{name}: errno={e.errno} {e.strerror}')
            continue
        live += 1
        sha = hashlib.sha256(data).hexdigest()
        if (len(data), sha) != (int(want[1]), want[2]) or size != int(want[1]):
            bad.append(f'{name}: length {len(data)} stat {size} sha {sha[:16]}, want {want[1]} {want[2][:16]}')
    top = os.path.join(mount, 'k018')
    names = sorted(os.path.relpath(os.path.join(d, n), mount) for d, _, fs in os.walk(top) for n in fs)
    bad += [f'{n}: not in the manifest' for n in names if n not in entries]
    deleted = sum(v is None for v in entries.values())
    if not live or not deleted:
        bad.append(f'manifest has live={live} deleted={deleted}; both are needed')
    if folds:
        for f in json.loads(Path(folds).read_text()):
            read = entries.get(f['name'])
            if not read:
                bad.append(f'{f["name"]}: folded file is not among the files read')
            else:
                print(f'folded chunk read cold: {f["name"]} ino={f["ino"]} ci={f["ci"]} folds={f["folds"]}')
    print(f'verify: live={live} deleted={deleted}')
    return bad


def selfcheck(mount, man, outdir):
    entries = manifest(man)
    live = sorted(n for n, v in entries.items() if v and v[0] == 'F')
    flipped, removed = live[0], live[1]
    lines = [t for t in Path(man).read_text().splitlines() if t.split()[1] != removed]
    _, size, sha = entries[flipped]
    lines.append(f'F {flipped} {size} {sha[:-2]}{int(sha[-2:], 16) ^ 1:02x}')
    mutated = Path(outdir) / 'manifest.mutated'
    mutated.write_text('\n'.join(lines) + '\n')
    found = verify(mount, mutated)
    want = [f'{flipped}: length', f'{removed}: not in the manifest']
    for w in want:
        print(f'selfcheck: {w!r} reported={any(f.startswith(w) for f in found)}')
    return [] if len(found) == 2 and all(any(f.startswith(w) for f in found) for w in want) else ['selfcheck'] + found


def scan(rows, frags, used=None):
    bad, named, segments, objects = [], {}, {}, 0
    for text in Path(rows).read_text().splitlines():
        f = text.split()
        if f[0] == 'obj':
            kind, obj, ci, gen = 1, int(f[1]), int(f[2]), int(f[4])
            length, nodes, sums = FRAGMENT, f[6:9], f[9:12]
            objects += 1
        else:                                    # packed INO CI SEGMENT GEN GEOMETRY N0 N1 N2 SUM0 SUM1 SUM2
            kind, obj, ci, gen = 2, int(f[3]), 0, int(f[4])
            length, nodes, sums = int(f[5]) // 2, f[6:9], f[9:12]
            segments.setdefault((obj, gen), [int(f[5]), 0])[1] += 1
        for fi in range(3):
            want = (int(nodes[fi]), sums[fi], length)
            if named.setdefault((kind, obj, ci, gen, fi), want) != want:
                bad.append(f'metadata names kind={kind} {obj}/{ci}/{gen}/{fi} two ways')
    found, per_node = {}, {}
    for spec in frags:
        node, path = spec.split('=', 1)
        for text in Path(path).read_text().splitlines():
            f = text.split(' ', 9 if text.startswith('frag ') else 1)
            if f[0] == 'bad':
                bad.append(f'node {node}: not a fragment record: {f[1]}')
                continue
            kind, obj, ci, gen, fi, plen = (int(x) for x in f[1:7])
            key = (kind, obj, ci, gen, fi)
            want = named.get(key)
            if not want or want[0] != int(node):
                bad.append(f'node {node}: unnamed or misplaced fragment {f[9]}')
                continue
            if plen != want[2] or f[7] != want[1] or f[8] != 'ok':
                bad.append(f'node {node}: wrong fragment length={plen} record_sum={f[7]} metadata_sum={want[1]} '
                           f'payload={f[8]} {f[9]}')
            found[key] = True
            per_node[node, kind] = per_node.get((node, kind), 0) + 1
    bad += [f'missing: kind={k[0]} object={k[1]} ci={k[2]} gen={k[3]} fragment={k[4]} on node {v[0]}'
            for k, v in sorted(named.items()) if k not in found]
    print(f'scan: named_fragments={len(named)} present={len(found)} members={len(frags)} objects={objects} '
          f'segments={len(segments)} per_node_kind={ {f"{n}/{k}": v for (n, k), v in sorted(per_node.items())} }')
    if segments:
        print('packed segments read back cold, segment/gen:files ' +
              ' '.join(f'{s}/{g}:{v[1]}' for (s, g), v in sorted(segments.items())))
    if not named or len(frags) != 3:
        bad.append('nothing compared')
    if used is not None:    # 128 KiB per chunk object, the geometry of each live segment
        want = objects * 131072 + sum(v[0] for v in segments.values())
        ratio = int(used) / want
        print(f'used: {used} bytes over the empty cluster, metadata names {want}, ratio {ratio:.3f}')
        if not 0.98 <= ratio <= 1.02:
            bad.append(f'used space ratio {ratio:.3f}')
    return bad


def scanself(outdir, rows, *specs):
    node, path = specs[0].split('=', 1)
    lines = [t for t in Path(path).read_text().splitlines() if t.startswith('frag ')]
    altered = lines[1].split(' ', 9)
    altered[7] = altered[7][:-1] + ('0' if altered[7][-1] != '0' else '1')
    extra = lines[2].split(' ', 9)
    extra[4], extra[9] = str(int(extra[4]) + 1), extra[9] + '.unnamed'
    mutated = Path(outdir) / 'frags.mutated'
    mutated.write_text('\n'.join([' '.join(altered)] + lines[2:] + [' '.join(extra)]) + '\n')
    found = scan(rows, [f'{node}={mutated}'] + list(specs[1:]))
    want = ['missing:', 'wrong fragment', 'unnamed or misplaced']
    for w in want:
        print(f'scanself: {w!r} reported={sum(w in f for f in found)}')
    return [] if len(found) == 3 and all(any(w in f for f in found) for w in want) else ['scanself'] + found


def segments_in(frags):
    """Segment fragments a store listing holds."""
    return {tuple(t.split()[1:6]) for t in Path(frags).read_text().splitlines() if t.startswith('frag 2 ')}


if __name__ == '__main__':
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 2 else (None, [])
    if cmd == 'replay':
        replay(*args)
        sys.exit(0)
    if cmd == 'reclaimed':                       # OLD_FRAGS NEW_FRAGS: segment fragments gone from one store
        old, new = map(segments_in, args)
        print(f'segment fragments: after packing {len(old)}, at the end {len(new)}, gone {len(old - new)}')
        sys.exit(0 if old - new else 1)
    if cmd == 'inos':
        for name, want in sorted(manifest(args[1]).items()):
            if want:
                print(os.stat(os.path.join(args[0], name)).st_ino)
        sys.exit(0)
    if cmd == 'verify':
        out = verify(*args)
    elif cmd == 'selfcheck':
        out = selfcheck(*args)
    elif cmd == 'scanself':
        out = scanself(*args)
    elif cmd == 'scan':
        used = args.pop()[5:] if args[-1].startswith('used=') else None
        out = scan(args[0], args[1:], used)
    else:
        sys.exit(__doc__)
    print('\n'.join(out[:200]))
    print(f'{cmd}: findings={len(out)}')
    sys.exit(1 if out else 0)
