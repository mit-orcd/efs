#!/usr/bin/env python3
"""K475 take-over on distinct hosts: the part that runs on the mount host, and the judge of what it saw.

  takeover_cell.py run JSON_OF_ARGUMENTS      on the client: polls, holds one follower's drive, writes result.json
  takeover_cell.py judge RESULT EXTRA         PASS/FAIL/NOTRUN per arm; exit 0 pass, 1 fail, 3 NOTRUN
  takeover_cell.py selfcheck                  the judge on canned good and bad data, no host

The hang is the fault build's EFS_FAULT_RECV_PERSIST_FILE: the member's thread that stores received Raft entries
stops in front of its write while the file holds PAUSE, and writes <file>.entered with its pid. Its other threads
answer on. All times here are this host's clock. tests/live/k475_silent_live.py is the same case on one host.
"""
import json, os, re, subprocess, sys, threading, time

SETTLE = 4          # s after the hold is entered before a miss counts (the bound under test is 2 s)
HELD = 60           # s of one poll a second
MIN_HELD_POLLS = 30
MIN_HELD_WRITES = 20


def mgmt(binary, verb, ep):
    try:
        p = subprocess.run([binary, verb, ep], capture_output=True, text=True, timeout=30)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        return -1, 'efs-mgmt %s %s: no answer in 30 s' % (verb, ep)


def ok_full(rc, out):
    return rc == 0 and 'Cluster state: OK' in out and 'Protection: full' in out


def run(a):
    binary, eps, mnt, hold_dir = a['mgmt'], a['endpoints'], a['mount'], a['hold_dir']
    hosts = a['hosts']                                   # endpoint address -> host name
    res = {'healthy': [], 'idle_bad': [], 'held': [], 'sparse': [], 'writes': [], 'return': None,
           'follower': None, 'follower_host': None, 'entered': None, 'entered_pid': None, 'released': None}

    def status(ep):
        rc, out = mgmt(binary, 'status', ep)
        return {'t': time.time(), 'rc': rc, 'out': out}

    def until_ok(ep, timeout):
        end = time.time() + timeout
        while True:
            s = status(ep)
            if ok_full(s['rc'], s['out']) or time.time() > end:
                return s
            time.sleep(0.5)

    until_ok(eps[0], 60)
    time.sleep(3)
    res['healthy'] = [status(e) for e in eps]
    end = time.time() + a.get('idle', 60)
    while time.time() < end:
        s = status(eps[0])
        if not ok_full(s['rc'], s['out']):
            res['idle_bad'].append(s)
        time.sleep(5)

    stop = threading.Event()

    def writer():
        d = os.path.join(mnt, a['dir'])
        os.makedirs(d, exist_ok=True)
        i = 0
        while not stop.is_set():
            start, err = time.time(), None
            try:
                fd = os.open(os.path.join(d, 'f%d' % i), os.O_CREAT | os.O_WRONLY, 0o644)
                try:
                    os.write(fd, b'k475' * 1024)
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError as e:
                err = str(e)
            res['writes'].append({'start': start, 'end': time.time(), 'err': err})
            i += 1
            stop.wait(0.2)

    w = threading.Thread(target=writer, daemon=True)
    w.start()
    hold = None
    try:
        time.sleep(3)
        s = status(eps[0])
        nodes = {int(n): ip for n, ip in re.findall(r'node (\d+): ([\d.]+):\d+', s['out'])}
        leads = {int(n): x != 'none' for n, x in re.findall(r'node (\d+): leads (.*)', s['out'])}
        f = next((n for n in sorted(nodes) if n in leads and not leads[n]), None)
        if f is None:
            res['note'] = 'no member leads no group: ' + s['out'][-600:]
            return res
        others = [e for e in eps if e.split(':')[0] != nodes[f]]
        res['follower'], res['follower_host'] = f, hosts[nodes[f]]
        hold = os.path.join(hold_dir, 'hold-' + res['follower_host'])
        with open(hold, 'w') as fh:
            fh.write('PAUSE\n')
        end = time.time() + 20
        while time.time() < end:
            try:
                with open(hold + '.entered') as fh:
                    res['entered_pid'] = int(fh.read().split()[0])
                res['entered'] = time.time()
                break
            except (OSError, IndexError, ValueError):
                time.sleep(0.2)
        if res['entered'] is None:
            return res
        end = res['entered'] + HELD
        while time.time() < end:
            s = status(others[0])
            s['raft'] = [mgmt(binary, 'raft-status', e)[1] for e in others]
            res['held'].append(s)
            time.sleep(1)
        for _ in range(4):
            time.sleep(5)
            res['sparse'].append(status(others[0]))
        res['released'] = time.time()
        with open(hold, 'w') as fh:
            fh.write('')
        res['return'] = until_ok(others[0], 40)
    finally:
        if hold:
            with open(hold, 'w') as fh:
                fh.write('')
        stop.set()
        w.join(60)
        res['writer_stuck'] = w.is_alive()
    return res


def standing(held, f):
    """Groups whose leader saw commit move while the follower's match stood: {group: (match, first, last commit)}."""
    seen = {}
    for s in held:
        for text in s.get('raft', []):
            group = None
            for line in text.splitlines():
                g = re.match(r'\s*group (\d+) hosted=1 role=LEADER .*?commit=(\d+)', line, re.I)
                if g:
                    group, commit = int(g.group(1)), int(g.group(2))
                    continue
                if re.match(r'\s*group ', line):
                    group = None
                p = re.match(r'\s*peer %d next=\d+ match=(\d+) ' % (f - 1), line)
                if p and group is not None:
                    seen.setdefault(group, []).append((int(p.group(1)), commit))
    return {g: (v[0][0], v[0][1], v[-1][1]) for g, v in seen.items()
            if len(v) > 1 and len({m for m, _ in v}) == 1 and v[-1][1] > v[0][1]}


def judge(r, x):
    """[(arm, 'PASS'|'FAIL'|'NOTRUN', text)]. x is what the driver read on the member and client hosts."""
    out = []

    def arm(name, ok, text):
        out.append((name, 'PASS' if ok else 'FAIL', text))

    hosts = x.get('member_hosts', [])
    arm('distinct-hosts', len(set(hosts)) == 3 and x.get('client_host') not in hosts, ' '.join(hosts))
    proofs = x.get('proofs', [])
    arm('rdma', len(proofs) == 4 and all(p.startswith('ok ') for p in proofs), '; '.join(proofs) or 'no proof read')
    if r.get('entered') is None:
        out.append(('reached', 'NOTRUN', 'the hold was never entered: ' + r.get('note', 'no .entered file')))
        return out
    f, t0, t1 = r['follower'], r['entered'], r.get('released') or 0
    st = standing([s for s in r['held'] if s['t'] >= t0 + SETTLE], f)
    arm('reached', r.get('entered_pid') == x.get('efsd_pid') and bool(st),
        'held pid %s, efsd pid %s on %s; leader sees node %d match standing while commit moves: %s'
        % (r.get('entered_pid'), x.get('efsd_pid'), r['follower_host'], f, st or 'no group'))
    bad = [s for s in r['healthy'] if not ok_full(s['rc'], s['out'])]
    arm('healthy', len(r['healthy']) == 3 and not bad, 'bad=%d' % len(bad))
    arm('idle', not r['idle_bad'], 'bad polls=%d' % len(r['idle_bad']))

    def degraded(s):
        return (s['rc'] == 1 and 'Cluster state: DEGRADED (3 up' in s['out'] and 'Protection: full' not in s['out']
                and ('Not storing: node %d,' % f in s['out'] or 'Silent member: node %d,' % f in s['out']))

    late = [s for s in r['held'] if s['t'] >= t0 + SETTLE]
    miss = [round(s['t'] - t0) for s in late if not degraded(s)]
    first = next((round(s['t'] - t0, 1) for s in r['held'] if degraded(s)), None)
    arm('named', len(late) >= MIN_HELD_POLLS and not miss,
        'polls=%d after %d s, first naming at %s s, misses at %s' % (len(late), SETTLE, first, miss[:5]))
    arm('named-sparse', len(r['sparse']) == 4 and all(degraded(s) for s in r['sparse']),
        '%d of %d' % (sum(degraded(s) for s in r['sparse']), len(r['sparse'])))
    errs = [w for w in r['writes'] if w['err']]
    during = [w for w in r['writes'] if not w['err'] and w['start'] >= t0 and w['end'] <= t1]
    arm('writes', len(during) >= MIN_HELD_WRITES and not errs and not r.get('writer_stuck'),
        '%d files fsync()ed under the hold, %d errors %s' % (len(during), len(errs), errs[:2]))
    back = r.get('return')
    arm('return', bool(back) and ok_full(back['rc'], back['out']) and x.get('log_stuck', 0) >= 1
        and x.get('log_again') == x.get('log_stuck'),
        'log lines stores nothing=%s stores again=%s' % (x.get('log_stuck'), x.get('log_again')))
    return out


def verdict(arms):
    for name, v, text in arms:
        print('%s %s: %s' % (v, name, text))
    states = [v for _, v, _ in arms]
    end = 'FAIL' if 'FAIL' in states else 'NOTRUN' if 'NOTRUN' in states else 'PASS'
    print('K475 take-over: %s (%d of %d arms passed)' % (end, states.count('PASS'), len(states)))
    return {'PASS': 0, 'FAIL': 1, 'NOTRUN': 3}[end]


def selfcheck():
    ok = 'Cluster state: OK (3 up, 0 down)\nProtection: full (2+1)\n'
    held = ('Cluster state: DEGRADED (3 up, 0 down)\nNot storing: node 3, no progress for 2 s or more\n'
            'Protection: DEGRADED: node 3 is not up\n')

    def raft(i, match):
        return ('  group 0 hosted=1 role=LEADER leader=0 term=2 commit=%d applied=1 voters=0x7\n'
                '    peer 2 next=8 match=%d inflight=0..0 ack_age=1 match_age=9 image=0\n' % (100 + i, match))

    r = {'healthy': [{'t': 0, 'rc': 0, 'out': ok}] * 3, 'idle_bad': [], 'follower': 3, 'follower_host': 'c',
         'entered': 100.0, 'entered_pid': 7, 'released': 180.0,
         'held': [{'t': 101.0 + i, 'rc': 1, 'out': held, 'raft': [raft(i, 7)]} for i in range(59)],
         'sparse': [{'t': 170, 'rc': 1, 'out': held}] * 4,
         'writes': [{'start': 101.0 + i, 'end': 101.5 + i, 'err': None} for i in range(30)],
         'return': {'t': 182, 'rc': 0, 'out': ok}, 'writer_stuck': False}
    x = {'member_hosts': ['a', 'b', 'c'], 'client_host': 'd', 'proofs': ['ok rdma'] * 4, 'efsd_pid': 7,
         'log_stuck': 1, 'log_again': 1}
    import copy

    def res(change_r=None, change_x=None):
        rr, xx = copy.deepcopy(r), dict(x)
        if change_r:
            change_r(rr)
        xx.update(change_x or {})
        return {n: v for n, v, _ in judge(rr, xx)}

    assert set(res().values()) == {'PASS'}, res()
    assert res(lambda rr: rr.update(entered=None))['reached'] == 'NOTRUN'
    assert res(lambda rr: rr['held'][20].update(rc=0, out=ok))['named'] == 'FAIL'
    assert res(lambda rr: rr['held'][1].update(rc=0, out=ok))['named'] == 'PASS'      # within the settle time
    assert res(lambda rr: rr.update(held=[dict(s, raft=[raft(i, 7 + i)]) for i, s in enumerate(rr['held'])]))['reached'] == 'FAIL'
    assert res(change_x={'efsd_pid': 8})['reached'] == 'FAIL'
    assert res(change_x={'proofs': ['ok rdma'] * 3 + ['UNPROVEN rdma on mlx5_2']})['rdma'] == 'FAIL'
    assert res(change_x={'member_hosts': ['a', 'a', 'c']})['distinct-hosts'] == 'FAIL'
    assert res(lambda rr: rr['writes'][0].update(err='EIO'))['writes'] == 'FAIL'
    assert res(change_x={'log_again': 0})['return'] == 'FAIL'
    assert verdict([('a', 'PASS', ''), ('b', 'NOTRUN', '')]) == 3 and verdict([('a', 'FAIL', '')]) == 1

    # run() itself, with efs-mgmt, the clock bounds and the hang stubbed
    global mgmt, HELD, SETTLE
    import tempfile
    tmp = tempfile.mkdtemp()
    nodes = ''.join('  node %d: 10.0.0.%d:18200  up\n  node %d: leads %s\n' % (n, n, n, 'none' if n == 3 else 'group 0')
                    for n in (1, 2, 3))

    def fake(binary, verb, ep):
        p = os.path.join(tmp, 'hold-c')
        paused = os.path.exists(p) and open(p).read().startswith('PAUSE')
        return (1, held + nodes) if paused else (0, ok + nodes)

    real_sleep = time.sleep
    mgmt, HELD, SETTLE = fake, 1, 0
    def nap(s):
        p = os.path.join(tmp, 'hold-c')
        if os.path.exists(p) and open(p).read().startswith('PAUSE'):    # the member enters its hang
            with open(p + '.entered', 'w') as fh:
                fh.write('7\n')
        real_sleep(min(s, 0.05))
    time.sleep = nap
    try:
        got = run({'mgmt': 'x', 'endpoints': ['10.0.0.%d:18200' % n for n in (1, 2, 3)], 'mount': tmp,
                   'hold_dir': tmp, 'dir': 'w', 'idle': 0.1,
                   'hosts': {'10.0.0.1': 'a', '10.0.0.2': 'b', '10.0.0.3': 'c'}})
    finally:
        time.sleep = real_sleep
    assert got['follower_host'] == 'c' and got['entered_pid'] == 7 and got['held'] and got['return']['rc'] == 0, got
    assert got['writes'] and not any(w['err'] for w in got['writes']) and open(os.path.join(tmp, 'hold-c')).read() == ''
    print('selfcheck ok')
    return 0


def main():
    if sys.argv[1] == 'selfcheck':
        return selfcheck()
    if sys.argv[1] == 'judge':
        with open(sys.argv[2]) as a, open(sys.argv[3]) as b:
            return verdict(judge(json.load(a), json.load(b)))
    a = json.loads(sys.argv[2])
    res = run(a)
    with open(a['result'] + '.part', 'w') as fh:
        json.dump(res, fh)
    os.rename(a['result'] + '.part', a['result'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
