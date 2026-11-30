#!/usr/bin/env python3
"""classify.py (self-check when run): whose bytes did a wrong read return (K144)?

classify(got, wanted, names, size, payload, recent) compares `got`, the bytes a read of `wanted` returned, with
payload(n, size(n)) of every name in `names`:
  equal   got is that file (a same-size sibling, if it is not `wanted`)
  cut     got is the start of that longer file
  padded  got is that shorter file followed by zeros
  xor     got is the XOR of two files, each padded with zeros (mixed parity)
  blocks  for each 128 KiB block of got that is not the wanted one: the files whose block at 0, 128 KiB or 256 KiB it is
          (a shorter one padded with zeros), or "zeros"
`recent` lists the names the same mount read before, oldest first; each match says how many reads ago it was read last
(1: the one just before), or null. "none" is true when no file explains any of it."""
import hashlib

BLOCK = 128 * 1024
KEY = 32  # bytes that identify a file's block: payloads are SHAKE-256 output


def xor(a, b):
    return (int.from_bytes(a, 'little') ^ int.from_bytes(b, 'little')).to_bytes(len(a), 'little')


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
               blocks=[])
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
    out['none'] = not (out['equal'] or out['cut'] or out['padded'] or out['xor']
                       or any(b['files'] for b in out['blocks']))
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


if __name__ == '__main__':
    _check()
    print('classify.py self-check OK')
