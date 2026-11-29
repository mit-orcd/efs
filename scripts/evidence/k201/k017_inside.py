#!/usr/bin/env python3
"""K190/K201: for each K017 read that returned the new length with zeros inside, did a REPORT carrying those chunks
come back rejected for some of them while others of the file were taken?

Usage: k017_inside.py <K017 work dir> ... <path of w125_concurrent.py>. The run needs EFS_DCACHE_TRACE=1 in the
runner's environment. The writer logs, per record of a REPORT answered STALE, `stale-class committed=<the server's
object> ours=<mine> done=<0|1>`; the `report` and `report-irec` lines show only the records of the round that
succeeded, so they cannot say what an earlier, partly applied round carried.
Per saved read: `partial` = before the read the writer logged done=0 for a chunk inside the zeros and done=1 for a
chunk of the same file outside them (the server took some of one rewrite's records and refused others), with the
seconds until the first zero chunk was applied. `rejected-only` and `no-reject-line` are the other outcomes.
"""
import calendar, importlib.util, json, re, sys, time
from pathlib import Path

CS = 128 * 1024


def stamp(line):
    return calendar.timegm(time.strptime(line[:19], '%Y-%m-%dT%H:%M:%S')) + float('0.' + line[20:23])


def judge(events, zeros, read):
    """events: (time, chunk, 'rejected' | 'taken' | 'applied') of one file around one read."""
    rejected = [t for t, ci, what in events if what == 'rejected' and ci in zeros and t <= read]
    taken = any(what == 'taken' and ci not in zeros for _, ci, what in events)
    after = sorted(round(t - read, 3) for t, ci, what in events if what == 'applied' and ci in zeros and t >= read - 0.002)
    verdict = 'partial' if rejected and taken else 'rejected-only' if rejected else 'no-reject-line'
    return verdict, after[0] if after else None


def main(works, w125):
    spec = importlib.util.spec_from_file_location('w125_model', w125)
    w = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w)
    total = {}
    for work in map(Path, works):
        stopped = [x.split('\t') for x in (work / 'out' / 'a.stopped').read_text().splitlines()]
        saved = []
        for meta in sorted((work / 'out').glob('mismatch-*/*/meta.json')):
            d = json.loads(meta.read_text())
            got = (meta.parent / d['name']).read_bytes()
            mods = [a for a in stopped if a[0] == d['name'] and float(a[4]) <= d['read_time']]
            if not mods:
                continue
            k, began = int(mods[-1][1]), float(mods[-1][4])  # the modification in flight, or the last before the read
            vk = w.contents(d['name'], k)
            if len(got) != len(vk) or got == vk:
                continue
            zeros = [at for at in range(0, len(got), CS) if not any(got[at:at + CS]) and any(vk[at:at + CS])]
            if zeros:
                saved.append((d, k, began, len(got), [at // CS for at in zeros]))
        if not saved:
            continue
        inos = {str(d['ino']) for d, _, _, _, _ in saved}
        lines = {}
        with open(next(work.glob('*/a.log')), errors='replace') as log:
            for line in log:
                m = re.search(r'Z dcache ino=(\d+) ci=(\d+) stale-class .*done=([01])', line)
                what = ('taken' if m[3] == '1' else 'rejected') if m else 'applied'
                m = m or re.search(r'Z report ino=(\d+) ci=(\d+) only=\d+ sync=\d+ rc=0$', line.rstrip())
                if m and m[1] in inos:
                    lines.setdefault(m[1], []).append((stamp(line), int(m[2]), what))
        for d, k, began, size, chunks in saved:
            events = [e for e in lines.get(str(d['ino']), []) if began - 0.002 <= e[0] <= d['read_time'] + 8]
            verdict, after = judge(events, set(chunks), d['read_time'])
            total[verdict] = total.get(verdict, 0) + 1
            print(f'READ {work.name} {d["name"]} v{k} ino={d["ino"]} len={size} zero_chunks={chunks[0]}-{chunks[-1]}'
                  f'({len(chunks)}) read=+{d["read_time"] - began:.3f}s applied_after_read=+{after}s {verdict}')
    print('TOTAL', json.dumps(total))


if __name__ == '__main__':
    # the one rule that can be wrong without a run noticing
    assert judge([(1, 0, 'rejected'), (1, 8, 'taken'), (4, 0, 'applied')], {0}, 2) == ('partial', 2)
    assert judge([(3, 0, 'rejected'), (3, 8, 'taken')], {0}, 2) == ('no-reject-line', None)
    assert judge([(1, 0, 'rejected')], {0}, 2) == ('rejected-only', None)
    main(sys.argv[1:-1], sys.argv[-1])
