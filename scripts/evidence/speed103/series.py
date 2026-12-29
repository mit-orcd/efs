#!/usr/bin/env python3
"""Drive the 1.0.3 comparison from the Mac. The five hosts are held alone by the caller first.
usage: series.py run SERIES BASE_ARM CAND_ARM OUT.jsonl     six pairs a transport, one spare, stops at 2 h 45 min
       series.py smoke SERIES OUT.jsonl                     one TCP and one RDMA pair of arm base against itself, 1/20
       series.py verdict OUT.jsonl
       series.py selftest
One command per look: a run's client part is started in a screen, the Mac sleeps its expected time, then looks."""
import json, statistics, subprocess, sys, time

ORCD = '/Users/mike/git/efs/.claude/coord-scripts/orcd'
H, R = '~/efs/speed103-c60d', '/data1/02/speed103-c60d'
MEMBERS = ['fcstor007', 'fcstor008', 'fcstor009']
LIMIT = 165 * 60
GAIN = ('cached', 'read-', 'random')
WIDE = ('unlink', 'small')       # slower only below 0.95; 0.95 to 0.97 is not decided
EXPECT = {'tcp': 420, 'rdma': 220}


def orcd(host, cmd):
    r = subprocess.run([ORCD, host, cmd], capture_output=True, text=True, timeout=600)
    return r.returncode, r.stdout + r.stderr


def one_run(series, rnd, t, arm, scale, out):
    run = f'{series}/{t}-{rnd}-{arm}'
    born, result, proof = None, None, []
    try:
        for i, h in enumerate(MEMBERS, 1):
            rc, text = orcd(h, f'{H}/host.sh member {i} {t} {run} {arm}')
            assert rc == 0, f'{h}: {text[-300:]}'
            born = born or text.split()[-1]
        client = f'{R}/{run}/client.out'
        rc, text = orcd('fcstor004', f'mkdir -p {R}/{run} && screen -dmS s103 bash -c "timeout 900 python3 {H}/speed.py '
                        f'{run} {arm} {t} {born} {scale} > {client} 2>&1; echo DONE >> {client}"')
        assert rc == 0, text[-300:]
        if t == 'tcp':             # the second mount of the shared-mode cells
            rc, text = orcd('fcstor005', f'mkdir -p {R}/{run} && screen -dmS h103 bash -c "timeout 900 python3 '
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
            proof.append(orcd(h, f'{H}/host.sh stop {t} {run} {arm}')[1].split())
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


def judge(cell, ratios):
    if len(ratios) < 6:
        return 'NOTRUN', None
    ratios = ratios[:6]
    med = statistics.median(ratios)
    if cell.startswith(GAIN) and med >= 1.03 and sum(x > 1 for x in ratios) >= 5:
        return 'GAIN', med
    if cell.startswith(WIDE):
        return ('SLOWER' if med < 0.95 else 'not decided' if med < 0.97 else 'not slower'), med
    return ('SLOWER' if med < 0.97 else 'not slower'), med


def verdict(out, base, cand):
    rows = [json.loads(line) for line in open(out)]
    for t in ('tcp', 'rdma'):
        got = pairs(rows, t, base, cand)
        for cell in (got[0][0] if got else []):
            ratios = [c[cell] / b[cell] for b, c in got]
            v, med = judge(cell, ratios)
            sides = [statistics.median(p[i][cell] for p in got) for i in (0, 1)]
            seen = [[x['requests'][cell] for x in rows if x['t'] == t and x['arm_name'] == arm and not x['bad']
                     and cell in x.get('requests', {})] for arm in (base, cand)]
            if seen[0] and seen[1]:
                med2 = lambda i, f: statistics.median(f(q) for q in seen[i])
                print(f'{t} {cell} requests (counted repeat), base | cand: session '
                      f'{med2(0, lambda q: q["session"]):.0f} | {med2(1, lambda q: q["session"]):.0f}, GETATTR per 1000 '
                      f'reads {med2(0, lambda q: 1000 * q["getattr"] / q["reads"]):.1f} | '
                      f'{med2(1, lambda q: 1000 * q["getattr"] / q["reads"]):.1f}')
            if cell.startswith(WIDE):
                print('  (in the 1.0.2 guard the same build differed from itself by up to 5 % in unlink and small files)')
            print(f'{t} {cell}: {v}, median {med and f"{med:.3f}"}; base {sides[0]:.0f} cand {sides[1]:.0f} /s; ratios '
                  + ' '.join(f'{x:.3f}' for x in ratios))


def series(name, base, cand, out, rounds, spare, scale):
    t0 = time.time()
    open(out, 'a').close()
    for rnd in range(1, rounds + spare + 1):
        for t in ('tcp', 'rdma'):
            rows = [json.loads(line) for line in open(out)] if rnd > 1 else []
            if rnd > rounds and len(pairs(rows, t, base, cand)) >= rounds:
                continue
            for arm in (base, cand) if rnd % 2 else (cand, base):
                if time.time() - t0 > LIMIT:
                    print('STOPPED at 2 h 45 min', flush=True)
                    return
                try:
                    one_run(name, rnd, t, arm, scale, out)
                except (AssertionError, subprocess.TimeoutExpired) as e:      # one lost run, not the series
                    print(f'{name}/{t}-{rnd}-{arm}: lost: {e}', flush=True)


def selftest():
    assert judge('cached1', [1.04] * 6)[0] == 'GAIN' and judge('create1', [1.04] * 6)[0] == 'not slower'
    assert judge('cached1', [1.04] * 4 + [0.9] * 2)[0] == 'not slower'
    assert judge('create1', [0.96] * 6)[0] == 'SLOWER' and judge('unlink1', [0.96] * 6)[0] == 'not decided'
    assert judge('small16', [0.94] * 6)[0] == 'SLOWER' and judge('stat1', [1] * 5)[0] == 'NOTRUN'
    rows = [{'t': 'tcp', 'bad': [], 'round': 1, 'arm_name': a, 'cells': {'x': v}} for a, v in (('b', 2), ('c', 3))]
    assert pairs(rows, 'tcp', 'b', 'c') == [({'x': 2}, {'x': 3})] and not pairs(rows, 'rdma', 'b', 'c')
    print('selftest: PASS')


if __name__ == '__main__':
    cmd, a = sys.argv[1], sys.argv[2:]
    if cmd == 'run':
        series(a[0], a[1], a[2], a[3], 6, 1, 1)
        verdict(a[3], a[1], a[2])
    elif cmd == 'smoke':           # arm "same" is a copy of base's binaries: a pair needs two names
        series(a[0], 'base', 'same', a[1], 1, 0, 0.05)
        print('SMOKE, no figures')
    elif cmd == 'verdict':
        verdict(*a)
    else:
        selftest()
