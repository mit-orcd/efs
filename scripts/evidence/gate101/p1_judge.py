#!/usr/bin/env python3
"""Part 1's verdict from make_test_summary.sh's summary.txt and cmds.txt.

usage: p1_judge.py TREE OUTDIR
K62 and K234 are judged by name; K234's test runs again while its trigger is not reached, ten tries in all. Every other
NOTRUN is printed as `COUNT p1-notrun: <command>` for the collector to compare with parts 1b, 1c and the committed list,
and OUTDIR/tocover.txt holds what the RESULT line says after "passed, " (M NOTRUN to be covered), so it is never a plain
"passed". K388's command alone may be red, with K388's assertion lines and no other text in its log. It is never counted among the
passes: RESULT then reads "N passed, 1 known red K388, M NOTRUN to be covered". K535's `race 20` is the second such
command, red only with its one outcome: a round with no start left alive, and the restart after it refused.
On a host named fcstor*, test_k122_same_chunk.py over its 1.00 s bound alone, content and replicas PASS and no call
failed, is a reading (K213): printed, named in RESULT, never counted among the passes.
Exit 0 passed, 1 failed. make_test_summary.sh's exit 3 is no failure by itself."""
import ast
import re
import socket
import subprocess
import sys

K62, K234, TRIES = 'tests/test_k062_shrink_regrow.py', 'tests/test_k190_unmount_hold.py', 10
K388 = 'python3 tests/test_k211_turn_content.py'   # known red (freeze page, wave 1954)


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


def k388(log):
    """The log's one failure is K388's: bytes of B short, or A's bytes differing, in the `past` shape's files."""
    rows = log.strip().split('\n')
    if (rows[:3] != ['$ ' + K388, '# exit 1', 'Traceback (most recent call last):'] or not rows[-1].startswith('AssertionError: (')
            or not all(r.startswith(' ') for r in rows[3:-1])):
        return False
    try:
        shape, what, listed = ast.literal_eval(rows[-1][len('AssertionError: '):])
        entries = ast.literal_eval(listed)
    except (ValueError, SyntaxError, TypeError):
        return False

    def known(e):
        m = re.fullmatch(r'f\d+: (\d+) bytes of B for (\d+), 0 unknown', e)
        return int(m[1]) < int(m[2]) if m else bool(re.fullmatch(r"f\d+: A's bytes at \d+ differ", e))

    return (shape, what) == ('past', 'bad file') and bool(entries) and all(known(e) for e in entries)


K535 = 'python3 tests/test_k432_k425_mounted.py race 20'   # known red (fable, Dec 24): in 1.0 too, repair after the cut


def k535(log):
    """The log's one failure is K535's: both starts of a round ended and the path they left does not mount again."""
    rows = log.strip().split('\n')
    while rows and rows[-1].startswith('kept store '):
        rows.pop()
    first = re.fullmatch(r'FAIL round \d+: want one mounted and one refused: alive \[\], dead rc \[(0, 1|1, 0)\]',
                         rows[2] if len(rows) > 6 else '')
    if not first:
        return False
    one = 'a' if first[1] == '1, 0' else 'b'   # the start that ended with rc 1; alive [] lists a, then b
    said = re.compile(rf'refusal {one} \(rc 1\): (\d{{4}}-\d\d-\d\dT[\d:.]+Z )?'   # efs-fuse stamps its log lines
                      r'efs-fuse: cannot establish safe-stop control channel')
    return (rows[:2] == ['$ ' + K535, '# exit 1'] and any(said.fullmatch(r) for r in rows[3:5])
            and bool(re.search(r'test_k432_k425_mounted\.py", line \d+, in cell_race$', rows[-3]))
            and rows[-2:] == ['    assert up(p, mnt)', 'AssertionError']
            and sum('FAIL' in r for r in rows) == 1 and log.count('Traceback') == 1
            and not any(x in log for x in ('Sanitizer', 'runtime error:', 'core dumped', 'NOTRUN')))


KNOWN = {K388: ('K388', k388), K535: ('K535', k535)}


def k122(log):
    """The longest call in seconds, when the 1.00 s bound is the log's only failure and the run is whole; else None."""
    rows = log.split('\n')
    over = [m for r in rows if (m := re.fullmatch(r'longest call (\d+\.\d+)s, bound 1\.00s \(.*\): FAIL', r))]
    whole = (len(over) == 1 and sum('FAIL' in r for r in rows) == 1 and 'replicas identical: PASS' in rows
             and any(r.startswith('final content check: PASS ') for r in rows)
             and any(' EIO=0 other_errors=0 ' in r for r in rows)
             and not any(x in log for x in ('Traceback', ' failed: ', ' failed (', ' acknowledged ', 'NOTRUN')))
    return over[0][1] if whole else None


def judge(summary, cmds_text, rerun, read_log=lambda path: '', host_name=''):
    """(lines to print, exit code, NOTRUN commands left to cover). rerun(n) runs K234's test alone and returns (rc, output)."""
    cmds, lines, bad, failed, notrun = commands(cmds_text), [], [], set(), set()
    over, host, red, readings = False, [], set(), set()
    rows = summary.split('\n')
    head = rows[0] if rows else ''
    lines.append(f'COUNT p1: {head or "no summary"}')
    for row in rows[1:]:
        f = row.split('\t')
        if f[0] == 'NOTRUN' and len(f) > 1:
            notrun.add(int(f[1]))
            host.append(f[-1] == 'host limit')
        elif f[0] == 'OVERBUDGET':
            over = True
        elif f[0].isdigit() and len(f) > 2:
            failed.add(int(f[0]))
            row_id, known = KNOWN.get(f[2], (None, None))
            if known and f[1] == '1' and known(read_log(f[-1])):
                lines.append(f'COUNT p1-known-red: {row_id} {f[2]}')
                red.add((int(f[0]), row_id))
            elif (host_name.startswith('fcstor') and 'tests/test_k122_same_chunk.py' in f[2] and f[1] == '1'
                  and (took := k122(read_log(f[-1])))):
                lines.append(f'COUNT p1-reading: k122 reading on {host_name}: longest call {took} s, bound 1.00 s, '
                             f'not judged here, K213 ({f[2]})')
                readings.add(int(f[0]))
            else:
                bad.append(f'failed: {f[2]}')
    if not head.startswith('TOTAL ') or head.startswith('TOTAL 0 ') or not cmds:
        bad.append('no full run: ' + (head or 'no summary.txt'))
    elif 'STATUS FAIL' in head and not failed:
        bad.append('the run failed with no failed command: ' + head)

    if over and host and all(host):   # as before: over budget keeps a run with only host limits from COMPLETE
        bad.append('over budget, and every NOTRUN is a host limit: the run is INCOMPLETE')

    def at(name):
        return {i for i, c in enumerate(cmds) if name in c}

    k62, k234 = at(K62), at(K234)
    v = 'PASS' if k62 and not k62 & (failed | notrun) else 'FAIL'
    lines.append(f'COUNT K62 {v} ({K62})')
    if v == 'FAIL':
        bad.append('K62')
    v, n, reran = 'PASS', 1, 0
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
                v, reran = 'PASS', 1
    lines.append(f'COUNT K234 {v} (try {n} of at most {TRIES}; {K234})')
    if v != 'PASS':
        bad.append('K234')
    others = sorted(notrun - k62 - k234)
    lines += [f'COUNT p1-notrun: {cmds[i] if i < len(cmds) else "index %d not in cmds.txt" % i}' for i in others]
    lines += [f'p1 judge: {b}' for b in bad]
    phrase = f'{len(others)} NOTRUN to be covered' if others else ''
    if (red or readings) and not bad:   # the summary's head was checked above: TOTAL N ...
        passed = int(head.split()[1]) - len(failed) - len(notrun) + reran
        named = [f'{sum(r == row_id for _, r in red)} known red {row_id}' for row_id in sorted({r for _, r in red})]
        named += [f'{len(readings)} K122 reading'] if readings else []
        phrase = ', '.join([f'{passed} passed', *named, f'{len(others)} NOTRUN to be covered'])
    if phrase and not bad:
        lines.append(f'COUNT p1-result: {phrase}')
    return lines, 1 if bad else 0, '' if bad else phrase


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

    lines, code, phrase = judge(read('summary.txt'), read('cmds.txt'), rerun, read,
                                socket.gethostname().split('.')[0])
    print('\n'.join(lines))
    if phrase:
        with open(f'{outdir}/tocover.txt', 'w') as f:
            f.write(phrase + '\n')
    return code


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
