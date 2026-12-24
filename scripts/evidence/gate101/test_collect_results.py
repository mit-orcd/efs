#!/usr/bin/env python3
"""Test of collect_results.py on made-up part directories: passed, NOTRUN, failed, trial, and a cut-off result (must be failed)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect_results as c

def mk(root, name, log, result):
    d = os.path.join(root, name); os.makedirs(d)
    if log is not None:
        open(os.path.join(d, 'log.txt'), 'w').write(log)
    if result is not None:
        open(os.path.join(d, 'result.txt'), 'w').write(result)
    return d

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
    full = c.with_missing([got['ok']], ['p1', 'p9'])
    assert [r['part'] for r in c.with_missing([dict(got['ok'], part='p7a')], ['p7a', 'p7b'])][1:] == ['p7b'], 'p7a alone must not satisfy p7b'
    miss = [r for r in full if r['part'] == 'p9']
    assert miss and miss[0]['status'] == 'failed' and miss[0]['why'] == 'no result for this part', full
    assert c.group_status([got['ok']]) == {'p1': 'passed'}
    print('SELF-CHECK PASS: passed, NOTRUN, failed, trial, and three cut-off or missing results (read as failed)')
    return 0

if __name__ == '__main__':
    sys.exit(run())
