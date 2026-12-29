#!/usr/bin/env python3
"""Collect the gate's part results into one table.

usage: collect_results.py [--trial] [--carried PART=OLD,NEW ...] DIR [DIR ...]
       (each DIR is a part's run directory: result.txt and log.txt)
       collect_results.py --self-check    (runs the test on made-up files)

A part passes only if result.txt has a RESULT line with status "passed" and "(rc 0" in it.
A missing, cut-off or unreadable result.txt is "failed (incomplete)": a cut-off file never reads as passed.
Output: one table row per part, columns part, commit, host, status, rc, trial, minutes, counts, ignored, notrun.
Part 1's "passed, ... M NOTRUN to be covered" is passed only when each of its M "COUNT p1-notrun:" commands passes in
p1b or p1c at the same commit, or stands on the NOTRUN list of docs/how-it-works/release-gate-101.md.
A part's TRIAL row fails unless --trial is given. All rows must carry one commit; a part carried over from another
commit (src, include and tests the same) is named with --carried, and printed.
Exit 0 only when every part passed; 1 otherwise.
"""
import argparse, os, re, sys, tempfile

# every part is expected by its own name: a missing one reads as failed. A split part is one more name here.
PARTS = 'p1 p1b p1c p2 p3 p4 p5 p6a p6b p6c p6d p6e p7a p7b p7c p7d p7e p7f p7g p8 p8b p8c p9 p10a p10b p10c'.split()
GATE_PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../docs/how-it-works/release-gate-101.md')
TOCOVER_RE = re.compile(r'^(?:.*?, )?(\d+) NOTRUN to be covered')

RESULT_RE = re.compile(r'^RESULT (\S+) (\S+) (passed|failed|NOTRUN),?(?: (.*))?$')
RC_RE = re.compile(r' \(rc (\d+), (\d\d):(\d\d)\)(?: log \S+)?$')
HEADER_RE = re.compile(r'\bhost (\S+)\b.*?\((\d\d):(\d\d)\)|\((\d\d):(\d\d)\).*?\bhost (\S+)')
START_RE = re.compile(r'\((\d\d):(\d\d)\)')

def _read(path):
    try:
        with open(path, errors='replace') as f:
            return f.read()
    except OSError:
        return None

def _minutes(a, b):
    return ((b[0] * 60 + b[1]) - (a[0] * 60 + a[1])) % 1440

def collect_one(d):
    row = dict(dir=d, part='?', commit='?', host='?', status='failed', rc=None, trial=False,
               minutes=None, counts=[], ignored=[], notrun=[], why='')
    log = _read(os.path.join(d, 'log.txt')) or ''
    start = None
    for line in log.splitlines():
        if line.startswith('gate101 ') and start is None:
            m = START_RE.search(line)
            if m:
                start = (int(m.group(1)), int(m.group(2)))
            h = re.search(r'\bhost (\S+)', line)
            if h:
                row['host'] = h.group(1)
        if line.startswith('COUNT') or re.match(r'^COUNT\b', line.strip()):
            row['counts'].append(line.strip())
        if '(ignored)' in line:
            row['ignored'].append(line.strip())
        if 'NOTRUN' in line and not line.startswith('RESULT'):
            row['notrun'].append(line.strip())
    res = _read(os.path.join(d, 'result.txt'))
    if res is None:
        row['why'] = 'no result.txt'
        return row
    rline = None
    for line in res.splitlines():
        if line.startswith('RESULT '):
            rline = line
    if rline is None:
        row['why'] = 'no RESULT line (cut off or not finished)'
        return row
    body = rline.strip()
    rcm = RC_RE.search(body)
    if rcm:
        rc, hh, mm = rcm.group(1), rcm.group(2), rcm.group(3)
        body = body[:rcm.start()]
    else:
        rc = hh = mm = None
    m = RESULT_RE.match(body)
    if not m:
        row['why'] = 'RESULT line cut off or unreadable: ' + rline.strip()[:120]
        return row
    part, commit, status, reason = m.groups()
    row.update(part=part, commit=commit)
    reason = reason or ''
    if 'TRIAL, rows not checked' in reason:
        row['trial'] = True
        reason = reason.replace('TRIAL, rows not checked', '')
    if status == 'NOTRUN':
        row['notrun'].append(reason.strip())
    if rc is None:
        row['why'] = 'RESULT line without rc'
        row['status'] = 'failed'
        return row
    row['rc'] = int(rc)
    if start is not None and hh is not None:
        row['minutes'] = _minutes(start, (int(hh), int(mm)))
    if status == 'passed' and int(rc) == 0:
        row['status'] = 'passed'
        tc = TOCOVER_RE.match(reason.strip())
        if tc:   # not passed until cover() has found every one of the commands
            row.update(status='failed', tocover=int(tc[1]), why=reason.strip())
        row['uncovered'] = re.findall(r'^COUNT p1-notrun: (.+?)\s*$', log, re.M)
    elif status == 'NOTRUN' or int(rc) == 3:
        row['status'] = 'NOTRUN'
    else:
        row['status'] = 'failed'
        row['why'] = reason.strip() or 'rc %s' % rc
    return row

def table(rows):
    cols = ['part', 'commit', 'host', 'status', 'rc', 'trial', 'minutes', 'counts', 'ignored', 'notrun', 'why']
    out = ['| ' + ' | '.join(cols) + ' |', '|' + '---|' * len(cols)]
    for r in rows:
        out.append('| ' + ' | '.join([
            str(r['part']), str(r['commit']), str(r['host']), r['status'],
            '' if r['rc'] is None else str(r['rc']), 'yes' if r['trial'] else 'no',
            '' if r['minutes'] is None else str(r['minutes']),
            '; '.join(r['counts']), str(len(r['ignored'])) + ' lines' if r['ignored'] else '0',
            '; '.join(r['notrun']), r['why']]) + ' |')
    return '\n'.join(out)

# assignments that may differ between a NOTRUN command and the line that covers it: where it runs and how many at once
FREE_ENV = {'TMPDIR', 'EFS_STORE_ROOT', 'EFS_MOUNT_ROOT', 'EFS_TEST_JOBS', 'EFS_SAN_JOBS'}

def _key(cmd):
    """The command with its arguments and every environment assignment outside FREE_ENV; the interpreter's path may differ."""
    m = re.match(r'^(?:env )?((?:[A-Za-z_]\w*=\S* )*)(?:(?:\S*/)?python3?[\d.]* )?(.*)$', cmd.strip())
    kept = sorted(a for a in m[1].split() if a.split('=', 1)[0] not in FREE_ENV)
    # part 1c's one item with a private tool: PATH and CPATH may add exactly valgrind 3.28.0's bin and include (release
    # page), for this command only (tech lead)
    if m[2] == 'tests/test_rdma_memcheck.py':
        env = dict(a.split('=', 1) for a in kept)
        vg = re.fullmatch(r'(/[^:\s]*/\.local/valgrind-3\.28\.0)/include', env.get('CPATH', ''))
        if vg and env.get('PATH', '').startswith(vg[1] + '/bin:'):
            kept = [a for a in kept if a.split('=', 1)[0] not in ('PATH', 'CPATH')]
    return ' '.join(kept + [m[2]])

def _differs(cmd, other):
    """True when two commands of one key are not written with the same assignments (only FREE_ENV's can differ)."""
    env = lambda c: sorted(re.findall(r'(?<!\S)[A-Za-z_]\w*=\S*(?= )', c.split('tests/', 1)[0]))
    return env(cmd) != env(other)

def listed(page=GATE_PAGE):
    """Part 1's commands on the committed NOTRUN list, as written there."""
    text = _read(page) or ''
    body = text.split('## NOTRUN allowed', 1)[-1].split('\n## ', 1)[0] if '## NOTRUN allowed' in text else ''
    return {c for c, part in re.findall(r'^\| `([^`]+)`[^|]*\| (\w+) \|', body, re.M) if part == '1'}

def items(d):
    """(status, command) of each item a part 1b or 1c run printed."""
    out = []
    for line in (_read(os.path.join(d, 'p1b-lines.txt')) or '').splitlines():
        m = re.match(r'^(PASS|FAIL|NOTRUN) \d+ \S+ (.+?) \(', line)
        if m:
            out.append((m[1], m[2]))
    k136 = []   # p1c runs it until three passes: one item, and a run that did not reach its state does not count
    for line in (_read(os.path.join(d, 'p1c-summary.txt')) or '').splitlines():
        m = re.match(r'^(\S+) (PASS|FAIL|NOTRUN) (.+?) \|', line)
        if m and m[1].startswith('k136-'):
            k136.append((m[2], m[3]))
        elif m:
            out.append((m[2], m[3]))
    if k136:
        s = [x for x, _ in k136]
        out.append(('FAIL' if 'FAIL' in s else 'PASS' if s.count('PASS') >= 3 else 'NOTRUN', k136[0][1]))
    return out

def cover(rows, allowed=None, notes=None):
    """Turns part 1's "to be covered" into passed, or leaves it failed and names what is not covered.
    notes gets every pair that covers although its FREE_ENV assignments differ."""
    allowed = listed() if allowed is None else allowed
    notes = [] if notes is None else notes
    for r in rows:
        cmds = r.pop('uncovered', [])
        want = r.pop('tocover', None)
        if r['part'] != 'p1' or (want is None and not cmds):
            continue
        if (want or 0) != len(cmds):
            r.update(status='failed', why=f'RESULT says {want or 0} NOTRUN to cover, the log names {len(cmds)}')
            continue
        have = [i for o in rows if o['part'] in ('p1b', 'p1c') and o['commit'] == r['commit'] and o['rc'] is not None
                for i in items(o['dir'])]
        left = []
        for cmd in cmds:
            same = [(s, c) for s, c in have if _key(c) == _key(cmd)]
            on_list = [c for c in allowed if _key(c) == _key(cmd)]
            ran = bool(same) and all(s == 'PASS' for s, _ in same)
            if not ran and not on_list:
                left.append(cmd)
                continue
            for other in ([c for _, c in same] if ran else on_list)[:1]:
                if _differs(cmd, other):
                    notes.append(f'covered with other assignments: {cmd} <- {other}')
        if left:
            r.update(status='failed', why=f'{len(left)} of {len(cmds)} NOTRUN not covered: ' + '; '.join(left))
        else:
            r.update(status='passed', why=r['why'] + f'; all {len(cmds)} covered')
    return rows

def group_of(part):
    """p6a -> p6, p10b -> p10; p1b, p1c and p8b are parts of their own."""
    m = re.match(r'^(p6|p7|p10)[a-e]$', part)
    return m[1] if m else part

# 1.0.2: a cell dropped because part 1 runs the same command (tech lead, Dec 28). It comes back, as a part without a
# result, unless part 1 passed and the run directory's own files show that very command ran with rc 0 and no NOTRUN.
DROPPED = {'p6a': 'python3 tests/test_k22_leader_admission.py',
           'p6d': 'python3 tests/test_k109_stalled_member_unmount.py'}

def dropped(rows):
    """Adds a passed row for a dropped cell that was not run and that part 1's run covers."""
    p1 = [r for r in rows if r['part'] == 'p1' and r['status'] == 'passed']
    for part, cmd in DROPPED.items():
        if not p1 or any(r['part'] == part for r in rows):   # a cell that ran is judged by its own result
            continue
        read = lambda f: (_read(os.path.join(p1[0]['dir'], 'src', f)) or '').splitlines()
        ran = [f for f in (l.split('\t') for l in read('timings.tsv')) if len(f) > 3 and f[3] == cmd]
        if ran and all(f[2] == '0' for f in ran) and not any(l.startswith('NOTRUN') and cmd in l
                                                            for l in read('summary.txt')):
            rows.append(dict(p1[0], part=part, rc=None, minutes=None, counts=[], ignored=[], notrun=[],
                             why=f'dropped: part 1 passed {cmd}'))
    return rows

def with_missing(rows, expected):
    """A part with no result counts as failed: its row says so."""
    seen = {r['part'] for r in rows if r['part'] != '?'}
    for name in expected:
        if name not in seen:
            rows.append(dict(dir='-', part=name, commit='?', host='?', status='failed', rc=None, trial=False,
                             minutes=None, counts=[], ignored=[], notrun=[], why='no result for this part'))
    return rows

def group_status(rows):
    """A group passes only if every row in it passed."""
    out = {}
    for r in rows:
        g = group_of(r['part'])
        out[g] = 'passed' if (out.get(g, 'passed') == 'passed' and r['status'] == 'passed') else 'failed'
    return out

def gate_rules(rows, trial_ok, carried):
    """What only a gate run may pass: no trial row, and one commit. carried: {part: (old, gate commit)}, named by hand."""
    notes = []
    for r in rows:
        old, new = carried.get(r['part'], (None, None))
        if r['commit'] == old:
            notes.append(f"carried: {r['part']} ran on {old}, counted for {new}")
            r['commit'] = new
        if r['trial'] and r['status'] == 'passed' and not trial_ok:
            r.update(status='failed', why='trial, not a gate run')
    return notes

def commits(rows):
    got = {}
    for r in rows:
        if r['commit'] != '?':
            got.setdefault(r['commit'], []).append(r['part'])
    return got

def main(argv):
    if argv == ['--self-check']:
        import test_collect_results
        return test_collect_results.run()
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument('--trial', action='store_true')
    ap.add_argument('--carried', action='append', default=[], metavar='PART=OLD,NEW')
    ap.add_argument('dirs', nargs='*')
    a = ap.parse_args(argv)
    if not a.dirs:
        print(__doc__); return 2
    carried = {part: tuple(v.split(',')) for part, v in (x.split('=', 1) for x in a.carried)}
    rows = [collect_one(d) for d in a.dirs]
    notes = gate_rules(rows, a.trial, carried)   # before cover(): it asks for p1b and p1c at part 1's commit
    rows = with_missing(dropped(cover(rows, notes=notes)), PARTS)
    if a.trial:
        print('TRIAL collection, not the gate')
    print('\n'.join(notes + [table(rows)]))
    got = commits(rows)
    if len(got) > 1:
        print('FAILED: parts at different commits: ' + '; '.join(f'{c}: {" ".join(p)}' for c, p in got.items()))
    return 0 if len(got) == 1 and all(v == 'passed' for v in group_status(rows).values()) else 1

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
