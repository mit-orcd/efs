#!/usr/bin/env python3
"""classify.py [N.json]: whose bytes did a wrong read return (K144)? Without an argument it runs its self-check;
with the N.json of an e3_capture.py hit it classifies the N.got beside it against every name r1..r5/w0..w2-00000..02999
of tests/test_e3_catchup.py.

classify(got, wanted, names, size, payload, recent) compares `got`, the bytes a read of `wanted` returned, with
payload(n, size(n)) of every name in `names`:
  equal   got is that file (a same-size sibling, if it is not `wanted`)
  cut     got is the start of that longer file
  padded  got is that shorter file followed by zeros
  xor     got is the XOR of two files, each padded with zeros (mixed parity)
  blocks  for each 128 KiB block of got that is not the wanted one: the files whose block at 0, 128 KiB or 256 KiB it is
          (a shorter one padded with zeros), or "zeros"
  spans   for each of the first four places where got departs from the wanted file: how far it then equals a stretch of
          another file (found anywhere in it by its first 32 bytes), and whether the rest of got is the wanted file's.
          The parity fragment (D1 XOR D2) of every 128 KiB chunk of the wanted file and of the names read before is
          searched too (part "P", `at` counted in the fragment); for a file up to 64 KiB it equals the file.
`recent` lists the names the same mount read before, oldest first; each match says how many reads ago it was read last
(1: the one just before), or null. "none" is true when no file explains any of it."""
import hashlib, json, sys

BLOCK = 128 * 1024
HALF = BLOCK // 2
KEY = 32  # bytes that identify a file's block: payloads are SHAKE-256 output


def xor(a, b):
    return (int.from_bytes(a, 'little') ^ int.from_bytes(b, 'little')).to_bytes(len(a), 'little')


def same(a, b):
    """length of the common start of a and b"""
    n = min(len(a), len(b))
    x = int.from_bytes(a[:n], 'little') ^ int.from_bytes(b[:n], 'little')
    return n if not x else ((x & -x).bit_length() - 1) // 8


def parity(p, chunk):
    """D1 XOR D2 of chunk `chunk` of file content p, both padded with zeros to HALF; empty past the end"""
    c = p[chunk * BLOCK:(chunk + 1) * BLOCK]
    return xor(c[:HALF].ljust(HALF, b'\0'), c[HALF:].ljust(HALF, b'\0')) if c else b''


def classify(got, wanted, names, size, payload, recent=()):
    names = list(dict.fromkeys(names))
    index = {}  # first KEY bytes of a block -> [(name, offset)]
    for n in names:
        p = payload(n, size(n))
        for off in range(0, len(p), BLOCK):
            index.setdefault(p[off:off + KEY], []).append((n, off))

    def ago(n):
        return next((i for i, r in enumerate(reversed(recent), 1) if r == n), None)

    def hit(n, **more):
        return dict(name=n, size=size(n), read_before=ago(n), **more)

    out = dict(wanted=wanted, got_len=len(got), names_compared=len(names), equal=[], cut=[], padded=[], xor=[],
               blocks=[], spans=[])
    want = payload(wanted, size(wanted))

    def starts(head, at):
        """files whose block at offset `at` (None: any) may start with `head`; a file shorter than KEY never occurs"""
        return [(n, o) for n, o in index.get(head, []) if at is None or o == at]

    for n, _ in starts(got[:KEY], 0):
        p = payload(n, size(n))
        if got == p:
            out['equal'].append(hit(n))
        elif len(p) > len(got) and p.startswith(got):
            out['cut'].append(hit(n))
        elif len(p) < len(got) and got == p + bytes(len(got) - len(p)):
            out['padded'].append(hit(n))
    for off in range(0, len(got), BLOCK):
        g = got[off:off + BLOCK]
        if g == want[off:off + BLOCK]:
            continue
        found = []
        for n, o in starts(g[:KEY], None):
            src = payload(n, size(n))[o:o + len(g)]
            if g == src + bytes(len(g) - len(src)):
                found.append(hit(n, at=o))
        out['blocks'].append(dict(offset=off, zeros=g == bytes(len(g)), files=found))
    head = got[:KEY]
    if len(head) == KEY:
        seen = set()
        for a in names:
            other = xor(head, payload(a, KEY))
            for b, _ in starts(other, 0):
                if a == b or (b, a) in seen:
                    continue
                pa, pb = (payload(x, size(x))[:len(got)] for x in (a, b))
                if got == xor(pa + bytes(len(got) - len(pa)), pb + bytes(len(got) - len(pb))):
                    seen.add((a, b))
                    out['xor'].append([hit(a), hit(b)])
    i = 0
    while len(out['spans']) < 4:
        a = i + same(got[i:], want[i:])
        if a >= len(got):
            break
        head, found, length = got[a:a + KEY], [], 0
        for n in names if len(head) == KEY else ():
            p = payload(n, size(n))
            at = p.find(head)
            if at >= 0 and n != wanted:
                found.append(hit(n, at=at))
                length = max(length, same(got[a:], p[at:]))
        for n in dict.fromkeys([*recent, wanted]) if len(head) == KEY else ():
            p = payload(n, size(n))
            for c in range(0, (len(p) + BLOCK - 1) // BLOCK):
                if len(p) - c * BLOCK <= HALF:
                    continue  # that parity is the file's own bytes and zeros: found above
                q = parity(p, c)
                at = q.find(head)
                if at >= 0:
                    found.append(hit(n, at=at, part='P', chunk=c))
                    length = max(length, same(got[a:], q[at:]))
        end = a + length
        out['spans'].append(dict(offset=a, length=length, files=found,
                                 rest_is_wanted=bool(length) and got[end:] == want[end:len(got)]))
        if length and got[end:] == want[end:len(got)]:
            break
        i = a + max(length, 4096)
    out['none'] = not (out['equal'] or out['cut'] or out['padded'] or out['xor']
                       or any(b['files'] for b in out['blocks'] + out['spans']))
    return out


def _check():
    def payload(n, s):
        return hashlib.shake_256(n.encode()).digest(s)
    sizes = {'a': 50000, 'b': 50000, 'long': 300000, 'short': 1000}
    names = list(sizes)

    def run(got, wanted='a', recent=()):
        return classify(got, wanted, names, sizes.get, payload, recent)

    def names_of(rows):
        return [r['name'] for r in rows]
    r = run(payload('b', 50000), recent=['b', 'short'])
    assert names_of(r['equal']) == ['b'] and r['equal'][0]['read_before'] == 2 and not r['none']
    assert names_of(run(payload('long', 50000))['cut']) == ['long']
    assert names_of(run(payload('short', 1000) + bytes(49000))['padded']) == ['short']
    r = run(xor(payload('b', 50000), payload('short', 1000) + bytes(49000)))
    assert [sorted(names_of(p)) for p in r['xor']] == [['b', 'short']]
    r = run(payload('long', 300000)[BLOCK:BLOCK + 50000])
    assert r['blocks'][0]['files'][0]['name'] == 'long' and r['blocks'][0]['files'][0]['at'] == BLOCK
    r = run(payload('long', BLOCK) + payload('a', 300000)[BLOCK:], wanted='long')
    assert [b['offset'] for b in r['blocks']] == [BLOCK, 2 * BLOCK] and r['none']
    assert run(b'\x01' * 50000)['none'] and run(bytes(50000))['blocks'][0]['zeros']
    r = run(payload('b', 2896) + payload('a', 50000)[2896:], recent=['b'])
    span = r['spans'][0]
    assert (span['offset'], span['length'], span['rest_is_wanted'], names_of(span['files'])) == (0, 2896, True, ['b'])
    assert span['files'][0]['read_before'] == 1 and not r['blocks'][0]['files'] and not r['none']
    r = run(payload('a', 8000) + payload('long', 9000)[100:600] + payload('a', 50000)[8500:])
    assert (r['spans'][0]['offset'], r['spans'][0]['length'], r['spans'][0]['files'][0]['at']) == (8000, 500, 100)
    q = parity(payload('long', 300000), 1)
    r = run(q[:3000] + payload('a', 50000)[3000:], recent=['long'])
    first = r['spans'][0]
    assert (first['length'], first['rest_is_wanted'], first['files'][0]['part'], first['files'][0]['chunk']) == (3000, True, 'P', 1)
    assert not r['none']


def _hit(path):
    hit = json.load(open(path))
    names = ['r%d/w%d-%05d' % (r, w, n) for r in range(1, 6) for w in range(3) for n in range(3000)]
    return classify(open(path[:-len('json')] + 'got', 'rb').read(), hit['name'], names,
                    lambda n: 4096 + (sum(n.encode()) * 7919) % (300 * 1024),  # sz() of tests/test_e3_catchup.py
                    lambda n, s: hashlib.shake_256(n.encode()).digest(s),       # payload() of tests/k33_daemons.py
                    hit.get('recent_reads', ()))


if __name__ == '__main__':
    if len(sys.argv) > 1:
        print(json.dumps(_hit(sys.argv[1])))
    else:
        _check()
        print('classify.py self-check OK')
