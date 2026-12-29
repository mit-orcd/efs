#!/usr/bin/env python3
"""Test of collect_results.py on made-up part directories: passed, NOTRUN, failed, trial, and a cut-off result (must be failed)."""
import contextlib, io, os, re, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect_results as c
HERE = os.path.dirname(os.path.abspath(__file__))

def mk(root, name, log, result):
    d = os.path.join(root, name); os.makedirs(d)
    if log is not None:
        open(os.path.join(d, 'log.txt'), 'w').write(log)
    if result is not None:
        open(os.path.join(d, 'result.txt'), 'w').write(result)
    return d

C = 'abc123def456'

def part(root, name, status, rc, log='', files={}, commit=C):
    """A run directory with the RESULT line common.sh writes."""
    d = mk(root, f'{name}-{len(os.listdir(root))}', f'gate101 {name} tests commit {commit} (10:00) host h store /s\n' + log,
           f'RESULT {name} {commit} {status} (rc {rc}, 10:31) log /home/x/{name}\n')
    for f, text in files.items():
        open(os.path.join(d, f), 'w').write(text)
    return c.collect_one(d)

def real_lines(root):
    assert c.PARTS[:3] == ['p1', 'p1b', 'p1c'] and {'p6a', 'p6e', 'p7a', 'p7e', 'p10c'} <= set(c.PARTS)
    for name in c.PARTS:
        for status, rc, want in (('passed', 0, 'passed'), ('passed TRIAL, rows not checked', 0, 'passed'),
                                 ('failed', 1, 'failed'), ('NOTRUN lines NOTRUN: see log.txt', 3, 'NOTRUN')):
            r = part(root, name, status, rc)
            assert (r['part'], r['status']) == (name, want), (name, status, r)
        cut = c.collect_one(mk(root, f'{name}-cut', '', f'RESULT {name} {C} passed (rc 0, 10:'))
        assert cut['status'] == 'failed', cut
        # a line with no "(rc N" (compat101's and takeover.sh's old form) is never a pass
        old = c.collect_one(mk(root, f'{name}-old', '', f'RESULT {name} {C} passed (10:31) log /x\n'))
        assert old['status'] == 'failed', old
    r = part(root, 'p3', 'passed allowed: tsan_tsd_destructor NOTRUN (gcc 11.5 does not show the case)', 0)
    assert r['status'] == 'passed', r
    r = part(root, 'p7e', 'NOTRUN needs the VM, asked of Mike (K508)', 3)
    assert r['status'] == 'NOTRUN', r
    for letter in 'abcdefg':   # one part 7 letter missing
        rows = [part(root, 'p7' + x, 'passed', 0) for x in 'abcdefg' if x != letter]
        gone = [x['part'] for x in c.with_missing(rows, c.PARTS) if x['part'].startswith('p7') and x['status'] == 'failed']
        assert gone == ['p7' + letter], (letter, gone)
    assert [x['part'] for x in c.with_missing([part(root, 'p1', 'passed', 0)], c.PARTS) if x['part'] == 'p1b'] == ['p1b']

    # part 1's NOTRUN cover
    one, two, lst = 'python3 tests/test_one.py --arm', 'python3 tests/test_two.py', 'python3 tests/test_cluster_stop.py'
    assert 'tests/test_cluster_stop.py' in c.listed(), c.listed()
    def judge(cmds, status, b=None, cc=None, count=None, bc=C):
        log = ''.join(f'COUNT p1-notrun: {x}\n' for x in cmds)
        rows = [part(root, 'p1', status.format(len(cmds) if count is None else count), 0, log)]
        if b:
            rows.append(part(root, 'p1b', 'passed', 0, files={'p1b-lines.txt': b}, commit=bc))
        if cc:
            rows.append(part(root, 'p1c', 'passed', 0, files={'p1c-summary.txt': cc}))
        return c.cover(rows)[0]
    form = 'passed, {} NOTRUN to be covered'
    k388 = 'passed, 900 passed, 1 known red K388, {} NOTRUN to be covered'
    bl = 'PASS 07 fault python3 tests/test_one.py --arm (exit 0, 3 s)\n'
    cl = 'plain-0 PASS python3 tests/test_two.py | \n'
    for f in (form, k388):
        r = judge([one, two, lst], f, b=bl, cc=cl)
        assert r['status'] == 'passed' and 'all 3 covered' in r['why'], r
    assert judge([two], form, cc=cl)['status'] == 'passed'          # covered by p1c
    assert judge([lst], form)['status'] == 'passed'                 # on the committed list
    r = judge([one, two], form, cc=cl)                              # covered nowhere
    assert r['status'] == 'failed' and 'test_one' in r['why'] and 'test_two' not in r['why'], r
    assert judge([two], form, b=bl)['status'] == 'failed'           # p1c missing
    run = lambda i, s: f'k136-{i} {s} python3 tests/test_k136_removed_parent.py | \n'
    k = ['python3 tests/test_k136_removed_parent.py']
    assert judge(k, form, cc=run(1, 'PASS') + run(2, 'NOTRUN') + run(3, 'PASS') + run(4, 'PASS'))['status'] == 'passed'
    assert judge(k, form, cc=run(1, 'PASS') + run(2, 'NOTRUN') + run(3, 'PASS'))['status'] == 'failed'
    assert judge([two], form, cc=cl.replace('PASS', 'NOTRUN'))['status'] == 'failed'
    assert judge([one], form, b=bl, bc='0' * 12)['status'] == 'failed'   # p1b of another commit
    assert judge([two], form, cc=cl, count=2)['status'] == 'failed'      # a line short
    assert judge([two], 'passed', cc=cl)['status'] == 'failed'      # a plain "passed" beside NOTRUN lines disagrees
    r = judge([], k388)
    assert r['status'] == 'passed' and 'K388' in r['why'], r
    k535 = 'passed, 900 passed, 1 known red K388, 1 known red K535, {} NOTRUN to be covered'
    r = judge([two], k535, cc=cl)
    assert r['status'] == 'passed' and 'K535' in r['why'] and 'all 1 covered' in r['why'], r
    assert judge([two], k535)['status'] == 'failed'
    # the whole command: another arm of the same test file covers nothing
    arm = 'plain-0 PASS python3 tests/test_two.py --recovery | \n'
    assert judge(['python3 tests/test_two.py --concurrent'], form, cc=arm)['status'] == 'failed'
    assert judge(['python3 tests/test_cluster_stop.py --other'], form)['status'] == 'failed'
    # an assignment changes what runs: only FREE_ENV's may differ, and such a pair is printed
    for var in ('EFS_TRANSPORT=rdma', 'EFS_FAULT_X=1', 'EFS_X=1'):
        assert judge([f'{var} {two}'], form, cc=cl)['status'] == 'failed', var
        assert judge([two], form, cc=cl.replace('PASS ', f'PASS env {var} '))['status'] == 'failed', var
        assert judge([f'{var} {two}'], form, cc=cl.replace('PASS ', f'PASS env {var} '))['status'] == 'passed', var
    assert judge(['EFS_TRANSPORT=tcp ' + lst], form)['status'] == 'failed'   # the list's line has no transport
    rows = [part(root, 'p1', form.format(1), 0, f'COUNT p1-notrun: TMPDIR=/a {two}\n'),
            part(root, 'p1c', 'passed', 0, files={'p1c-summary.txt': cl.replace('PASS ', 'PASS TMPDIR=/b ')})]
    said = []
    assert c.cover(rows, notes=said)[0]['status'] == 'passed' and said and 'TMPDIR=/b' in said[0], said
    assert judge([f'/usr/bin/python3 tests/test_two.py'], form, cc=cl)['status'] == 'passed'
    vg = 'env PATH={0}/bin:/usr/bin CPATH={0}/include '
    good = '/home/x/.local/valgrind-3.28.0'
    mem = 'python3 tests/test_rdma_memcheck.py'
    line = lambda env, cmd: f'plain-9 PASS {env}{cmd} | \n'
    rows = [part(root, 'p1', form.format(1), 0, f'COUNT p1-notrun: {mem}\n'),
            part(root, 'p1c', 'passed', 0, files={'p1c-summary.txt': line(vg.format(good), mem)})]
    said = []
    assert c.cover(rows, notes=said)[0]['status'] == 'passed' and said and good in said[0], (rows[0], said)
    assert judge([mem], form, cc=line(vg.format('/opt/valgrind'), mem))['status'] == 'failed'     # another directory
    assert judge([two], form, cc=line(vg.format(good), two))['status'] == 'failed'                # another command
    assert judge([mem], form, cc=line(f'env PATH=/opt/bin:{good}/bin:/usr/bin CPATH={good}/include ', mem))['status'] == 'failed'
    gate_rules(root)

def whole(root, **change):
    """Every part passed at one commit, except those named: part=(status, commit). -> main()'s exit code and text."""
    d = os.path.join(root, f'whole{len(os.listdir(root))}'); os.makedirs(d)
    args = [part(d, p, *((change[p][0], 0) if p in change else ('passed', 0)), commit=change.get(p, (0, C))[1])['dir']
            for p in c.PARTS]
    return args

def main_of(args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = c.main(args)
    return rc, out.getvalue()

def gate_rules(root):
    assert main_of(whole(root))[0] == 0
    trial = whole(root, p3=('passed TRIAL, rows not checked', C))
    rc, out = main_of(trial)
    assert rc == 1 and 'trial, not a gate run' in out, out
    rc, out = main_of(['--trial'] + trial)
    assert rc == 0 and out.startswith('TRIAL collection'), out
    old = '0' * 12
    mixed = whole(root, p2=('passed', old))
    rc, out = main_of(mixed)
    assert rc == 1 and f'{old}: p2' in out, out
    rc, out = main_of(['--carried', f'p2={old},{C}'] + mixed)
    assert rc == 0 and f'carried: p2 ran on {old}' in out, out

# The NOTRUN rows of the node9901 trial of da5cbf70750a (Dec 24). The first two were marks on passing tests' own text and
# are gone; every other one has to be covered by a command the part scripts hold, or by the committed list.
TRIAL_NOTRUN = ['python3 tests/test_gate101_scripts.py', 'python3 tests/test_fault_linked.py tests/faults/units/libefs.a'] + [
    'python3 tests/' + t for t in (
        'test_efs_build.py', 'test_readindex_pair.py', 'test_cluster_stop.py', 'test_rdma_memcheck.py',
        'test_host_outbox.py', 'test_kv_key_prefix.py', 'test_k252_mounted.py', 'test_k249_close_slot_put.py',
        'test_k236_cross_mount.py --recovery --unknown-outcome --idle-requests --fenced-resume --fenced-barrier',
        'test_k236_cross_mount.py --concurrent-shared-writes', 'test_raft_ack_window.py', 'test_sanitizer_gate.py',
        'test_stage_evict_lru.py')] + ['./tests/test_declaration_gate', './tests/test_rdma_xprt'] + [
    './tests/test_rdma_segmented ' + m for m in 'normal interrupt tcp-violation deadline burst burst-asym churn'.split()]


def trial_cover(extra=()):
    """{command: where it is covered} for the trial's rows, from p1c.sh, run_fault_gate.py's list and the gate page."""
    top = os.path.join(HERE, '..', '..', '..')
    p1c = open(os.path.join(HERE, 'p1c.sh')).read()
    in_1c = re.findall(r'^        "((?:python3 |\./)tests/[^"]+)"', p1c, re.M)
    in_1c += re.findall(r'item_run "[^"]+" \S+ "((?:python3 |env [^"]*python3 )tests/[^"]+)"', p1c)
    listing = subprocess.check_output([sys.executable, 'tests/test_fault_gate_list.py', '--list'], cwd=top, text=True)
    gate = open(os.path.join(top, 'scripts/run_fault_gate.py')).read()
    in_1b = listing.split('\n') + re.findall(r'^PLAIN = "([^"]+)"', gate, re.M)
    key = lambda c: c[c.index('tests/'):].strip() if 'tests/' in c else None
    where, listed = {}, {key(c) for c in c.listed()}
    for cmd in TRIAL_NOTRUN[2:] + list(extra):
        where[cmd] = ('1c' if key(cmd) in map(key, in_1c) else '1b' if key(cmd) in map(key, in_1b)
                      else 'list' if key(cmd) in listed else None)
    assert 'python3 tests/test_faults_env_ignored.py' in in_1b, '1b lost the plain control'
    return where


def dropped_cells(root):
    """6a and 6d may stay away only when part 1's own files show their command passed."""
    a, d = c.DROPPED['p6a'], c.DROPPED['p6d']
    def go(timings, summary='TOTAL 2 FAIL 0 NOTRUN 0 STATUS PASS'):
        args = [x for x in whole(root) if not os.path.basename(x).startswith(('p6a-', 'p6d-'))]
        p1 = next(x for x in args if os.path.basename(x).startswith('p1-'))
        os.makedirs(os.path.join(p1, 'src'))
        open(os.path.join(p1, 'src/timings.tsv'), 'w').write('index\tseconds\trc\tcommand\tbudget\n' + timings)
        open(os.path.join(p1, 'src/summary.txt'), 'w').write(summary + '\n')
        return main_of(args)
    ok = f'1\t2.0\t0\t{a}\t\n2\t3.0\t0\t{d}\t\n'
    rc, out = go(ok)
    assert rc == 0 and out.count('dropped: part 1 passed') == 2, out
    for back in (go(f'2\t3.0\t0\t{d}\t\n'),                          # the line is not there
                 go(ok.replace(f'0\t{a}', f'1\t{a}')),                  # it failed
                 go(ok, f'NOTRUN 1 {a} needs a fault build'),            # it was a NOTRUN with rc 0
                 go(ok.replace(a, a + ' slow'))):                        # another command
        assert back[0] == 1 and back[1].count('dropped: part 1 passed') == 1 and 'no result for this part' in back[1], back

def run():
    root = tempfile.mkdtemp(prefix='collect-')
    head = 'gate101 p1 tests commit abc123def456 (10:00) host node9901 store /data1/10/x\n'
    dirs = {
        'ok': mk(root, 'ok', head + 'COUNT p1: 1234 passed\n(ignored) test_x.py rc 2\n',
                 'RESULT p1 abc123def456 passed (rc 0, 10:31) log /x\n'),
        'notrun': mk(root, 'notrun', head + 'NOTRUN cell needs a fault build\n',
                     'RESULT p1 abc123def456 NOTRUN cell needs a fault build (rc 3, 10:05) log /x\n'),
        'failed': mk(root, 'failed', head + 'COUNT p1: 1230 passed 4 failed\n',
                     'RESULT p1 abc123def456 failed a test failed (rc 1, 11:02) log /x\n'),
        'trial': mk(root, 'trial', head, 'RESULT p1 abc123def456 passed TRIAL, rows not checked (rc 0, 10:20) log /x\n'),
        'cut': mk(root, 'cut', head + 'COUNT p1: 600 passed\n',
                  'RESULT p1 abc123def456 passed (rc 0, 10:2'),          # cut in the middle of the RESULT line
        'nores': mk(root, 'nores', head + 'COUNT p1: 600 passed\n', None),  # no result file at all
        'nolast': mk(root, 'nolast', head + 'COUNT p1: 600 passed\n', ''),  # empty result file
    }
    got = {k: c.collect_one(d) for k, d in dirs.items()}
    expect = {'ok': 'passed', 'notrun': 'NOTRUN', 'failed': 'failed', 'trial': 'passed',
              'cut': 'failed', 'nores': 'failed', 'nolast': 'failed'}
    bad = [(k, got[k]['status'], v) for k, v in expect.items() if got[k]['status'] != v]
    assert not bad, bad
    assert got['ok']['minutes'] == 31 and got['ok']['counts'] and got['ok']['ignored'], got['ok']
    assert got['trial']['trial'] is True and got['trial']['status'] == 'passed'
    assert got['notrun']['notrun'] and got['failed']['why'] == 'a test failed', got
    assert got['cut']['status'] == 'failed' and got['cut']['why'], got['cut']
    rows = [got[k] for k in dirs]
    t = c.table(rows)
    assert t.count('\n') == len(rows) + 1, t
    assert c.main([]) == 2
    miss = [r for r in c.with_missing([got['ok']], ['p1', 'p9']) if r['part'] == 'p9']
    assert miss and miss[0]['status'] == 'failed' and miss[0]['why'] == 'no result for this part', miss
    assert c.group_status([got['ok']]) == {'p1': 'passed'}
    real_lines(root)
    dropped_cells(root)
    where = trial_cover()
    assert len(TRIAL_NOTRUN) == 24 and all(where.values()), [k for k, v in where.items() if not v]
    assert trial_cover(['./tests/test_new_thing'])['./tests/test_new_thing'] is None
    print('SELF-CHECK PASS: passed, NOTRUN, failed, trial, and three cut-off or missing results (read as failed)')
    return 0

if __name__ == '__main__':
    if sys.argv[1:] == ['--trial-cover']:
        for cmd, part_ in trial_cover().items():
            print('%-4s %s' % (part_, cmd))
        sys.exit(0)
    sys.exit(run())
