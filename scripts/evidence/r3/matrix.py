"""usage: matrix.py OUT...  one line per case: what A read first (S stale / f fresh, path[/fd]) and what B holds at the end."""
import json, sys
for path in sys.argv[1:]:
    rows = [json.loads(l[4:]) for l in open(path) if l.startswith('R3C {')]
    print('==', path, len(rows), 'cases', sum(l.startswith('R3C budget') for l in open(path)), 'budget stops')
    by = {}
    for r in rows:
        if 'want' not in r: by.setdefault(r['state'], []).append(f"{r['op']}:errno{r.get('B_op_errno')}"); continue
        f, want = r['want']
        mark = '/'.join('f' if r['A_fresh_after_s'].get(h) is not None else 'S' for h in r['A_first'])
        lost = r['B_end'].get(f) != want
        extra = ''
        if lost: extra += f' B_LOST(end {r["B_end"].get(f)})'
        if 'A_fd_read_len' in r and f == 'size' and r['A_fd_read_len'] != want: extra += f' fdread={r["A_fd_read_len"]}'
        if r['op'] == 'none': extra += f" data={r['B_data_end']}"
        by.setdefault(r['state'], []).append(f"{r['op']}={mark}{extra}")
    for s, v in by.items(): print(f'  {s:22s}', ' | '.join(v))
