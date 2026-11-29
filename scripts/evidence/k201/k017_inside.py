#!/usr/bin/env python3
"""K190: for each K017 read that returned the new length with zeros inside, did the size it saw cover a range that was
not published yet, or was the range published and the rows missing for another reason?

Usage: k017_inside.py <K017 work dir> ... <path of w125_concurrent.py>. The run needs EFS_DCACHE_TRACE=1 in the
runner's environment. A chunk is applied from the writer's first `report ... rc=0` line for it, or its first
`stale-class ... done=1` (the server took that record of a round it answered STALE).
Verdict per saved read:
  applied-before-read     every zero chunk was applied before the read: the size was right, the rows were missing for
                          another reason (the reader's side)
  unpublished, ...        a zero chunk was applied only after the read: the size covered an unpublished range.
                          With the `report-round` lines of round_trace.py, who sent that size:
      claimed-without-record  a REPORT claimed past an unapplied chunk and did not carry its record (rule a2 broken)
      record-refused          the claiming REPORTs carried the record and the server refused it (`done=0`)
      record-unanswered       they carried it and no refusal is logged before the read (applied in parts, or lost)
      no-claim-seen           no `report-round` line carries such a size (or the build has no such lines)
  undecided, ...          the last zero chunk's apply was logged within 50 ms after the read, and no earlier send had
                          claimed past it without its record
"""
import calendar, importlib.util, json, re, sys, time
from pathlib import Path

CS = 128 * 1024


def stamp(line):
    return calendar.timegm(time.strptime(line[:19], '%Y-%m-%dT%H:%M:%S')) + float('0.' + line[20:23])


def judge(events, rounds, zeros, read):
    """events: (time, chunk, 'rejected' | 'taken' | 'applied') of one file's rewrite. rounds: (time, size, chunks) of
    its sends. Returns (verdict, seconds from the read to the last zero chunk's first apply, or None)."""
    first = {}
    for t, ci, what in events:
        if what != 'rejected' and ci in zeros:
            first[ci] = min(t, first.get(ci, t))
    late = {ci for ci in zeros if ci not in first or first[ci] > read}
    if not late:
        return 'applied-before-read', None
    after = round(max(first[ci] for ci in late) - read, 3) if late <= set(first) else None
    claims = [(t, size, chunks) for t, size, chunks in rounds if t <= read and size > min(late) * CS]
    bare = any(ci * CS < size and ci not in chunks for _, size, chunks in claims for ci in late)
    # The client logs a reply after the server applied, so 50 ms decides nothing about when the rows appeared. A send
    # already answered before the read that claimed past a chunk it did not carry is the rule broken either way.
    if not bare and after is not None and after <= 0.05:
        return 'undecided, applied-within-50ms', after
    if not claims:
        how = 'no-claim-seen'
    elif bare:
        how = 'claimed-without-record'
    elif any(what == 'rejected' and ci in late and t <= read for t, ci, what in events):
        how = 'record-refused'
    else:
        how = 'record-unanswered'
    return 'unpublished, ' + how, after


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
        lines, sends, answers = {}, {}, {}
        with open(next(work.glob('*/a.log')), errors='replace') as log:
            for line in log:
                m = re.search(r'Z dcache ino=(\d+) ci=(\d+) stale-class .*done=([01])', line)
                what = ('taken' if m[3] == '1' else 'rejected') if m else 'applied'
                m = m or re.search(r'Z report ino=(\d+) ci=(\d+) only=\d+ sync=\d+ rc=0$', line.rstrip())
                if m and m[1] in inos:
                    lines.setdefault(m[1], []).append((stamp(line), int(m[2]), what))
                m = re.search(r'Z report-round ino=(\d+) size=(\d+) rc=(-?\d+) ci=([\d,]*)', line)
                if m and m[1] in inos:
                    sends.setdefault(m[1], []).append((stamp(line), int(m[2]), {int(x) for x in m[4].split(',') if x}))
                    answers.setdefault(m[1], []).append((stamp(line), int(m[2]), int(m[3])))
        for d, k, began, size, chunks in saved:
            events = [e for e in lines.get(str(d['ino']), []) if began - 0.002 <= e[0] <= d['read_time'] + 8]
            rounds = [r for r in sends.get(str(d['ino']), []) if began - 0.002 <= r[0] <= d['read_time'] + 8]
            verdict, after = judge(events, rounds, set(chunks), d['read_time'])
            total[verdict] = total.get(verdict, 0) + 1
            print(f'READ {work.name} {d["name"]} v{k} ino={d["ino"]} len={size} zero_chunks={chunks[0]}-{chunks[-1]}'
                  f'({len(chunks)}) read=+{d["read_time"] - began:.3f}s last_zero_applied=+{after}s: {verdict}')
            # the answers of the sends that had claimed the length the reader got, before the read (-14 is STALE)
            got = [rc for t, claim, rc in answers.get(str(d['ino']), []) if began - 0.002 <= t <= d['read_time'] and claim >= size]
            print(f'  claimed_len_before_read answers={got}')
    print('TOTAL', json.dumps(total))


if __name__ == '__main__':
    # the rules that can be wrong without a run noticing
    ev = [(1, 0, 'rejected'), (1, 8, 'taken'), (4, 0, 'applied')]
    assert judge(ev, [(1, 9 * CS, {0, 8})], {0}, 2) == ('unpublished, record-refused', 2)
    assert judge(ev, [(1, 9 * CS, {8})], {0}, 2)[0] == 'unpublished, claimed-without-record'
    assert judge([(4, 0, 'applied')], [(1, 9 * CS, {0})], {0}, 2)[0] == 'unpublished, record-unanswered'
    assert judge(ev, [], {0}, 2)[0] == 'unpublished, no-claim-seen'
    assert judge(ev, [], {0, 8}, 5) == ('applied-before-read', None)
    assert judge([(1, 0, 'applied')], [], {0, 1}, 2) == ('unpublished, no-claim-seen', None)
    assert judge([(2.01, 0, 'applied')], [], {0}, 2)[0] == 'undecided, applied-within-50ms'
    assert judge([(2.01, 0, 'applied')], [(1, 9 * CS, {0})], {0}, 2)[0] == 'undecided, applied-within-50ms'
    assert judge([(2.01, 0, 'applied')], [(1, 9 * CS, {8})], {0}, 2) == ('unpublished, claimed-without-record', 0.01)
    main(sys.argv[1:-1], sys.argv[-1])
