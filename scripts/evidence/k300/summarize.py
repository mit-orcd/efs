#!/usr/bin/env python3
"""K300: summaries of watch.py output.
Usage: summarize.py rows SERIES.jsonl...      one line per run: leaders, load, the 7 + 7 wall times, failed tests
       summarize.py calls RUNDIR/SERIES/NN    per mount: calls done, the call it was in when killed, time per syscall
       summarize.py prof RUNDIR/SERIES/NN     (--keep-logs, EFS_RPC_PROF=1) client RPC and close() split, member waits
"""
import collections, glob, json, os, re, sys

TESTS = ('dir_many_files', 'names_crazy_dirs')


def st(v):
    v = sorted(v)
    return 'n=%d mean=%.1f med=%.1f p90=%.1f max=%.1f' % (len(v), sum(v) / len(v), v[len(v) // 2], v[int(len(v) * .9)], v[-1])


def rows(files):
    for f in files:
        for line in open(f):
            r = json.loads(line)
            col = lambda t: ' '.join(str(r['tests'].get('m%d.%s' % (i, t), {}).get('s', '-')) for i in range(7))
            led = {k: v.split('/')[0][4:] for k, v in (r['leaders'][0][1] if r['leaders'] else {}).items()}
            print(os.path.basename(f), r['run'], 'rc', r['rc'], 'wall', r['wall_s'], 'leaders', led,
                  'changed' if len(r['leaders']) > 1 else '', 'load', max(r['load']), '| dmf', col(TESTS[0]), '| ncd',
                  col(TESTS[1]), '|', {k: [y.split('\t')[0] for y in v] for k, v in r['failed'].items()} or '')


def calls(d):
    for t in TESTS:
        for f in sorted(glob.glob(f'{d}/*.{t}.calls')):
            s, n, mx, last, pend = collections.defaultdict(float), collections.Counter(), (0, ''), 0, None
            for line in open(f):
                p = line.split()
                if p[0] == 'b':
                    pend = (p[1], float(p[2]))
                elif p[0] == 'e':
                    ms = float(p[3])
                    s[p[1]] += ms / 1000
                    n[p[1]] += 1
                    mx, last, pend = max(mx, (ms, p[1])), float(p[2]), None
            print(os.path.basename(f), 'done', sum(n.values()), 'last_t %.1f' % last, 'in', pend, 'max %.0f ms %s;' % mx,
                  ' '.join('%s %d/%.1fs' % (k, n[k], s[k]) for k in sorted(s, key=s.get, reverse=True)))


def prof(d):
    close, num, us = collections.defaultdict(list), collections.Counter(), collections.Counter()
    for f in glob.glob(f'{d}/logs/m*.log'):
        last = ''
        for line in open(f, errors='replace'):
            if 'CLOSE-PROF' in line:   # only closes of 100 ms or more are logged
                for k, v in re.findall(r'(\w+_ms)=([\d.]+)', line):
                    if k != 'mono_ms':
                        close[k].append(float(v))
            elif 'RPC-PROF' in line:
                last = line            # cumulative: the last line is the total
        for op, n, u in re.findall(r' (\w+)=(\d+)/(\d+)us', last):
            num[op] += int(n)
            us[op] += int(u)
    for k, v in close.items():
        print('close >= 100 ms', k, st(v))
    for op in num:
        if num[op]:
            print('rpc', op, 'calls', num[op], 'mean_ms %.2f total_s %.0f' % (us[op] / num[op] / 1000, us[op] / 1e6))
    for f in sorted(glob.glob(f'{d}/logs/n*.log')):
        w = collections.defaultdict(list)
        for line in open(f, errors='replace'):
            m = re.search(r'(apply-sleep|read-sleep) us=(\d+)', line)
            if m:
                w[m.group(1)].append(int(m.group(2)) / 1000)
        for k, v in w.items():
            print(os.path.basename(f), k, '(ms, only waits over 20 ms are logged)', st(v))


{'rows': lambda: rows(sys.argv[2:]), 'calls': lambda: calls(sys.argv[2]), 'prof': lambda: prof(sys.argv[2])}[sys.argv[1]]()
