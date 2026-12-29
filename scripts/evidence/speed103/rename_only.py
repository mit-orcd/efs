#!/usr/bin/env python3
"""The rename-only form: placement of rename16 TCP (tech lead, fable's ruling, Dec 29). One run; criteria on the results page.
Three arms a round: old (1.0.2), new2 (1.0.3) and same2 (a copy of old's binaries). Y = new2/old, X = same2/old.
usage, from the Mac with fcstor005, 007, 008, 009 held alone:
  rename_only.py smoke OUT.jsonl     one run at 1/20; its figures are not read
  rename_only.py kinds OUT.jsonl     step 1: the mount's requests by kind during 3,200 rename(), 1.0.2 and 1.0.3
  rename_only.py run OUT.jsonl       step 2: six rounds of the three arms
  rename_only.py verdict OUT.jsonl | selftest
The same file is the client part on fcstor005 (rename_only.py RUN ARM T BORN SCALE); series.py's one_run drives a run."""
import collections, itertools, json, os, re, signal, statistics, subprocess, sys, time

CLIENT, KINDS_N = 'fcstor005', 200
CELLS = [('rename1', 'rename', 1, 9000), ('rename16', 'rename', 16, 600)]      # three times r2's calls
ARMS = ('old', 'new2', 'same2')
ORDERS = list(itertools.permutations(ARMS))      # round n takes ORDERS[n-1]: each arm twice first, second and third


def client(argv):
    import speed
    kinds = argv[0].startswith('pl-kinds/')
    full, setup = {c[0]: c[3] for c in speed.CELLS}, speed.setup
    speed.setup = lambda m, counts, names: setup(m, {**full, **counts}, names)     # the same files as in r2
    speed.CELLS = [('rename16', 'rename', 16, KINDS_N)] if kinds else CELLS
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
        h = CLIENT if h == 'fcstor004' else h      # the mount's host
        return real(h, c.replace(f'{series.H}/speed.py pl', f'{series.H}/rename_only.py pl'))
    series.orcd = orcd
    series.EXPECT = {'tcp': 170, 'rdma': 170}
    with open(__file__, 'rb') as f:
        subprocess.run([series.ORCD, CLIENT, f'cat > {series.H}/rename_only.py'], stdin=f, check=True, timeout=300)
    rc, text = real(CLIENT, f'cd {series.H} && {{ [ -d bin-same2 ] || cp -r bin-old bin-same2; }} && '
                    'cmp bin-old/efsd bin-same2/efsd && cmp bin-old/efs-fuse bin-same2/efs-fuse && '
                    'sha256sum bin-*/efsd bin-*/efs-fuse speed.py rename_only.py')
    assert rc == 0, text[-300:]
    print(text, flush=True)
    return series, real


def one(series, real, name, rnd, arm, out, scale=1):
    """One run of one arm; its row. A run that the plan's rules make invalid has bad set or no rates."""
    run = f'{name}/tcp-{rnd}-{arm}'
    try:
        x = series.one_run(name, rnd, 'tcp', arm, scale, out + '.full')
    except (AssertionError, subprocess.TimeoutExpired) as e:
        x, why = None, str(e)[-300:]
    else:
        why = 'no RESULT'
    text = real(CLIENT, f'grep -E "^(cluster age|leaders at end|KINDS)" {series.R}/{run}/client.out')[1]
    row = {'run': run, 'round': rnd, 'arm': arm, 'bad': x['bad'] if x else [why],
           'rates': x['cells'] if x else {},
           'leaders_start': (re.findall(r'cluster age .*leaders (\{.*\})', text) or [None])[0],
           'leaders_end': (re.findall(r'leaders at end (\{.*\})', text) or [None])[0]}
    for line in text.splitlines():
        if line.startswith('KINDS '):
            row['kinds'] = json.loads(line[6:])
    with open(out, 'a') as f:
        f.write(json.dumps(row) + '\n')
    print(json.dumps({**row, 'rates': '(not read)'} if scale != 1 else row), flush=True)
    return row


def ratios(rows, arm, cell='rename16'):
    good = {(r['round'], r['arm']): r['rates'][cell] for r in rows if not r['bad'] and cell in r['rates']}
    return [good[(n, arm)] / good[(n, 'old')] for n in range(1, 7) if (n, arm) in good and (n, 'old') in good]


def judge(x, y):
    if len(x) < 6 or len(y) < 6:
        return 'NOTRUN'
    med = statistics.median(y)
    if med >= 0.97:
        return 'not reproduced'
    return 'within what one build differs from itself' if med >= sorted(x)[1] else 'a slowdown'


def verdict(out):
    rows = [json.loads(line) for line in open(out) if '"pl-kinds' not in line]
    x, y = ratios(rows, 'same2'), ratios(rows, 'new2')
    for p, r in (('X 1.0.2/1.0.2', x), ('Y 1.0.3/1.0.2', y), ('rename1 X', ratios(rows, 'same2', 'rename1')),
                 ('rename1 Y', ratios(rows, 'new2', 'rename1'))):
        print(f'{p}: median {r and f"{statistics.median(r):.3f}"}, ratios ' + ' '.join(f'{v:.3f}' for v in r))
    print(f'second lowest X {sorted(x)[1]:.3f}' if len(x) > 1 else 'second lowest X: none')
    print('VERDICT (rename16): ' + judge(x, y))


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'smoke':
        series, real = driver()
        row = one(series, real, 'pl-smoke', 1, 'same2', sys.argv[2], 0.05)
        print('SMOKE', 'FAIL' if row['bad'] else 'PASS', row['leaders_start'], row['leaders_end'])
    elif cmd == 'kinds':
        series, real = driver()
        for arm in ('old', 'new2'):
            one(series, real, 'pl-kinds', 1, arm, sys.argv[2])
    elif cmd == 'run':
        series, real = driver()
        out = sys.argv[2]
        for rnd in range(1, 7):
            for arm in ORDERS[rnd - 1]:
                row = one(series, real, 'pl', rnd, arm, out)
                if row['bad'] or not row['rates']:     # repeated once, nothing else is
                    one(series, real, 'pl-again', rnd, arm, out)
        verdict(out)
    elif cmd == 'verdict':
        verdict(sys.argv[2])
    elif cmd == 'selftest':
        assert all(sum(o[i] == a for o in ORDERS) == 2 for a in ARMS for i in range(3)) and len(ORDERS) == 6
        x = [0.90, 0.95, 1, 1, 1, 1]
        assert judge(x, [0.98] * 6) == 'not reproduced' and judge(x, [0.96] * 6) == 'within what one build differs from itself'
        assert judge(x, [0.94] * 6) == 'a slowdown' and judge(x, [1] * 5) == 'NOTRUN'
        row = lambda a, bad, v: {'round': 1, 'arm': a, 'bad': bad, 'rates': {'rename16': v} if v else {}}
        rows = [row('new2', ['x'], 9), row('new2', [], 3), row('old', [], 2)]
        assert ratios(rows, 'new2') == [1.5] and ratios(rows, 'same2') == []
        print('selftest: PASS')
    else:
        client(sys.argv[1:])
