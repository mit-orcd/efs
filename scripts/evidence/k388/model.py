#!/usr/bin/env python3
"""K388: exhaustive model of the byte-range write turn. model.py [RULE ...], rules R0 R1 R2 (default all).

A file is cells of one request each. 2 mounts with 2 calls each, and 3 mounts with 1 call each, run every interleaving of
every choice of calls (overwrite, write at or past the end, O_APPEND, truncate; 1 to 3 requests).
K388_DEEP=1 adds 3 mounts where one has 2 calls. A mount's calls are
serial (the kernel inode lock). A request is applied when no other mount's hold conflicts; the mount holds [start, end)
of what it wrote since its last release. It releases between its calls when asked (the probe), and by itself when its
next request is not contiguous. Checked: no state with work left and nothing enabled; every final file equals running
the calls one at a time in some order that keeps "returned before it started".

Conflict of request at r by mount m with another mount's hold h:
  R0  h.start <= r < h.end, or an append while h reaches the end (the Dec 14 page)
  R1  R0, or the request raises the size while h reaches the end
  R2  R0, or h holds an append's bytes and r >= h.start (that hold is open-ended)
An append call places each request at the size then (EFS reserves per request). ftruncate() waits for every hold.
"""
import itertools, os, sys

INIT = 2  # initial size in cells
CALLS = ([('write', off, n) for off in (0, 1, 2, 3) for n in (1, 2, 3)] + [('append', None, n) for n in (1, 2, 3)]
         + [('trunc', n, 1) for n in (0, 1)])


def apply(data, call, cid, i, off):
    """One request on a tuple of cells."""
    if call[0] == 'trunc':
        return (data + ((0, 0),) * call[1])[:call[1]]
    d = data + ((0, 0),) * (off + 1 - len(data))
    return d[:off] + ((cid, i),) + d[off + 1:]


def serial(calls, order):
    data = ((9, 9),) * INIT
    for cid in order:
        call = calls[cid]
        for i in range(call[2]):
            data = apply(data, call, cid, i, len(data) if call[0] == 'append' else (call[1] or 0) + i)
    return data


def explore(prog, rule):
    """prog: per mount a tuple of calls. None if clean, else a description."""
    calls = {(m, k): c for m, cs in enumerate(prog) for k, c in enumerate(cs)}
    ids = {key: n + 1 for n, key in enumerate(calls)}
    byid = {ids[k]: v for k, v in calls.items()}
    legal = {}  # precedence -> set of serial results
    seen = set()
    # state: data, per mount (call, request, submitted), holds (start, end, app) or None, precedence pairs
    stack = [(((9, 9),) * INIT, tuple((0, 0, False) for _ in prog), tuple(None for _ in prog), frozenset(), ())]
    while stack:
        state = stack.pop()
        if state[:4] in seen:
            continue
        seen.add(state[:4])
        data, pos, holds, before, trace = state
        size = len(data)
        moved = False
        blocked_by = set()
        for m, (k, i, sub) in enumerate(pos):
            if k >= len(prog[m]):
                continue
            call = prog[m][k]
            kind = call[0]
            r = size if kind == 'append' else (call[1] + i if kind == 'write' else None)
            if not sub:  # submit the first request: the mount takes its kernel lock and judges contiguity
                h = holds[m]
                if h and (kind == 'trunc' or (kind == 'write' and r != h[1])):
                    h = None
                done = [ids[(o, j)] for o, (ko, _, _) in enumerate(pos) for j in range(ko)]
                stack.append((data, pos[:m] + ((k, i, True),) + pos[m + 1:], holds[:m] + (h,) + holds[m + 1:],
                              before | {(d, ids[(m, k)]) for d in done}, trace + ((m, 'submit', call),)))
                moved = True
                continue
            conflicts = []
            for o, h in enumerate(holds):
                if o == m or not h:
                    continue
                s, e, app = h
                if kind == 'trunc':
                    bad = True
                else:
                    bad = s <= r < e or (kind == 'append' and e >= size)
                    if rule == 'R1':
                        bad = bad or (r + 1 > size and e >= size)
                    if rule == 'R2':
                        bad = bad or (app and r >= s)
                if bad:
                    conflicts.append(o)
            if conflicts:
                blocked_by.update(conflicts)
                continue
            new = apply(data, call, ids[(m, k)], i, r)
            h = holds[m]
            if kind == 'trunc':
                h = None
            else:
                h = (min(h[0], r), max(h[1], r + 1), h[2] or kind == 'append') if h else (r, r + 1, kind == 'append')
            step = (k + 1, 0, False) if i + 1 == call[2] else (k, i + 1, True)
            stack.append((new, pos[:m] + (step,) + pos[m + 1:], holds[:m] + (h,) + holds[m + 1:], before,
                          trace + ((m, 'req', call, i, r),)))
            moved = True
        for o, h in enumerate(holds):  # release, only with no call in progress: the probe when someone waits,
            if h and not pos[o][2]:  # and at any time (close, unmount), which must be safe but is not owed
                stack.append((data, pos, holds[:o] + (None,) + holds[o + 1:], before, trace + ((o, 'release'),)))
                moved = moved or o in blocked_by
        if not moved:
            if any(k < len(prog[m]) for m, (k, _, _) in enumerate(pos)):
                return f'DEADLOCK prog={prog} trace={trace}'
            if before not in legal:
                legal[before] = {serial(byid, p) for p in itertools.permutations(byid)
                                 if all(p.index(a) < p.index(b) for a, b in before)}
            if data not in legal[before]:
                return f'NOT SERIAL prog={prog} trace={trace} final={data}'
    return None


def main():
    rules = sys.argv[1:] or ['R0', 'R1', 'R2']
    one = [(c,) for c in CALLS]
    two = [(a, b) for a in CALLS for b in CALLS]
    for rule in rules:
        n = bad = dead = 0
        first = {}
        progs = itertools.chain(itertools.combinations_with_replacement(two, 2),
                                itertools.combinations_with_replacement(one, 3),
                                ((a, b, c) for a in two for b, c in itertools.combinations_with_replacement(one, 2))
                                if os.environ.get('K388_DEEP') else ())
        for prog in progs:
            n += 1
            why = explore(prog, rule)
            if why:
                key = why.split()[0]
                first.setdefault(key, why)
                dead += key == 'DEADLOCK'
                bad += key == 'NOT'
        print(f'{rule}: {n} programs, not serial in {bad}, deadlock in {dead}', flush=True)
        for why in first.values():
            print('  first:', why, flush=True)


if __name__ == '__main__':
    main()
