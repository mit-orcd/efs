# usage: check.py RUNDIR [nocap] : prints one EVENT block per failed call (writer side or read-back), then VERDICT.
# STOP only for wrong bytes: OTHER in any read, or a read after an all-success round that is not EQUAL on the retry either.
import glob, json, re, sys, datetime
D = sys.argv[1].rstrip('/'); rt = D + '/rt'; run = D.rsplit('/', 1)[1]; NOCAP = sys.argv[2:] == ['nocap']
text = open(D + '/rt.log', errors='replace').read()
def line(tag):
    m = re.search(r'^%s (\{.*\})$' % tag, text, re.M)
    return json.loads(m.group(1)) if m else None
cell, rb = line('RL CELL'), line('RB TOTALS')
print('RL CELL', json.dumps(cell)); print('RB TOTALS', json.dumps(rb))
stop = [] if cell and rb else ['no RL CELL or RB TOTALS line']
ops = [o for f in glob.glob(rt + '/ops-*.json') for o in json.load(open(f))]
recs = [x for f in glob.glob(rt + '/rb-*.json') for x in json.load(open(f))]
NOISE = r'degraded acknowledgement|2 of 3 durable'
def stamp(l):
    try: return datetime.datetime.strptime(l[:23], '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError: return None
def near(path, a, b, cap=60):
    got, noise = [], 0
    for l in open(path, errors='replace'):
        t = stamp(l)
        if not t or not a <= t <= b: continue
        if re.search(NOISE, l): noise += 1
        else: got.append(l.rstrip()[:420])
    tail = ' (%d more lines not shown)' % (len(got) - cap) if len(got) > cap else ''
    print('  -- %s: %d lines, %d degraded-write lines left out%s' % (path.rsplit('/', 1)[1], len(got), noise, tail))
    for l in got[:cap]: print('  ', l)
def mlog(i): return glob.glob(rt + '/c/*/w%d-gate-1.log' % i)[0]
def members(a, b):
    for f in sorted(glob.glob(rt + '/c/*/n[123].log')): near(f, a, b, 40)
full = sum('node-full: node=' in open(f, errors='replace').read() for f in glob.glob(rt + '/c/*/w*-gate-1.log'))
print('reached: %d mount logs name a full member' % full)
if not full and not NOCAP: stop.append('limit never reached')
logs = [l for f in glob.glob(rt + '/c/*/w*-gate-1.log') for l in open(f, errors='replace')]
fetch = sum('fetch published' in l and ' rc=-9' in l for l in logs); dec = sum('efs-fuse read: decode error' in l for l in logs)
print('DECODE fetch_rc9=%d read_decode_error=%d read_fragments=%d mount_logs=%d' % (fetch, dec, sum(l[25:].startswith('read-fragments:') or ' read-fragments:' in l for l in logs), len(glob.glob(rt + '/c/*/w*-gate-1.log'))))
if NOCAP and fetch + dec: print('EVENT %s decode-lines-without-the-cap fetch_rc9=%d read_decode_error=%d' % (run, fetch, dec))
def iostats(f):
    return [(stamp(l), l) for l in open(f, errors='replace') if ' iostats: get ops=' in l]
def geterr(l): return int(re.search(r' iostats: get ops=\d+ bytes=\d+ errors=(\d+)', l).group(1))
for f in sorted(glob.glob(rt + '/c/*/n[123].log')):
    got = iostats(f)
    print('GETERR', f.rsplit('/', 1)[1], got[-1][1][:25] + got[-1][1].split(' put ops=')[0][25:] if got else 'no iostats line')
def reads(o):
    return sorted((x for x in recs if x['mount'] == o['mount'] and x['writer'] == o['writer'] and x['wall'] >= o['wall']), key=lambda x: x['wall'])
for o in sorted((o for o in ops if o['rc'] != 'OK'), key=lambda o: o['wall']):
    mine = reads(o)
    rnd = mine[0]['round'] if mine and o['op'] != 'open' else (mine[0]['round'] - 0 if mine else None)
    print('EVENT %s %s() %s %.2fs mount=%d writer=%d %s=%s wall=%.3f' % (run, o['op'], o['rc'], o['secs'], o['mount'], o['writer'],
          'next_round' if o['op'] == 'open' else 'round', rnd, o['wall']))
    print('  read after:', json.dumps(mine[0]) if mine else 'none')
    print('  read after the round after that:', json.dumps(mine[1]) if len(mine) > 1 else 'none')
    near(mlog(o['mount']), o['wall'] - 2, o['wall'] + o['secs'] + 2)
    members(o['wall'] - 5, o['wall'] + o['secs'] + 5)
for x in sorted((x for x in recs if x['class'] != 'EQUAL'), key=lambda x: x['wall']):
    good = set(x['rcs'].values()) == {'OK'}
    again = x.get('again', {}).get('class')
    secs = x.get('secs', 0)
    print('EVENT %s read() %s%s %.2fs mount=%d writer=%d round=%d read_mount=%d calls=%s retry=%s wall=%.3f' % (run, x['class'],
          ' ' + x['errno'] if 'errno' in x else '', secs, x['mount'], x['writer'], x['round'], x['read_mount'],
          'all-ok' if good else json.dumps(x['rcs']), again, x['wall']))
    print('  record:', json.dumps(x))
    near(mlog(x['read_mount']), x['wall'] - secs - 2, x['wall'] + 2)
    a, b = x['wall'] - secs - 2, x['wall'] + 2
    frag = [l.rstrip() for l in open(mlog(x['read_mount']), errors='replace') if 'read-fragments:' in l and (t := stamp(l)) and a <= t <= b]
    print('  read-fragments lines of mount %d in the window: %d' % (x['read_mount'], len(frag)))
    used = [t for l in open(mlog(x['read_mount']), errors='replace') if 'read-fragments:' in l and (t := stamp(l)) and t < a]
    print('  cap: %d of 64 lines already printed before this read: %s' % (len(used), 'LOST TO THE CAP' if len(used) >= 64 else 'room to print'))
    for l in frag: print('  ', l)
    for f in sorted(glob.glob(rt + '/c/*/n[123].log')):
        got = iostats(f)
        lo = [geterr(l) for t, l in got if t < a]; hi = [geterr(l) for t, l in got if t >= b - 2]
        print('  get errors %s: %s before the read, %s after (delta %s)' % (f.rsplit('/', 1)[1], lo[-1] if lo else 'none', hi[0] if hi else 'none', hi[0] - lo[-1] if lo and hi else 'unknown'))
    members(x['wall'] - secs - 5, x['wall'] + 5)
    if x['class'] == 'OTHER' or again == 'OTHER': stop.append('OTHER bytes: mount %d writer %d round %d' % (x['mount'], x['writer'], x['round']))
    elif good and again != 'EQUAL': stop.append('not EQUAL after good calls and on retry: mount %d writer %d round %d %s/%s' % (x['mount'], x['writer'], x['round'], x['class'], again))
print('VERDICT', 'STOP: ' + '; '.join(stop) if stop else 'go on')
sys.exit(1 if stop else 0)
