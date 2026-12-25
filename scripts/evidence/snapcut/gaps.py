import glob, json, re, datetime
def ep(l):
    try: return datetime.datetime.strptime(l[:23], '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError: return None
for run in sorted(glob.glob('/data1/10/cut65536-2134454c/*-*')):
    if not glob.glob(run + '/efs-k106-*/ops.jsonl'):
        print(run, 'no ops'); continue
    ops = [json.loads(x) for x in open(glob.glob(run + '/efs-k106-*/ops.jsonl')[0])]
    slow = [o for o in ops if o[3] > 6]
    if not slow: continue
    logs = glob.glob(run + '/efs-k106-*/**/*.log', recursive=True) + glob.glob(run + '/efs-k106-*/*.log')
    rec = sorted({ep(l) for f in logs for l in open(f, errors='replace') if 'txn-recover' in l and ep(l)})
    mnt = [l for f in logs if f.endswith('mnt.log') for l in open(f, errors='replace') if 'slow-ok' in l]
    g = []
    for o in slow:
        end = o[2] + o[3]
        before = [t for t in rec if t <= end + 0.05]
        g.append(f'{o[1]} {o[3]:.2f}s gap={end - before[-1]:.2f}' if before else f'{o[1]} {o[3]:.2f}s gap=none')
    busy = sum('saw_busy=1' in l for l in mnt)
    print(f'{run.rsplit("/", 1)[1]}: recovers={len(rec)} slow-ok with saw_busy=1: {busy} | ' + ', '.join(g))
