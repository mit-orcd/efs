#!/usr/bin/env python3
"""K689: the run page's time table, from the parts' own run directories. Nothing runs again for it.

usage: run_table.py DIR [DIR ...]      (each DIR is a part's run directory: times.txt, result.txt, log.txt, {a,t}san.out)
       run_table.py --self-check
times.txt holds "<epoch> start|end <part> <host>" (gate101/common.sh). A time that is not there is "not recorded".
For a sanitizer list, the 20 slowest entries with their seconds, from its PASS/FAIL lines."""
import os, re, sys, tempfile, time
from collect_results import collect_one, _read

ENTRY = re.compile(r'^(?:PASS|FAIL|NOTRUN) (\S+?):? .*\((\d+)s\)\s*$|^(?:PASS|FAIL|NOTRUN) (\S+) \((\d+)s\)\s*$', re.M)


def slowest(text, n=20):
    got = [(int(m[2] or m[4]), m[1] or m[3]) for m in ENTRY.finditer(text)]
    return sorted(got, key=lambda x: (-x[0], x[1]))[:n]


def one(d):
    r = collect_one(d)
    at = {}
    for line in (_read(os.path.join(d, 'times.txt')) or '').splitlines():
        f = line.split()
        if len(f) == 4 and f[1] in ('start', 'end') and f[0].isdigit():
            at[f[1]] = int(f[0])
            r['part'], r['host'] = f[2], f[3]
    clock = lambda k: time.strftime('%m-%d %H:%M:%S', time.localtime(at[k])) if k in at else 'not recorded'
    mins = str(round((at['end'] - at['start']) / 60)) if len(at) == 2 else 'not recorded'
    result = r['status'] + ('' if r['rc'] is None else ' (rc %d)' % r['rc'])
    return '| %s | %s | %s | %s | %s | %s |' % (r['part'], r['host'], clock('start'), clock('end'), mins, result)


def main(dirs):
    print('| part | host | start | end | min | result |\n|---|---|---|---|---|---|')
    for d in dirs:
        print(one(d))
    for d in dirs:
        for mode in ('asan', 'tsan'):
            text = _read(os.path.join(d, mode + '.out'))
            if text:
                print('\n20 slowest %s entries:\n\n| s | entry |\n|---|---|' % mode)
                for s, name in slowest(text):
                    print('| %d | %s |' % (s, name))


def self_check():
    assert slowest('PASS a (3s)\nFAIL b: 2 reports (40s)\nnoise (9s)\nPASS c (7s)\n', 2) == [(40, 'b'), (7, 'c')]
    with tempfile.TemporaryDirectory() as d:
        assert one(d).count('not recorded') == 3
        for name, text in (('times.txt', '1000 start p2 fcstor006\n1600 end p2 fcstor006\n'),
                           ('result.txt', 'RESULT p2 abc passed (rc 0, 10:10) log x\n')):
            with open(os.path.join(d, name), 'w') as f:
                f.write(text)
        row = one(d)
        assert '| p2 | fcstor006 |' in row and '| 10 | passed (rc 0) |' in row, row
    print('run_table self-check: PASS')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-check']:
        self_check()
    elif sys.argv[1:]:
        main(sys.argv[1:])
    else:
        sys.exit(__doc__)
