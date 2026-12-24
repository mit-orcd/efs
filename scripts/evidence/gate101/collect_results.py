#!/usr/bin/env python3
"""Collect the gate's part results into one table.

usage: collect_results.py DIR [DIR ...]   (each DIR is a part's run directory: result.txt and log.txt)
       collect_results.py --self-check    (runs the test on made-up files)

A part passes only if result.txt has a RESULT line with status "passed" and "(rc 0" in it.
A missing, cut-off or unreadable result.txt is "failed (incomplete)": a cut-off file never reads as passed.
Output: one table row per part, columns part, commit, host, status, rc, trial, minutes, counts, ignored, notrun.
Exit 0 only when every part passed; 1 otherwise.
"""
import os, re, sys, tempfile

RESULT_RE = re.compile(r'^RESULT (\S+) (\S+) (passed|failed|NOTRUN)(?: (.*))?$')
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

EXPECTED = ['p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7a', 'p7b', 'p7c', 'p7d', 'p7e', 'p8', 'p8b', 'p9']   # p6 is p6a..p6e; p7 by letter

def group_of(part):
    """p6a -> p6; p8b stays p8b; p1 -> p1."""
    m = re.match(r'^(p\d+)[a-e]$', part)
    return m.group(1) if m and part not in ('p8b',) else part

def with_missing(rows, expected):
    """A part with no result counts as failed: its row says so."""
    seen = {n for r in rows if r['part'] != '?' for n in (r['part'], group_of(r['part']))}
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

def main(argv):
    if argv == ['--self-check']:
        import test_collect_results
        return test_collect_results.run()
    if not argv:
        print(__doc__); return 2
    rows = with_missing([collect_one(d) for d in argv], EXPECTED)
    print(table(rows))
    return 0 if all(v == 'passed' for v in group_status(rows).values()) else 1

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
