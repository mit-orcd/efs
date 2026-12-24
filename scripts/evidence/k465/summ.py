"""One result line per run: python3 summ.py OUTDIR TREE LABEL ROUND RC. Reads result.json, ops.json, logs."""
import hashlib, json, os, re, sys
from pathlib import Path
out, tree, label, rnd, rc = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
R = Path(os.path.expanduser('~/orcd/scratch/efs/k465load'))
name = Path(out).name
res = json.loads((Path(out) / 'result.json').read_text()) if (Path(out) / 'result.json').exists() else {}
ops = json.loads((Path(out) / 'ops.json').read_text()) if (Path(out) / 'ops.json').exists() else []
def p99(xs):
    xs = sorted(xs)
    return round(xs[max(0, int(round(0.99 * len(xs))) - 1)], 3) if xs else 0
by = {op: [o['secs'] for o in ops if o['op'] == op] for op in ('open', 'write', 'fsync', 'close')}
p = {op: p99(v) for op, v in by.items()}
text = ''
for f in [Path(out), Path('/data1/efs/mounts/k465load') / name, Path('/data1/efs/runs/k465load') / name]:  # mount logs sit in the store dir
    for g in f.rglob('*'):
        if g.is_file() and g.stat().st_size < 50_000_000:
            text += g.read_text(errors='replace') + '\n'
# degraded-line marks: 'why=... marks=2:D,3:A' (write.c degraded_why); 'marks=none' carries no mark
lists = [m for m in re.findall(r'marks=([0-9A-Z:,]+)', text) if m != 'none']
mN = sum(len(m.split(',')) for m in lists)   # member marks (any kind)
mD = sum(1 for m in lists for t in m.split(',') if t.split(':')[-1].startswith('D'))  # mark-downs
marks = lists
tag = tree.rsplit('-', 1)[1]
flags = hashlib.sha256((R / tree / 'flags.txt').read_bytes()).hexdigest()[:16] if (R / tree / 'flags.txt').exists() else 'NA'
cap = re.search(r'EFS_SERVER_MAX_CONNS (\d+)', (R / tree / 'src/server/server_internal.h').read_text()).group(1)
bad = res.get('errors', {})
fields = [label, tree, 'commit=' + tag, 'flags=' + flags, 'cap=' + cap, 'pair=' + rnd, 'rc=' + rc,
          'wall_s=' + str(res.get('wall_s')), 'failed=' + str(sum(bad.values())),
          'failed_by=' + (';'.join(f'{k}x{v}' for k, v in sorted(bad.items())) or 'none'),
          'slowest_s=' + str(res.get('slowest_by_op')), 'p99_open=' + str(p['open']), 'p99_write=' + str(p['write']),
          'p99_fsync=' + str(p['fsync']), 'p99_close=' + str(p['close']),
          'peers_live=' + str(res.get('mount_peers_live')), 'marks_N=' + str(mN), 'marks_D=' + str(mD),
          'marks_lines=' + str(len(marks)), 'degraded_lines=' + str(len(re.findall(r'degraded', text))), 'readback=' + f"{res.get('readback_exact')}/{res.get('readback_total')}",
          'late_bad=' + str(len(res.get('late_bad', []))), 'refused=' + str(res.get('mounts_refused'))]
print('\t'.join(fields))
