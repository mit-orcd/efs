#!/usr/bin/env python3
"""K256: one posix_suite test on seven mounts at once, both metadata leaders forced onto one member.

seven_filter.py --work DIR --filter TEST [--leader 1] [--split] [--timeout-s 30]
Run from a built tree with EFS_STORE_ROOT set. Prints one JSON line: each mount's result of the test (PASS / FAIL and
the detail), the seconds the seven took, and from the members' logs the REPORT publications that ended BUSY, the
longest publication, and the clients' degraded acknowledgements. --split puts group 2 on the next member.
Exit 0 means seven complete results, including diagnostic FAIL cases. Inspect verdict for test success.
A missing, skipped, ambiguous or inconsistent child makes the capture INCOMPLETE and exits nonzero.
"""
import json, re, subprocess, sys, time
from contextlib import redirect_stdout
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402

a = h.parse(__doc__, lambda p: [p.add_argument('--filter', required=True),
                                p.add_argument('--leader', type=int, default=1),
                                p.add_argument('--split', action='store_true'),
                                p.add_argument('--timeout-s', default='30')])
env = h.base_env(a)
c = h.cluster(a, 'k256', [1, 2, 3], env)
res = a.work / 'results'
res.mkdir()
row = dict(verdict='INCOMPLETE')


def result(path, mount, child):
    """Check the single-case final snapshot written by posix_suite.flush_tsv."""
    try:
        text = path.read_text()
        if not text.endswith('\n'):
            raise ValueError('unterminated suite snapshot')
        lines = text.splitlines()
        header, suite, selected, columns, data, summary, end = lines
        if not (re.fullmatch(r'# posix-suite host=\S+ mnt=' + re.escape(str(mount.absolute())) +
                             r' \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', header)
                and suite == '# suite=all' and selected == '# select\t' + a.filter
                and columns == 'test\tresult\tdetail' and end == '# complete'):
            raise ValueError('unexpected selection, mount or incomplete snapshot')
        name, status, detail = data.split('\t', 2)
        if name != a.filter or not name or status not in ('PASS', 'FAIL', 'SKIP', 'NOTRUN'):
            raise ValueError('wrong test or status')
        child.update(status=status, detail=detail)
        counts = ' '.join(f'{s}={int(status.lower() == s)}' for s in ('pass', 'fail', 'skip', 'notrun'))
        if not re.fullmatch('# summary ' + counts + r' total=1 dur=\d+\.\d', summary):
            raise ValueError('inconsistent summary')
        if status not in ('PASS', 'FAIL') or child['exit'] != int(status == 'FAIL'):
            raise ValueError(f"{status} with exit {child['exit']}")
        return status + (' ' + detail if detail else '')
    except (OSError, ValueError) as exc:
        child.setdefault('error', str(exc))
        return 'NO-RESULT'


def collect(mounts):
    children, procs = [], []
    row.update(test=a.filter, children=children, results=[])
    start = time.monotonic()
    for m in mounts:
        path = res / f'{m.path.name}.tsv'
        child = dict(mount=m.path.name, tsv=str(path), exit=None)
        children.append(child)
        try:
            proc = subprocess.Popen([sys.executable, str(h.ROOT / 'tests/posix/posix_suite.py'),
                                     str(m.path), '--suite', 'all', '--filter', a.filter, '--jobs', '1',
                                     '--timeout-s', a.timeout_s, '--results', str(path)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            procs.append((proc, child))
        except OSError as exc:
            child['error'] = str(exc)
    for proc, child in procs:
        try:
            child['exit'] = proc.wait()
        except OSError as exc:
            child['error'] = str(exc)
    row['seconds'] = time.monotonic() - start
    for m, child in zip(mounts, children):
        row['results'].append(result(Path(child['tsv']), m.path, child))


def body():
    h.form(c, [1, 2, 3], quota='16G')
    want = (a.leader, a.leader % 3 + 1 if a.split else a.leader)
    for group, member in zip((0, 2), want):
        h.place_leaders(c, member, groups=(group,))
    found = c.leader_placement(1)
    by_id = {c.node_id(i): i for i in (1, 2, 3)}
    row.update(asked=want, leaders=(by_id[found[0]], by_id[found[2]]))
    mounts = [h.Mount(c, 1 + k % 3, f'm{k}') for k in range(7)]
    collect(mounts)
    members = ''.join(p.read_text(errors='replace') for p in c.dir.glob('n*.log'))
    clients = ''.join(p.read_text(errors='replace') for p in c.dir.glob('m*.log'))
    ms = [int(x) for x in re.findall(r'report-receipt .* ms=(\d+)', members)]
    row.update(report_busy_unit=len(re.findall(r'report-busy .*phase=unit', members)), longest_report_ms=max(ms or [0]),
               degraded_acks=len(re.findall(r'degraded acknowledgement', clients)),
               fsync_eio=len(re.findall(r'fsync: I/O error', clients)))

    # A completed FAIL is a successful diagnostic capture, never a test PASS.
    if len(row['children']) == 7 and all('error' not in child for child in row['children']):
        row['verdict'] = 'PASS' if all(c['status'] == 'PASS' for c in row['children']) else 'FAIL'
    with redirect_stdout(sys.stderr):
        v.row('capture', row['verdict'] != 'INCOMPLETE', 'seven suite receipts required')


v = h.Verdicts()
code = h.main(body, v, [c])
if code:
    row['verdict'] = 'INCOMPLETE'
print(json.dumps(row), flush=True)
sys.exit(code)
