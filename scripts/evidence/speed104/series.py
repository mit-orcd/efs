#!/usr/bin/env python3
"""Drive the 1.0.4 comparison from the Mac. The five hosts are held alone by the caller first.
usage: series.py run SERIES BASE_ARM CAND_ARM OUT.jsonl     16 TCP, 6 RDMA and 6 follower pairs, spares 2/1/1, stops at 4 h 30 min
       series.py smoke SERIES OUT.jsonl                     one pair of each kind of arm base against itself, 1/20
       series.py verdict OUT.jsonl
       series.py selftest
One command per look: a run's client part is started in a screen, the Mac sleeps its expected time, then looks."""
import json, statistics, subprocess, sys, time

ORCD = '/Users/mike/git/efs/.claude/coord-scripts/orcd'
H, R = '~/efs/speed104-d253', '/data1/05/speed104-d253'
MEMBERS = ['fcstor007', 'fcstor008', 'fcstor009']
LIMIT = 270 * 60
ROUNDS = {'tcp': 16, 'rdma': 6, 'fol': 6}     # fol: the follower read's own run, over TCP
SPARE = {'tcp': 2, 'rdma': 1, 'fol': 1}
EXPECT = {'tcp': 270, 'rdma': 150, 'fol': 180}
# rounds at which the 1.0.3 spread resolves 3 % (the plan's table); absent: no 1.0.3 spread
NEED = {('tcp', 'create1'): 15, ('tcp', 'create16'): 24, ('tcp', 'unlink1'): 14, ('tcp', 'unlink16'): 10,
        ('tcp', 'small1'): 6, ('tcp', 'small16'): 11, ('tcp', 'shared1'): 11, ('tcp', 'shared8'): 38,
        ('tcp', 'stat1'): 92, ('tcp', 'stat16'): 387, ('rdma', 'small1'): 6, ('rdma', 'small16'): 6,
        ('rdma', 'read-onedir'): 6, ('rdma', 'read-shared'): 6}


def orcd(host, cmd):
    r = subprocess.run([ORCD, host, cmd], capture_output=True, text=True, timeout=600)
    return r.returncode, r.stdout + r.stderr


def one_run(series, rnd, t, arm, scale, out):
    run = f'{series}/{t}-{rnd}-{arm}'
    born, result, proof = None, None, []
    net = 'tcp' if t == 'fol' else t
    try:
        for i, h in enumerate(MEMBERS, 1):
            rc, text = orcd(h, f'{H}/host.sh member {i} {net} {run} {arm}')
            assert rc == 0, f'{h}: {text[-300:]}'
            born = born or text.split()[-1]
        client = f'{R}/{run}/client.out'
        part = f'follow {run} {arm}' if t == 'fol' else f'{run} {arm} {t}'
        rc, text = orcd('fcstor004', f'mkdir -p {R}/{series} && mkdir {R}/{run} && screen -dmS s104 bash -c "timeout 900 '
                        f'python3 {H}/speed.py {part} {born} {scale} > {client} 2>&1; echo DONE >> {client}"')
        assert rc == 0, text[-300:]
        if t == 'tcp':             # the second mount of the shared-mode cells
            rc, text = orcd('fcstor005', f'mkdir -p {R}/{run} && screen -dmS h104 bash -c "timeout 900 python3 '
                            f'{H}/speed.py hold {run} {arm} {t} > {R}/{run}/hold.out 2>&1"')
            assert rc == 0, text[-300:]
        time.sleep(EXPECT[t] if scale == 1 else 240)
        for _ in range(4):
            text = orcd('fcstor004', f'grep -E "^(RESULT|DONE)|Error|assert" {client} | tail -4')[1]
            if 'DONE' in text:
                break
            time.sleep(180)
        for line in text.splitlines():
            if line.startswith('RESULT '):
                result = json.loads(line[7:])
        if not result:
            print(f'{run}: no RESULT: {text[-600:]}', flush=True)
    finally:
        for h in reversed(MEMBERS):
            proof.append(orcd(h, f'{H}/host.sh stop {net} {run} {arm}')[1].split())
    if result:
        if any(len(p) < 3 or p[1] == '0' or p[2] == '0' for p in proof):
            result['bad'].append(f'member transport line or orderly stop missing: {proof}')
        result.update(round=rnd, arm_name=arm)
        with open(out, 'a') as f:
            f.write(json.dumps(result) + '\n')
        print(f'{run}: {result["bad"] or "valid"}', flush=True)
    return result


def pairs(rows, t, base, cand):
    got = {}
    for x in rows:
        if x['t'] == t and not x['bad']:
            got.setdefault(x['round'], {})[x['arm_name']] = x['cells']
    return [(v[base], v[cand]) for _, v in sorted(got.items()) if base in v and cand in v]


def judge(ratios, rounds):
    """The plan's bar: median of the per-round ratios, 0.97; a gain only from 1.03 with 5 of 6 rounds above 1."""
    if len(ratios) < rounds:
        return 'NOTRUN', None
    ratios = ratios[:rounds]
    med = statistics.median(ratios)
    if med >= 1.03 and 6 * sum(x > 1 for x in ratios) >= 5 * rounds:
        return 'GAIN', med
    return ('SLOWER' if med < 0.97 else 'not slower'), med


def verdict(out, base, cand):
    rows = [json.loads(line) for line in open(out)]
    for t in ROUNDS:
        got = pairs(rows, t, base, cand)
        for cell in (got[0][0] if got else []):
            ratios = [c[cell] / b[cell] for b, c in got if b[cell]]
            v, med = judge(ratios, ROUNDS[t])
            need = NEED.get((t, cell))
            note = '' if need and need <= ROUNDS[t] else (f' (does not resolve 3 %: needs {need} rounds)' if need
                                                          else ' (no 1.0.3 spread: resolution unknown)')
            sides = [statistics.median(p[i][cell] for p in got) for i in (0, 1)]
            print(f'{t} {cell}: {v}{note}, median {med and f"{med:.3f}"}; base {sides[0]:.0f} cand {sides[1]:.0f} /s; '
                  'ratios ' + ' '.join(f'{x:.3f}' for x in ratios))
            for arm in (base, cand):
                seen = [x['requests'][cell] for x in rows if x['t'] == t and x['arm_name'] == arm and not x['bad']
                        and cell in x.get('requests', {})]
                if seen:
                    print(f'  {arm} counted: ' + ', '.join(f'{k} {statistics.median(q[k] for q in seen):.0f}' for k in seen[0]))
        if t == 'rdma' and got:          # K671: eight files of one directory against one shared file, within each build
            for i, arm in enumerate((base, cand)):
                q = [p[i]['read-onedir'] / p[i]['read-shared'] for p in got]
                print(f'rdma {arm}: eight files / shared file, median {statistics.median(q):.3f}')


def series(name, base, cand, out, rounds, spare, scale):
    t0 = time.time()
    open(out, 'a').close()
    for rnd in range(1, max(rounds[t] + spare[t] for t in rounds) + 1):
        for t in rounds:
            rows = [json.loads(line) for line in open(out)]
            if rnd > rounds[t] + spare[t] or (rnd > rounds[t] and len(pairs(rows, t, base, cand)) >= rounds[t]):
                continue
            for arm in (base, cand) if rnd % 2 else (cand, base):
                if time.time() - t0 > LIMIT:
                    print('STOPPED at 4 h 30 min', flush=True)
                    return
                try:
                    one_run(name, rnd, t, arm, scale, out)
                except (AssertionError, subprocess.TimeoutExpired) as e:      # one lost run, not the series
                    print(f'{name}/{t}-{rnd}-{arm}: lost: {e}', flush=True)


def selftest():
    assert judge([1.04] * 6, 6)[0] == 'GAIN' and judge([1.04] * 4 + [0.99] * 2, 6)[0] == 'not slower'
    assert judge([1.04] * 14 + [0.99] * 2, 16)[0] == 'GAIN' and judge([1.04] * 13 + [0.99] * 3, 16)[0] == 'not slower'
    assert judge([0.96] * 6, 6)[0] == 'SLOWER' and judge([0.97] * 6, 6)[0] == 'not slower'
    assert judge([1] * 5, 6)[0] == 'NOTRUN'
    rows = [{'t': 'tcp', 'bad': [], 'round': 1, 'arm_name': a, 'cells': {'x': v}} for a, v in (('b', 2), ('c', 3))]
    assert pairs(rows, 'tcp', 'b', 'c') == [({'x': 2}, {'x': 3})] and not pairs(rows, 'rdma', 'b', 'c')
    print('selftest: PASS')


if __name__ == '__main__':
    cmd, a = sys.argv[1], sys.argv[2:]
    if cmd == 'run':
        series(a[0], a[1], a[2], a[3], ROUNDS, SPARE, 1)
        verdict(a[3], a[1], a[2])
    elif cmd == 'smoke':           # arm "same" is a copy of base's binaries: a pair needs two names
        series(a[0], 'base', 'same', a[1], dict.fromkeys(ROUNDS, 1), dict.fromkeys(ROUNDS, 0), 0.05)
        print('SMOKE, no figures')
    elif cmd == 'verdict':
        verdict(*a)
    else:
        selftest()
