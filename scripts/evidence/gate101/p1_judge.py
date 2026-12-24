#!/usr/bin/env python3
"""Part 1's verdict from make_test_summary.sh's summary.txt and cmds.txt.

usage: p1_judge.py TREE OUTDIR
K62 and K234 are judged by name; K234's test runs again while its trigger is not reached, ten tries in all. Every other
NOTRUN is printed as `COUNT p1-notrun: <command>` for the collector to compare with parts 1b, 1c and the committed list.
Exit 0 passed, 1 failed, 3 passed except for the NOTRUN commands printed."""
import subprocess
import sys

K62, K234, TRIES = 'tests/test_k062_shrink_regrow.py', 'tests/test_k190_unmount_hold.py', 10


def commands(text):
    """cmds.txt as make_test_summary.sh numbers it: a line ending in a backslash joins the next."""
    out, cur = [], ''
    for line in text.split('\n'):
        cur += (' ' if cur else '') + line.rstrip('\\').strip()
        if not line.endswith('\\'):
            if cur.strip():
                out.append(cur.strip())
            cur = ''
    return out


def judge(summary, cmds_text, rerun):
    """(lines to print, exit code). rerun(n) runs K234's test alone and returns (rc, output)."""
    cmds, lines, bad, failed, notrun = commands(cmds_text), [], [], set(), set()
    rows = summary.split('\n')
    head = rows[0] if rows else ''
    lines.append(f'COUNT p1: {head or "no summary"}')
    for row in rows[1:]:
        f = row.split('\t')
        if f[0] == 'NOTRUN' and len(f) > 1:
            notrun.add(int(f[1]))
        elif f[0].isdigit() and len(f) > 2:
            failed.add(int(f[0]))
            bad.append(f'failed: {f[2]}')
    if not head.startswith('TOTAL ') or head.startswith('TOTAL 0 ') or not cmds:
        bad.append('no full run: ' + (head or 'no summary.txt'))
    elif 'STATUS FAIL' in head and not failed:
        bad.append('the run failed with no failed command: ' + head)

    def at(name):
        return {i for i, c in enumerate(cmds) if name in c}

    k62, k234 = at(K62), at(K234)
    v = 'PASS' if k62 and not k62 & (failed | notrun) else 'FAIL'
    lines.append(f'COUNT K62 {v} ({K62})')
    if v == 'FAIL':
        bad.append('K62')
    v, n = 'PASS', 1
    if not k234 or k234 & failed:
        v = 'FAIL'
    elif k234 & notrun:
        v = 'trigger not reached'
        while v == 'trigger not reached' and n < TRIES:
            n += 1
            rc, out = rerun(n)
            if rc not in (0, 77):
                v = 'FAIL'
            elif rc == 0 and 'NOTRUN' not in out:
                v = 'PASS'
    lines.append(f'COUNT K234 {v} (try {n} of at most {TRIES}; {K234})')
    if v != 'PASS':
        bad.append('K234')
    others = sorted(notrun - k62 - k234)
    lines += [f'COUNT p1-notrun: {cmds[i] if i < len(cmds) else "index %d not in cmds.txt" % i}' for i in others]
    lines += [f'p1 judge: {b}' for b in bad]
    return lines, 1 if bad else 3 if others else 0


def main(tree, outdir):
    def read(name):
        try:
            return open(f'{tree}/{name}', errors='replace').read()
        except OSError:
            return ''

    def rerun(n):
        with open(f'{outdir}/k234-{n}.out', 'w') as f:
            try:
                rc = subprocess.run([sys.executable, K234], cwd=tree, stdout=f, stderr=subprocess.STDOUT, timeout=600).returncode
            except subprocess.TimeoutExpired:
                rc = 124
        return rc, open(f'{outdir}/k234-{n}.out', errors='replace').read()

    lines, code = judge(read('summary.txt'), read('cmds.txt'), rerun)
    print('\n'.join(lines))
    return code


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
