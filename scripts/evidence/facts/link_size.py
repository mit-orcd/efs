#!/usr/bin/env python3
"""link_size.py [--rounds 20] [--cells NAME,...] [--lengths 4096,1048576,8388608]

Does stat() or read() after link() report less than write()/fsync() acknowledged? 3 members, mounts a (member 1),
b (member 2), c (member 3), no fault. Each round: file f with a 128 KiB base, fsync(); then a pwrite() of LEN behind
it and link(f, g), both on mount a unless said; sizes and bytes through both names on a, b and c.
  synced        pwrite, fsync, link
  dirty         pwrite, link (not flushed), stat; then fsync
  grown         pwrite and fsync on mount b (a has the older size cached), link on a
  stale-synced  as synced, but g existed: a created it and b unlinked it, so a's own table still names g
  stale-dirty   as dirty, with that name
  stale-grown   as grown, with that name
  stale-ren     as stale-dirty, b renaming g away in place of the unlink
  stale-seen    as stale-dirty, but b created g and a only stat()ed it before b unlinked it
After a round with a short file, b ftruncate()s it up to `want` and c reads (`extended`): bytes or zeros.
`want` is 128 KiB + LEN. Counted per cell: rounds in which any stat() size or read() length was below it (or the bytes
differ) before fsync() (`early`, mount a only: stat() on the writing mount must show its own write()) and after every
fsync() returned (`late`, all mounts).
Prints one `FACTS link {json}` line per round with a finding (and round 0) and one `FACTS link-cell` line per cell.
"""
import argparse, collections, hashlib, json, os, time

import lib

ap = argparse.ArgumentParser()
ap.add_argument('--rounds', type=int, default=20)
ap.add_argument('--cells', default='synced,dirty,grown,stale-synced,stale-dirty,stale-grown,stale-ren,stale-seen')
ap.add_argument('--lengths', default='4096,1048576,8388608')
a = ap.parse_args()
BASE = lib.CHUNK


def look(path, want):
    """(stat size, read length, bytes equal want's prefix of that length) or errno names"""
    st, rc, _ = lib.call(os.stat, path)
    if rc != 'OK':
        return dict(stat=rc)
    fd, rc, _ = lib.call(os.open, path, os.O_RDONLY)
    if rc != 'OK':
        return dict(stat=st.st_size, open=rc)
    got = bytearray()
    try:
        while True:
            b = os.pread(fd, lib.MIB, len(got))
            if not b:
                break
            got += b
        fsize = os.fstat(fd).st_size
    except OSError as e:
        return dict(stat=st.st_size, read=lib.err(e), read_len=len(got))
    finally:
        os.close(fd)
    return dict(stat=st.st_size, fstat=fsize, read_len=len(got), same=bytes(got) == want[:len(got)])


def short(v, n):
    return v.get('stat') != n or v.get('read_len') != n or v.get('same') is not True


with lib.cluster('link') as (work, c, m):
    A, B, C = (m[x].path for x in 'abc')
    for cell in a.cells.split(','):
        for length in map(int, a.lengths.split(',')):
            total = collections.Counter()
            for r in range(a.rounds):
                name = '%s-%d-%d' % (cell, length, r)
                f, g = A / (name + '.f'), A / (name + '.g')
                want = hashlib.shake_256(name.encode()).digest(BASE + length)
                n = len(want)
                fd = os.open(f, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
                os.pwrite(fd, want[:BASE], 0)
                os.fsync(fd)
                rec = dict(cell=cell, length=length, round=r, want=n)
                if cell.startswith('stale'):
                    os.close(os.open((B / g.name) if cell == 'stale-seen' else g, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                                     0o644))
                    os.stat(g)
                    if cell == 'stale-ren':
                        os.rename(B / g.name, B / (g.name + '.away'))
                    else:
                        os.unlink(B / g.name)
                    end = time.monotonic() + 20
                    while os.path.lexists(g):   # until a's kernel asks again
                        assert time.monotonic() < end, 'a still sees the removed name'
                        time.sleep(0.05)
                if cell.endswith('grown'):
                    bfd = os.open(B / f.name, os.O_WRONLY)
                    os.pwrite(bfd, want[BASE:], BASE)
                    rec['b_fsync'] = lib.call(os.fsync, bfd)[1]
                    os.close(bfd)
                else:
                    rec['pwrite'] = lib.call(os.pwrite, fd, want[BASE:], BASE)[:2]
                    if cell.endswith('synced'):
                        rec['fsync1'] = lib.call(os.fsync, fd)[1]
                rec['link'] = lib.call(os.link, f, g)[1]
                names = [f.name] + ([g.name] if rec['link'] == 'OK' else [])
                # the writing mount, before the (last) fsync()
                rec['early'] = {x: look(A / x, want) for x in names}
                rec['fsync'] = lib.call(os.fsync, fd)[1]
                rec['late'] = {'%s:%s' % (mn, x[-1]): look(m[mn].path / x, want) for mn in 'abc' for x in names}
                rec['close'] = lib.call(os.close, fd)[1]
                rec['closed'] = {'%s:%s' % (mn, x[-1]): look(m[mn].path / x, want) for mn in 'abc' for x in names}
                early = any(short(v, n) for v in rec['early'].values())
                late = any(short(v, n) for v in rec['late'].values())
                closed = any(short(v, n) for v in rec['closed'].values())
                total.update(rounds=1, early_short=early, late_short=late, closed_short=closed)
                if closed:
                    efd = os.open(B / f.name, os.O_WRONLY)
                    rec['extend'] = lib.call(os.ftruncate, efd, n)[1]
                    os.close(efd)
                    rec['extended'] = look(C / f.name, want)
                    tail = rec['extended']
                    total['extended_bytes_back' if tail.get('same') else 'extended_not_the_written_bytes'] += 1
                total['link_' + rec['link']] += 1
                total['fsync_' + rec['fsync']] += 1
                if early or late or closed or r == 0:
                    print('FACTS link ' + json.dumps(rec), flush=True)
            print('FACTS link-cell ' + json.dumps(dict(cell=cell, length=length, **total)), flush=True)
