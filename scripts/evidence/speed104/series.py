#!/usr/bin/env python3
"""Drive the 1.0.4 comparison from the Mac. The five hosts are held alone by the caller first.
usage: series.py run SERIES BASE_ARM CAND_ARM OUT.jsonl     16 TCP and 6 RDMA pairs, spares 2 and 1, stops at 4 h 30 min
       series.py smoke SERIES OUT.jsonl                     one pair of each kind of arm base against itself, 1/20
       series.py stat SERIES OUT.jsonl CALLS                six TCP pairs of base against itself, stat1 only
       series.py verdict OUT.jsonl
       series.py selftest
A run's client part is started in a screen, the Mac sleeps its expected time, then one call waits on the host for its end
(at most 540 s, at most twice). The next run starts only when "host.sh stop" has answered on all three members."""
import json, statistics, subprocess, sys, time

ORCD = '/Users/mike/git/efs/.claude/coord-scripts/orcd'
H, R = '~/efs/speed104-d253', '/data1/05/speed104-d253'
MEMBERS = ['fcstor007', 'fcstor008', 'fcstor009']
LIMIT = 270 * 60
ROUNDS = {'tcp': 16, 'rdma': 6}
SPARE = {'tcp': 2, 'rdma': 1}
EXPECT = {'tcp': 270, 'rdma': 150}


class Ended(Exception):
    pass


def orcd(host, cmd):
    r = subprocess.run([ORCD, host, cmd], capture_output=True, text=True, timeout=600)
    return r.returncode, r.stdout + r.stderr


def stop_members(cmd, call=orcd, sleep=time.sleep):
    """"host.sh stop" on all three members, its words for each. A member that gives no answer is asked three times,
    60 s apart; then the series ends, after the others were asked too."""
    got, silent = [], []
    for h in reversed(MEMBERS):
        for attempt in range(3):
            if attempt:
                sleep(60)
            try:
                text = call(h, cmd)[1]
            except subprocess.TimeoutExpired:
                continue
            if 'proof ' in text:
                got.append(text.split())
                break
        else:
            silent.append(h)
    if silent:
        raise Ended(f'no answer to host.sh stop from {", ".join(silent)}')
    return got


def one_run(series, rnd, t, arm, scale, out, only=''):
    run = f'{series}/{t}-{rnd}-{arm}'
    born, result, proof = None, None, []
    try:
        for i, h in enumerate(MEMBERS, 1):
            rc, text = orcd(h, f'{H}/host.sh member {i} {t} {run} {arm}')
            assert rc == 0, f'{h}: {text[-300:]}'
            born = born or text.split()[-1]
        client = f'{R}/{run}/client.out'
        rc, text = orcd('fcstor004', f'mkdir -p {R}/{series} && mkdir {R}/{run} && screen -dmS s104 bash -c "timeout 900 '
                        f'python3 {H}/speed.py {run} {arm} {t} {born} {scale} {only} > {client} 2>&1; echo DONE >> {client}"')
        assert rc == 0, text[-300:]
        if t == 'tcp':             # the second mount of the shared-mode cells
            rc, text = orcd('fcstor005', f'mkdir -p {R}/{run} && screen -dmS h104 bash -c "timeout 900 python3 '
                            f'{H}/speed.py hold {run} {arm} {t} > {R}/{run}/hold.out 2>&1"')
            assert rc == 0, text[-300:]
        time.sleep(120 if only else EXPECT[t] if scale == 1 else 240)
        for _ in range(2):
            text = orcd('fcstor004', f"timeout 540 bash -c 'until grep -q ^DONE {client}; do sleep 2; done'; "
                        f'grep -E "^(RESULT|DONE)|Error|assert" {client} | tail -4')[1]
            if 'DONE' in text:
                break
        for line in text.splitlines():
            if line.startswith('RESULT '):
                result = json.loads(line[7:])
        if not result:
            print(f'{run}: no RESULT: {text[-600:]}', flush=True)
    finally:
        proof = stop_members(f'{H}/host.sh stop {t} {run} {arm}')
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
    """(word, median, resolution). Resolution = 2 x 1.25 x sd / sqrt(N) of this run's own ratios. SLOWER below 1 minus
    the larger of 0.03 and the resolution; a resolution over 0.03 never says "not slower". GAIN: median at least 1.03
    with 5 of 6 rounds above 1."""
    if len(ratios) < max(rounds, 2):
        return 'NOTRUN', None, None
    ratios = ratios[:rounds]
    med = statistics.median(ratios)
    res = 2 * 1.25 * statistics.stdev(ratios) / len(ratios) ** 0.5
    if med >= 1.03 and 6 * sum(x > 1 for x in ratios) >= 5 * rounds:
        return 'GAIN', med, res
    if med < 1 - max(0.03, res):
        return 'SLOWER', med, res
    return (f'not resolved, resolution {100 * res:.1f} %' if res > 0.03 else 'not slower'), med, res


def verdict(out, base, cand):
    rows = [json.loads(line) for line in open(out)]
    for t in ROUNDS:
        got = pairs(rows, t, base, cand)
        for cell in (got[0][0] if got else []):
            ratios = [c[cell] / b[cell] for b, c in got if b[cell]]
            v, med, res = judge(ratios, ROUNDS[t])
            extra = '' if res is None or v.startswith('not resolved') else f', resolution {100 * res:.1f} %'
            sides = [statistics.median(p[i][cell] for p in got) for i in (0, 1)]
            print(f'{t} {cell}: {v}, median {med and f"{med:.3f}"}{extra}; base {sides[0]:.0f} cand {sides[1]:.0f} /s; '
                  'ratios ' + ' '.join(f'{x:.3f}' for x in ratios))
            for arm in (base, cand):
                seen = [x['requests'][cell] for x in rows if x['t'] == t and x['arm_name'] == arm and not x['bad']
                        and cell in x.get('requests', {})]
                if seen:
                    print(f'  {arm} counted: ' + ', '.join(f'{k} {statistics.median(q[k] for q in seen):.0f}' for k in seen[0]))
        if t == 'tcp':            # stat() per run, in time order, with what the mount's host looked like
            for x in rows:
                if x['t'] == t and any(c.startswith('stat') for c in x['cells']):
                    print(f'  {x["run"]} started {x.get("started")}: ' + ', '.join(
                        f'{c} {x["cells"][c]:.0f} {x.get("host", {}).get(c)}' for c in x['cells'] if c.startswith('stat')))
        if t == 'rdma' and got:          # K671: eight files of one directory against one shared file, within each build
            for i, arm in enumerate((base, cand)):
                q = [p[i]['read-onedir'] / p[i]['read-shared'] for p in got]
                print(f'rdma {arm}: eight files / shared file, median {statistics.median(q):.3f}')


def series(name, base, cand, out, rounds, spare, scale, only=''):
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
                    one_run(name, rnd, t, arm, scale, out, only)
                except Ended as e:
                    print(f'ENDED: {e}; cells that lack their rounds are NOTRUN', flush=True)
                    return
                except (AssertionError, subprocess.TimeoutExpired) as e:      # one lost run, not the series
                    print(f'{name}/{t}-{rnd}-{arm}: lost: {e}', flush=True)


def selftest():
    word = lambda r, n=6: judge(r, n)[0]
    assert word([1.04] * 6) == 'GAIN' and word([1.04] * 4 + [0.99] * 2) == 'not slower'
    assert word([1.04] * 14 + [0.99] * 2, 16) == 'GAIN' and word([1.04] * 13 + [0.99] * 3, 16) == 'not slower'
    assert word([0.96] * 6) == 'SLOWER' and word([0.97] * 6) == 'not slower' and word([1] * 5) == 'NOTRUN'
    assert word([0.9, 1.1] * 3) == 'not resolved, resolution 11.2 %'        # noisy: never "not slower"
    assert word([0.9, 1.0] * 3).startswith('not resolved')                 # median 0.95 inside a 5.6 % resolution
    assert word([0.75, 0.95] * 3) == 'SLOWER'                              # a large loss still shows
    rows = [{'t': 'tcp', 'bad': [], 'round': 1, 'arm_name': a, 'cells': {'x': v}} for a, v in (('b', 2), ('c', 3))]
    assert pairs(rows, 'tcp', 'b', 'c') == [({'x': 2}, {'x': 3})] and not pairs(rows, 'rdma', 'b', 'c')
    said = {'fcstor007': ['', 'proof 1 1'], 'fcstor008': ['proof 1 1'], 'fcstor009': ['ssh: no route', None, '']}
    waits = []

    def stub(h, cmd):
        text = said[h].pop(0)
        if text is None:
            raise subprocess.TimeoutExpired(cmd, 600)
        return 0, text
    try:
        stop_members('stop', stub, waits.append)
        raise AssertionError('a silent member did not end the series')
    except Ended as e:
        assert 'fcstor009' in str(e) and 'fcstor007' not in str(e) and waits == [60, 60, 60] and not any(said.values())
    said = {h: ['proof 2 1'] for h in MEMBERS}
    assert stop_members('stop', stub, waits.append) == [['proof', '2', '1']] * 3
    print('selftest: PASS')


if __name__ == '__main__':
    cmd, a = sys.argv[1], sys.argv[2:]
    if cmd == 'run':
        series(a[0], a[1], a[2], a[3], ROUNDS, SPARE, 1)
        verdict(a[3], a[1], a[2])
    elif cmd == 'smoke':           # arm "same" is a copy of base's binaries: a pair needs two names
        series(a[0], 'base', 'same', a[1], dict.fromkeys(ROUNDS, 1), dict.fromkeys(ROUNDS, 0), 0.05)
        print('SMOKE, no figures')
    elif cmd == 'stat':            # a length for stat1, from 1.0.3 alone: does it resolve 3 % within 16 rounds
        series(a[0], 'base', 'same', a[1], {'tcp': 6}, {'tcp': 0}, 1, f'stat1:{int(a[2])}')
        got = pairs([json.loads(line) for line in open(a[1])], 'tcp', 'base', 'same')
        res = judge([c['stat1'] / b['stat1'] for b, c in got], 6)[2]
        print('NOTRUN: fewer than six pairs' if res is None else
              f'stat1 {a[2]} calls: resolution at 16 rounds {100 * res * (6 / 16) ** 0.5:.1f} %')
    elif cmd == 'verdict':
        verdict(*a)
    else:
        selftest()
