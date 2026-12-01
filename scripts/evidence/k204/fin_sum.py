#!/usr/bin/env python3
"""K204: what fin_hooks.py's lines say, per 10 s, for each member of one run that finished transactions.

fin_sum.py <run>/k208s    (the member logs n1.log to n3.log): the 10 s table of that run
fin_sum.py --runs ROOT    (ROOT/log/runN.log and ROOT/t/N/efs-k208s-*/k208s): one line per run, with the member that
                          leads each group; busy is the finisher thread's work from 10 s to 140 s, over those 130 s
Times in ms. decided>retired is how long a decided transaction kept its mark: from the DECIDE's answer to the first
TXN_RETIRE that returned 0. A round is one finisher proposal: one TXN_RETIRE, or one TXN_BATCH of them.
"""
import re
import sys
from pathlib import Path

LINE = re.compile(r'k204fin (\w+) (t=.*)')


def q(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(p * len(v)))] if v else 0


def spread(v):
    return f'{q(v, .5):.0f}/{q(v, .9):.0f}/{max(v):.0f}' if v else '-'


def parse(log):
    rows = []
    lost = 0
    for line in log.open(errors='replace'):
        m = LINE.search(line)
        if m:
            f = dict(w.split('=', 1) for w in m[2].split())
            f['ev'], f['t'] = m[1], float(f['t'])
            rows.append(f)
        o = re.search(r'telemetry: overflow=(\d+)', line)
        if o:
            lost = int(o[1])
    return rows, lost


def marks(rows):
    """When each transaction was decided, and when a TXN_RETIRE of it first returned 0."""
    decided, retired = {}, {}
    for r in rows:
        if r['ev'] == 'decided' and r['rc'] == '0':
            decided.setdefault(r['tx'], r['t'])
        if r['ev'] == 'retire' and r['rc'] == '0':
            retired.setdefault(r['tx'], r['t'])
    return decided, retired


def runs(root):
    print('run shrinks ftruncate()-EBUSY sweeps fsync() | leaders | per finishing member: decided/s, finisher round '
          'p50/p90 ms (forwarded of all), retires a round p50/max, queue max/at 140 s, queued max s, decided>retired '
          'p50/p90/max ms, polled, drop, full, never retired | busy | lines lost')
    for out in sorted(root.glob('log/run*.log'), key=lambda f: int(f.stem[3:])):
        n_run, text = int(out.stem[3:]), out.read_text(errors='replace')
        d = next(root.glob(f't/{n_run}/efs-k208s-*/k208s'))
        sh = re.search(r' (\d+) shrinks', text)[1]
        eb = re.search(r'(\d+) x ftruncate\(\): EBUSY', text)
        sw = re.search(r"'sweep_takes': (\d+)", text)[1]
        fs = re.search(r'fsync\(\) ms p50 (\d+), p90 (\d+), p99 (\d+), max (\d+)', text)
        leaders = re.search(r'leaders (g0=n\d g2=n\d) at the start, (g0=n\d g2=n\d) at the end, (\d+)', text)
        leaders = f'{leaders[1]} -> {leaders[2]} ({leaders[3]} changes)' if leaders else '?'
        cells = []
        for log in sorted(d.glob('n[0-9].log')):
            rows, lost = parse(log)
            items = [r for r in rows if r['ev'] == 'item']
            if not items:
                continue
            t0 = rows[0]['t']
            body = [r for r in items if 10 <= r['t'] - t0 <= 140]
            fr = [r for r in rows if r['ev'] == 'retire' and r['who'] == 'fin']
            rounds = {(r['t'], r['g']): r for r in fr}.values() # one per proposal
            ret = [int(r['us']) / 1000 for r in rounds]
            sizes = [int(r['n']) for r in rounds]
            decided, retired = marks(rows)
            life = [(retired[k] - v) * 1000 for k, v in decided.items() if k in retired]
            cells.append(
                f"{log.stem}: {len(decided) / 150:.0f}/s, {q(ret, .5):.1f}/{q(ret, .9):.1f} "
                f"({sum(r['lead'] == '0' for r in rounds)}/{len(ret)}), {q(sizes, .5)}/{max(sizes, default=0)}, "
                f"{max(int(r['qlen']) for r in items)}/"
                f"{int(body[-1]['qlen']) if body else 0}, {max(int(r['qwait_us']) for r in items) / 1e6:.2f}, "
                f"{q(life, .5):.0f}/{q(life, .9):.0f}/{max(life, default=0):.0f}, {sum(r['polls'] != '0,0,0' for r in items)}, "
                f"{sum(int(r['drop']) for r in items)}, {sum(r['ev'] == 'full' for r in rows)}, "
                f"{len(decided) - len(life)} | {sum(int(r['run_us']) for r in body) / 130e6:.0%} | {lost}")
        print(f"{n_run:2} {sh:>4} {eb[1] if eb else 0:>3} {sw:>4} {'/'.join(fs.groups()) if fs else '?'} | "
              f"{leaders} | {' ;; '.join(cells)}")


if sys.argv[1] == '--runs':
    runs(Path(sys.argv[2]))
    sys.exit()


for log in sorted(Path(sys.argv[1]).glob('n[0-9].log')):
    rows, lost = parse(log)
    if not any(r['ev'] == 'item' for r in rows):
        continue
    decided, retired = marks(rows)
    t0 = rows[0]['t']
    print(f'== {log.name}: {len(rows)} k204fin lines, telemetry queue dropped {lost}; decided {len(decided)}, '
          f'never retired {sum(t not in retired for t in decided)}')
    print('  s  | dec idage p50/p90/max | items k0/k1/k2 | qlen max | queued p50/p90/max | worked p50/p90/max | >100ms '
          'polled drop full | fin TXN_RETIRE p50/p90/max, rc!=0 | other retires | decided>retired p50/p90/max')
    for b in range(int((max(r['t'] for r in rows) - t0) // 10) + 1):
        win = [r for r in rows if b * 10 <= r['t'] - t0 < b * 10 + 10]
        if not win:
            continue
        it = [r for r in win if r['ev'] == 'item']
        dec = [r for r in win if r['ev'] == 'decided']
        fr = [r for r in win if r['ev'] == 'retire' and r['who'] == 'fin']
        other = {}
        for r in win:
            if r['ev'] == 'retire' and r['who'] != 'fin':
                other[r['who']] = other.get(r['who'], 0) + 1
        life = [(retired[r['tx']] - r['t']) * 1000 for r in dec if r['rc'] == '0' and r['tx'] in retired]
        run = [int(r['run_us']) / 1000 for r in it]
        print(f"  {b * 10:3} | {spread([int(r['idage_us']) / 1000 for r in dec])} | "
              f"{'/'.join(str(sum(r['kind'] == k for r in it)) for k in '012')} | "
              f"{max((int(r['qlen']) for r in it), default=0)} | {spread([int(r['qwait_us']) / 1000 for r in it])} | "
              f"{spread(run)} | {sum(v > 100 for v in run)} {sum(r['polls'] != '0,0,0' for r in it)} "
              f"{sum(int(r['drop']) for r in it)} {sum(r['ev'] == 'full' for r in win)} | "
              f"{spread([int(r['us']) / 1000 for r in fr])}, {sum(r['rc'] != '0' for r in fr)} | {other or '-'} | "
              f"{spread(life)}")
    print('  longest finisher items:')
    for r in sorted((r for r in rows if r['ev'] == 'item'), key=lambda r: -int(r['run_us']))[:8]:
        print(f"    +{r['t'] - t0:.1f} s kind={r['kind']} worked {int(r['run_us']) / 1000:.0f} ms, polls {r['polls']}, "
              f"last RESOLVE rc {r['rrc']}, done {r['done']} drop {r['drop']}, queued behind it {r['qlen']}")
