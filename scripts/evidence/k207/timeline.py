#!/usr/bin/env python3
"""timeline.py OUT [--show N]: which upload put the cut bytes back (K207).

OUT is the output of scripts/evidence/facts/late_put.py run on the build of trace.patch with EFS_DCACHE_TRACE=1; the
log of mount a is read from the work directory OUT names. For every chunk whose bytes came back, one `CHUNK {json}`
line: the write() that carried them, the truncate's steps, and every REPORT record of that chunk with the PUT that made
its object. Times are ms from the truncate's accepted setattr reply (negative: before it). Then `TOTAL {json}`:
chunks counted by the path of their last accepted record. --show N also prints the raw trace lines of the first N."""
import collections, json, os, re, sys

CHUNK = 128 * 1024
show = int(sys.argv[sys.argv.index('--show') + 1]) if '--show' in sys.argv else 0
out = open(sys.argv[1]).read().splitlines()
works = [x.split()[1] for x in out if x.startswith('work ')]
assert len(works) == 1, 'one cluster per output: -bg and other cells start two, whose inode numbers repeat'
work = works[0]
rounds = [json.loads(x.split(' ', 2)[2]) for x in out if x.startswith('FACTS lateput {')]
want = {r['ino']: r for r in rounds if r['came']}
chunks = {(r['ino'], c[0] // CHUNK) for r in want.values() for c in r['came']}

line_re = re.compile(r'k207 t=([\d.]+) th=(\w+) role=(\S+) (.*)')
pending = collections.defaultdict(list)    # thread -> record dicts of the REPORT being built
puts = {}                                  # (ino, ci, seq) -> dict
recs = collections.defaultdict(list)       # (ino, ci) -> sent records
trunc = collections.defaultdict(dict)      # ino -> step -> time
raw = collections.defaultdict(list)        # (ino, ci or None) -> lines
with open(os.path.join(work, 'lateput', 'a.log'), errors='replace') as f:
    for text in f:
        m = line_re.search(text)
        if not m:
            continue
        t, th, role, msg = float(m[1]), m[2], m[3], m[4]
        kv = dict(re.findall(r'(\w+)=([^ ]+)', msg.split(' | ')[0]))
        ino = int(kv.get('ino', 0))
        step = msg.split()[0]
        if step == 'report-send':
            for r in pending[th]:
                r.update(sent=t, sync=int(kv['sync']))
            continue
        if step == 'report-reply':
            for r in pending.pop(th, []):
                r.update(reply=t, rc=int(kv['rc']))
            continue
        if ino not in want:
            continue
        ci = int(kv['ci']) if 'ci' in kv else None
        raw[(ino, ci)].append((t, text.rstrip()[:400]))
        if step == 'trunc':
            name = msg.split()[1]
            if name != 'setattr-reply' or kv['rc'] == '0':
                trunc[ino][name] = t
        elif step == 'flush-begin' and role == 'truncate':
            trunc[ino]['flush-begin'] = t
        elif step == 'flush-end' and role == 'truncate':
            trunc[ino]['flush-end'] = t
        elif step == 'put-begin':
            puts[(ino, ci, kv['seq'])] = dict(begin=t, role=role, site=int(kv['site']), base=kv['base'])
        elif step == 'put-end':
            puts.setdefault((ino, ci, kv['seq']), {}).update(end=t, obj=kv['obj'], put_seq=kv['put_seq'])
        elif step == 'report-rec':
            r = dict(gen=kv['gen'], put_seq=kv['put_seq'], epoch=int(kv['epoch']), flags=kv['flags'], role=role, th=th,
                     built=t)
            recs[(ino, ci)].append(r)
            pending[th].append(r)

total = collections.Counter()
shown = 0
for ino, ci in sorted(chunks):
    rd = want[ino]
    steps = trunc[ino]
    zero = steps.get('setattr-reply')
    total['chunks'] += 1
    if zero is None:
        total['no setattr reply in the trace'] += 1
        continue

    def ms(t):
        return None if t is None else round((t - zero) * 1e3, 3)

    off, began, ended = next(c for c in rd['came'] if c[0] // CHUNK == ci)
    sent = []
    for r in recs[(ino, ci)]:
        p = next((dict(v, seq=k[2]) for k, v in puts.items() if k[:2] == (ino, ci) and v.get('obj') == r['gen']), None)
        sent.append(dict(sent_ms=ms(r.get('sent')), reply_ms=ms(r.get('reply')), rc=r.get('rc'), by=r['role'],
                         epoch=r['epoch'], flags=r['flags'],
                         put=None if p is None else dict(seq=p['seq'], by=p.get('role'), site=p.get('site'),
                                                         begin_ms=ms(p.get('begin')), end_ms=ms(p.get('end')))))
    row = dict(cell=rd['cell'], round=rd['round'], ino=ino, ci=ci, write_ms=[ms(began), ms(ended)],
               open_ms=[ms(x) for x in rd['trunc_times']],
               truncate_ms={k: ms(v) for k, v in sorted(steps.items(), key=lambda x: x[1])}, records=sent)
    print('CHUNK ' + json.dumps(row))
    ok = [s for s in sent if s['rc'] == 0]
    if not ok:
        total['no accepted record in the trace'] += 1
    else:
        s = ok[-1]
        p = s['put'] or {}
        key = 'record sent by %s %s the setattr reply; PUT by %s line %s begun %s it' % (
            s['by'], 'after' if s['sent_ms'] > 0 else 'before', p.get('by'), p.get('site'),
            'unknown' if p.get('begin_ms') is None else 'after' if p['begin_ms'] > 0 else 'before')
        total[key] += 1
    if shown < show:
        shown += 1
        for t, text in sorted(raw[(ino, ci)] + raw[(ino, None)]):
            print('  %10.3f %s' % (ms(t), text.split(' ', 2)[2]))
print('TOTAL ' + json.dumps(total))
