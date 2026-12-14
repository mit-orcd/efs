#!/usr/bin/env python3
"""K388: exhaustive model of the byte-range write turn. model.py [ARM ...], arms R0 R2 aio aio-keep (default all).

The rule (R2), per mount and file, at most one range [s, e); e is infinite once it holds an append's bytes or after
ftruncate(). A request wants [r, r+1); an append wants everything from one cell below the end, so it waits for any range
that reaches the end, and takes from r on; ftruncate() wants the whole file.
  drop own range: before a truncate; before a write that does not start where the mount's last request ended; before an
  append while the range holds no append; when asked, with no call in progress (the probe); at any time between calls
  (close, unmount). Wait while what is wanted overlaps another mount's range; a mount with no range also waits behind an
  earlier waiter that wants an overlapping one.
R0 is the control: no open-ended append range. aio is the control for FUSE_ASYNC_DIO on: the requests of one call
arrive in any order.
aio-keep is aio without the drop for a request out of place: the control that shows a deadlock is found.
K388_MAXN=2 runs calls of 1 and 2 requests and K388_OFFS=0,1,3 fewer write offsets (the gated test, test_k388_model.py).

A file is cells of one request each. 2 mounts with 2 calls each, and 3 mounts with 1 call each, run every interleaving of
every choice of calls (overwrite, write at or past the end, O_APPEND, truncate; 1 to 3 requests). K388_DEEP=1 adds 3
mounts where one has 2 calls. A mount's calls are serial (the kernel inode lock). Checked: no state with work left and
nothing enabled; every final file equals running the calls one at a time in some order that keeps "returned before it
started".
"""
import itertools, os, sys

INIT = 2  # initial size in cells
INF = 99
NS = range(1, int(os.environ.get('K388_MAXN', '3')) + 1)
OFFS = [int(x) for x in os.environ.get('K388_OFFS', '0,1,2,3').split(',')]
CALLS = ([('write', off, n) for off in OFFS for n in NS] + [('append', None, n) for n in NS]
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

    def cell(call, i, order):  # which request of the call this is, by offset
        return order[i] if order else i

    def want(m, pos, size):  # the request mount m is at: (r, wanted range)
        k, i, order = pos[m]
        call = prog[m][k]
        if call[0] == 'trunc':
            return None, (0, INF)
        r = size if call[0] == 'append' else call[1] + cell(call, i, order)
        return r, ((size - 1, INF) if call[0] == 'append' else (r, r + 1))

    def over(a, b):
        return a[0] < b[1] and b[0] < a[1]

    # state: data, per mount (call, request, order or None), holds (start, end, app) or None, precedence, waiters
    stack = [(((9, 9),) * INIT, tuple((0, 0, None) for _ in prog), tuple(None for _ in prog), frozenset(), (), ())]
    while stack:
        state = stack.pop()
        if state[:5] in seen:
            continue
        seen.add(state[:5])
        data, pos, holds, before, queue, trace = state
        size = len(data)
        moved = False
        blocked_by = set()
        for m, (k, i, order) in enumerate(pos):
            if k >= len(prog[m]):
                continue
            call = prog[m][k]
            kind = call[0]
            if order is None:  # the call starts: the kernel inode lock is taken
                done = [ids[(o, j)] for o, (ko, _, _) in enumerate(pos) for j in range(ko)]
                orders = itertools.permutations(range(call[2])) if rule.startswith('aio') and kind == 'write' else [()]
                for order in orders:
                    stack.append((data, pos[:m] + ((k, 0, order),) + pos[m + 1:], holds,
                                  before | {(d, ids[(m, k)]) for d in done}, queue, trace + ((m, 'call', call, order),)))
                moved = True
                continue
            r, w = want(m, pos, size)
            h = holds[m]
            last = None if not h else h[1] if h[1] != INF else h[2]  # where the mount's last request ended
            if h and (kind == 'trunc' or (kind == 'write' and r != last and rule != 'aio-keep') or (kind == 'append' and not h[2])):
                stack.append((data, pos, holds[:m] + (None,) + holds[m + 1:], before, queue, trace + ((m, 'drop'),)))
                moved = True
                continue
            conflicts = [o for o, g in enumerate(holds) if o != m and g and over(w, g)]
            behind = not h and any(over(w, want(o, pos, size)[1])
                                   for o in (queue[:queue.index(m)] if m in queue else queue))
            if conflicts or behind:
                blocked_by.update(conflicts)
                if m not in queue:
                    stack.append((data, pos, holds, before, queue + (m,), trace + ((m, 'wait', call),)))
                    moved = True
                continue
            new = apply(data, call, ids[(m, k)], cell(call, i, order), r)
            if kind == 'trunc':
                h = (0, INF, 0)
            elif kind == 'append' and rule != 'R0':
                h = (min(h[0], r) if h else r, INF, r + 1)  # third field: where the appended bytes end
            elif h and h[1] == INF:
                h = (min(h[0], r), INF, r + 1)
            else:
                app = int(kind == 'append' or bool(h and h[2]))  # R0: the range holds append bytes, and stays closed
                h = (min(h[0], r), max(h[1], r + 1), app) if h else (r, r + 1, app)
            step = (k + 1, 0, None) if i + 1 == call[2] else (k, i + 1, order)
            stack.append((new, pos[:m] + (step,) + pos[m + 1:], holds[:m] + (h,) + holds[m + 1:], before,
                          tuple(o for o in queue if o != m), trace + ((m, 'req', call, r),)))
            moved = True
        for o, h in enumerate(holds):  # release, only with no call in progress: the probe when someone waits,
            if h and pos[o][2] is None:  # and at any time (close, unmount), which must be safe but is not owed
                stack.append((data, pos, holds[:o] + (None,) + holds[o + 1:], before, queue, trace + ((o, 'release'),)))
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
    rules = sys.argv[1:] or ['R0', 'R2', 'aio', 'aio-keep']
    status = 0
    one = [(c,) for c in CALLS]
    two = [(a, b) for a in CALLS for b in CALLS]
    for rule in rules:
        n = bad = dead = 0
        first = {}
        progs = itertools.chain(itertools.combinations_with_replacement(two, 2),
                                itertools.combinations_with_replacement(one, 3),
                                ((a, b, c) for a in two for b, c in itertools.combinations_with_replacement(one, 2))
                                if os.environ.get('K388_DEEP') else ())
        if rule.startswith('aio'):  # one call each is enough to show what any-order arrival does
            progs = itertools.combinations_with_replacement(one, 2)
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
        status |= (rule == 'R2') == bool(bad or dead)  # the rule is clean and the controls are not
    return status


if __name__ == '__main__':
    sys.exit(main())
