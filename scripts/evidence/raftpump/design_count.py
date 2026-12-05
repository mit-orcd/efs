#!/usr/bin/env python3
"""raftpump step 0: replay devel's pump passes under the section 5 design and count its fdatasync() calls.

Usage: python3 scripts/evidence/raftpump/design_count.py OBS_FILE [START_US END_US]

Input: pass lines from a member built with scripts/evidence/raftpump/dc.patch (obs.patch plus a per-frame record
`fr=`). Each frame record is f<g>,<type>,<nentries>,<in_devel_cohort>,<kind>,<bytes>,<own_fsyncs>,<rc>,<role>,
<read_boundary>[,<read_probe>]; kind is 1 tail-extending AE, 2 noop (joins an open cohort only), 3 overlap suffix, 0 not
eligible. Each devel cohort close is b<g>,<fsyncs>,<rc>.

Design rule replayed (section 5 with review conditions B1/B2): one cohort per group, open only for an eligible
frame (a follower at the current term, recv_can_batch or the overlap suffix); a noop heartbeat joins only an open
cohort of its group. The joint barrier closes every open cohort, and syncs only if a cohort frame wrote (taken
from devel: the devel close of that frame's cohort synced, or the frame's own sync when devel ran it alone). It
runs at: a non-cohort frame (which then makes its own devel syncs at depth 0), an error (B1), a read boundary or
full cohort (EFS_RAFT_RECV_MAX frames or EFS_RAFT_AE_BYTES) of the frame's group, and the end of the pass.

Variant B (printed second): a noop frame (recv_batch_noop: follower, current term, from the leader, every entry
already in the log with its term) may also open its group's cohort. It writes nothing, so its cohort adds no sync;
only its reply and apply move to the joint release.

Self-check: devel's own count (own syncs plus devel closes) must equal the measured fsyncs of the pass."""
import collections, re, statistics, sys

RECV_MAX = 16
AE_BYTES = 1024 * 1024
TYPES = {1: 'VOTE_REQ', 2: 'VOTE_REP', 3: 'AE_REQ', 4: 'AE_REP', 5: 'SNAP_REQ', 6: 'SNAP_REP',
         7: 'TIMEOUT_NOW', 8: 'PREVOTE_REQ', 9: 'PREVOTE_REP'}


def parse(line):
    head, _, fr = line.partition(' fr=')
    kv = {k: int(v) for k, v in re.findall(r'(\w+)=(-?\d+)', head)}
    recs = []
    for x in fr.strip().split(';'):
        if not x:
            continue
        v = [int(y) for y in x[1:].split(',')]
        recs.append((x[0], v))
    return kv, recs


def replay(recs, noop_opens=False):
    # Dirty bit of each devel-cohort frame: did the devel close of its cohort sync?
    dirty = {}
    pend = collections.defaultdict(list)
    for i, (t, v) in enumerate(recs):
        if t == 'f' and v[3]:
            pend[v[0]].append(i)
        elif t == 'b':
            for j in pend.pop(v[0], []):
                dirty[j] = v[1] > 0
    devel = sum(v[6] for t, v in recs if t == 'f') + sum(v[1] for t, v in recs if t == 'b')
    syncs, releases, why = 0, 0, collections.Counter()
    st = {'open': {}, 'bytes': {}, 'dirty': False}

    def release(reason):
        nonlocal syncs, releases
        if not st['open']:
            return
        releases += 1
        if st['dirty']:
            syncs += 1
            why[reason] += 1
        st['open'].clear()
        st['bytes'].clear()
        st['dirty'] = False

    for i, (t, v) in enumerate(recs):
        if t != 'f':
            continue
        g, typ, nent, indev, kind, nbytes, fs, rc, role, rb = v[:10]
        if rc != 0:
            release('error')
            syncs += fs
            continue
        cohort = kind in (1, 3) or (kind == 2 and (noop_opens or g in st['open'])) or (indev and kind == 0)
        if cohort:
            if g in st['open'] and (rb or st['open'][g] >= RECV_MAX or st['bytes'][g] + nbytes > AE_BYTES):
                release('read boundary' if rb else 'full cohort')
            st['open'][g] = st['open'].get(g, 0) + 1
            st['bytes'][g] = st['bytes'].get(g, 0) + nbytes
            st['dirty'] |= dirty.get(i, True) if indev else fs > 0
        else:
            name = TYPES.get(typ, str(typ))
            if typ == 3:
                name = 'heartbeat (empty AE, no own cohort)' if nent == 0 else 'AE not eligible'
            release(name)
            syncs += fs
            if fs:
                why['own sync: ' + name] += fs
    release('end of pass')
    return devel, syncs, releases, why


def dist(xs):
    c = collections.Counter(xs)
    return ' '.join('%d:%d' % (k, c[k]) for k in sorted(c))


def main():
    rows = []
    for line in open(sys.argv[1]):
        if line.startswith('pass '):
            kv, recs = parse(line)
            rows.append((kv, recs))
    if len(sys.argv) > 3:
        lo, hi = int(sys.argv[2]), int(sys.argv[3])
        rows = [r for r in rows if lo <= r[0]['t'] <= hi]
    over = sum(1 for kv, _ in rows if kv.get('fo'))
    rows = [r for r in rows if not r[0].get('fo')]
    bad = sum(1 for kv, recs in rows if replay(recs)[0] != kv['fsyncs'])
    print('passes %d (buffer overflow, skipped: %d); self-check: devel count != measured fsyncs in %d passes'
          % (len(rows), over, bad))
    probes = sum(1 for kv, recs in rows for t, v in recs if t == 'f' and len(v) > 10 and v[10])
    if rows:
        secs = max((rows[-1][0]['t'] - rows[0][0]['t']) / 1e6, 1e-9)
        print('AppendEntries frames carrying a read probe (last_log_index set): %d, %.1f per second'
              % (probes, probes / secs))
    for variant, noop_opens in (('A: section 5 as written (a noop joins only an open cohort)', False),
                                ('B: a noop frame may open its group\'s cohort', True)):
        print('-- design variant %s' % variant)
        report(rows, noop_opens)


def report(rows, noop_opens):
    out = {'new': [], 'both': []}
    why_all = collections.Counter()
    for kv, recs in rows:
        devel, syncs, releases, why = replay(recs, noop_opens)
        if not kv['new']:
            continue
        out['new'].append((kv['fsyncs'], syncs, releases))
        why_all.update(why)
        if kv['new'] == 3:
            out['both'].append((kv['fsyncs'], syncs, releases))
    for name, sel in (('passes with new entries', out['new']), ('passes with new entries for both groups',
                                                                 out['both'])):
        if not sel:
            print('%s: none' % name)
            continue
        dv = [x[0] for x in sel]
        ds = [x[1] for x in sel]
        rl = [x[2] for x in sel]
        print('%s: n=%d' % (name, len(sel)))
        print('  devel fdatasync per pass: median %s mean %.2f max %d; distribution %s'
              % (statistics.median(dv), statistics.mean(dv), max(dv), dist(dv)))
        print('  design fdatasync per pass: median %s mean %.2f max %d; distribution %s'
              % (statistics.median(ds), statistics.mean(ds), max(ds), dist(ds)))
        print('  design joint releases per pass: median %s mean %.2f max %d'
              % (statistics.median(rl), statistics.mean(rl), max(rl)))
    tot = sum(why_all.values())
    print('design fdatasync calls by cause (passes with new entries), %d in all:' % tot)
    for k, n in why_all.most_common():
        print('  %-48s %7d  %5.1f%%' % (k, n, 100.0 * n / tot if tot else 0.0))


if __name__ == '__main__':
    main()
