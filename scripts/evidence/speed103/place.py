#!/usr/bin/env python3
"""Placement of rename16 TCP (tech lead, fable's ruling, Dec 29). One run; criteria on the results page.
usage, from the Mac with fcstor005, 007, 008, 009 held alone:
  place.py smoke OUT.jsonl     one run at 1/20 before the rest; its figures are not read
  place.py kinds OUT.jsonl     step 1: the mount's requests by kind during 3,200 rename(), 1.0.2 and 1.0.3
  place.py run OUT.jsonl       step 2: six rounds of pair X (1.0.2 / 1.0.2) and pair Y (1.0.3 / 1.0.2)
  place.py verdict OUT.jsonl | selftest
The same file is the client part on fcstor005 (place.py RUN ARM T BORN SCALE); series.py's one_run drives a run."""
import collections, json, os, re, signal, statistics, subprocess, sys, time

CLIENT, KINDS_N, CALLS = 'fcstor005', 200, 600      # calls a process: r2 had 200, step 2 three times that
PAIRS = {'X': ('xa', 'xb'), 'Y': ('yn', 'yo')}       # ratio = first / second
ARM = {'xa': 'old', 'xb': 'old', 'yn': 'new2', 'yo': 'old'}


def order(rnd):
    """The round's labels: pair X first in odd rounds, Y in even; in odd rounds the denominator runs first."""
    return [label for p in (('X', 'Y') if rnd % 2 else ('Y', 'X'))
            for label in (PAIRS[p][::-1] if rnd % 2 else PAIRS[p])]


def client(argv):
    import speed
    kinds = argv[0].startswith('pl-kinds/')
    full, setup = {c[0]: c[3] for c in speed.CELLS}, speed.setup
    speed.setup = lambda m, counts, names: setup(m, {**full, **counts}, names)     # the same files as in r2
    speed.CELLS = [('rename16', 'rename', 16, KINDS_N if kinds else CALLS)]
    if kinds:
        timed, mnt = speed.timed, '/tmp/efs/mounts/speed103-c60d/a'
        out = f'/data1/02/speed103-c60d/{argv[0]}/strace.out'

        def traced(op, dirs, n):
            got = []

            def start():
                pid = speed.sh('pgrep', '-u', str(os.getuid()), '-f', f'efs-fuse {speed.ADDR} {mnt}$')[1].split()[0]
                got.append(subprocess.Popen(['timeout', '280', 'strace', '-f', '-qq', '-xx', '-s', '8', '-e',
                                             'trace=sendmsg,sendto,writev', '-o', out, '-p', pid]))
                time.sleep(1)
            sec = timed(op, dirs, n, start)
            got[0].send_signal(signal.SIGINT)
            got[0].wait(timeout=30)
            types = [int(k[-2:], 16) for k in re.findall(r'iov_base="((?:\\x..){5})", iov_len=5\}', open(out).read())]
            print('KINDS ' + json.dumps({'calls': len(dirs) * n, 'sec': round(sec, 2),
                                         'types': dict(sorted(collections.Counter(types).items()))}), flush=True)
            return sec
        speed.timed = traced
    speed.main(*argv)


def driver():
    import series
    real = series.orcd

    def orcd(h, c):
        if 'speed.py hold' in c:                      # no second mount: its host is the mount's host here
            return 0, ''
        h = CLIENT if h == 'fcstor004' else h
        return real(h, c.replace(f'{series.H}/speed.py pl', f'{series.H}/place.py pl'))
    series.orcd = orcd
    series.EXPECT = {'tcp': 170, 'rdma': 170}
    with open(__file__, 'rb') as f:
        subprocess.run([series.ORCD, CLIENT, f'cat > {series.H}/place.py'], stdin=f, check=True, timeout=300)
    rc, text = real(CLIENT, f'cd {series.H} && sha256sum bin-old/efsd bin-old/efs-fuse bin-new2/efsd bin-new2/efs-fuse '
                    'speed.py place.py')
    assert rc == 0, text[-300:]
    print(text, flush=True)
    return series, real


def one(series, real, name, rnd, label, out, scale=1):
    """One run of one label; its row. A run that the plan's rules make invalid has bad set or no rate."""
    arm = ARM[label]
    run = f'{name}/tcp-{rnd}-{arm}'
    try:
        x = series.one_run(name, rnd, 'tcp', arm, scale, out + '.full')
    except (AssertionError, subprocess.TimeoutExpired) as e:
        x, why = None, str(e)[-300:]
    else:
        why = 'no RESULT'
    text = real(CLIENT, f'grep -E "^(cluster age|leaders at end|KINDS)" {series.R}/{run}/client.out')[1]
    row = {'run': run, 'round': rnd, 'label': label, 'arm': arm, 'bad': x['bad'] if x else [why],
           'rate': x['cells'].get('rename16') if x else None,
           'leaders_start': (re.findall(r'cluster age .*leaders (\{.*\})', text) or [None])[0],
           'leaders_end': (re.findall(r'leaders at end (\{.*\})', text) or [None])[0]}
    for line in text.splitlines():
        if line.startswith('KINDS '):
            row['kinds'] = json.loads(line[6:])
    with open(out, 'a') as f:
        f.write(json.dumps(row) + '\n')
    print(json.dumps(row if scale == 1 else {**row, 'rate': '(not read)'}), flush=True)
    return row


def ratios(rows, pair):
    a, b = PAIRS[pair]
    good = {(r['round'], r['label'].split('-')[0]): r['rate'] for r in rows if not r['bad'] and r['rate']}
    return [good[(n, a)] / good[(n, b)] for n in range(1, 7) if (n, a) in good and (n, b) in good]


def judge(x, y):
    if len(x) < 6 or len(y) < 6:
        return 'NOTRUN'
    med = statistics.median(y)
    if med >= 0.97:
        return 'not reproduced'
    return 'within what one build differs from itself' if med >= sorted(x)[1] else 'a slowdown'


def verdict(out):
    rows = [json.loads(line) for line in open(out) if '"pl-kinds' not in line]
    x, y = ratios(rows, 'X'), ratios(rows, 'Y')
    for p, r in (('X 1.0.2/1.0.2', x), ('Y 1.0.3/1.0.2', y)):
        print(f'{p}: median {r and f"{statistics.median(r):.3f}"}, ratios ' + ' '.join(f'{v:.3f}' for v in r))
    print(f'second lowest X {sorted(x)[1]:.3f}' if len(x) > 1 else 'second lowest X: none')
    print('VERDICT: ' + judge(x, y))


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'smoke':
        series, real = driver()
        row = one(series, real, 'pl-smoke', 1, 'xa', sys.argv[2], 0.05)
        print('SMOKE', 'FAIL' if row['bad'] or not row['rate'] else 'PASS', row['leaders_start'], row['leaders_end'])
    elif cmd == 'kinds':
        series, real = driver()
        for label in ('yo', 'yn'):
            one(series, real, f'pl-kinds/{label}', 1, label, sys.argv[2])
    elif cmd == 'run':
        series, real = driver()
        out = sys.argv[2]
        for rnd in range(1, 7):
            for label in order(rnd):
                row = one(series, real, f'pl/{label}', rnd, label, out)
                if row['bad'] or not row['rate']:     # repeated once, nothing else is
                    one(series, real, f'pl/{label}-again', rnd, label, out)
        verdict(out)
    elif cmd == 'verdict':
        verdict(sys.argv[2])
    elif cmd == 'selftest':
        assert order(1) == ['xb', 'xa', 'yo', 'yn'] and order(2) == ['yn', 'yo', 'xa', 'xb']
        x = [0.90, 0.95, 1, 1, 1, 1]
        assert judge(x, [0.98] * 6) == 'not reproduced' and judge(x, [0.96] * 6) == 'within what one build differs from itself'
        assert judge(x, [0.94] * 6) == 'a slowdown' and judge(x, [1] * 5) == 'NOTRUN'
        rows = [{'round': 1, 'label': 'yn-again', 'bad': [], 'rate': 3}, {'round': 1, 'label': 'yn', 'bad': ['x'], 'rate': 9},
                {'round': 1, 'label': 'yo', 'bad': [], 'rate': 2}]
        assert ratios(rows, 'Y') == [1.5] and ratios(rows, 'X') == []
        print('selftest: PASS')
    else:
        client(sys.argv[1:])
