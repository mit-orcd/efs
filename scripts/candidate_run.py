#!/usr/bin/env python3
"""Run the candidate run plan once on one built host tree and print a per-row verdict table.

  python3 scripts/candidate_run.py --list [--rows K1,K2 | --groups G,OT]
  python3 scripts/candidate_run.py ... --skip SK,SIT,SIR   (leave groups out; their checks read SKIP)
  python3 scripts/candidate_run.py --dry --src SRC --faults FAULTS --sha SHA --dir DIR [--transport rdma ...]
  python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp [--groups OT,Ha]
  python3 scripts/candidate_run.py --combine DIR [DIR ...] [--ignore DIR:GROUP] [--incomplete-ok]

One DIR is one attempt on one host: empty or absent, outside Git; no resume, rerun or merge. A second attempt is a new DIR.
Every attempt writes every check of every row of the plan to results.tsv: `key:VERDICT`, or `key:SKIP` for a check it did not
run (another transport, a group not selected or not reached); a row not requested is not written at all, and --combine
lists a plan row no attempt has as NOTRUN "in no attempt". --combine reads the directories (each needs a `complete` marker and
results.tsv and groups.tsv matching SHA256SUMS; same commit and plan hash) and judges each check: FAIL if any attempt has FAIL,
else NOTRUN if any has NOTRUN, else PASS; SKIP values do not count, and a check with nothing but SKIP (or nothing left after
--ignore) is NOTRUN. A row is the worst of its checks. --ignore DIR:GROUP leaves one inconclusive (NOTRUN) group of one attempt
out, shown in the table; a FAIL cannot be ignored.
Combine may mix attempts of different hosts and transports and a second attempt of a group. A PASS on a batch label means that
attempt ran every repetition of it, so an ignored ceiling-cut NOTRUN is answered only by such a PASS: read the cut log before
ignoring it, a repetition that hung is in it. --incomplete-ok accepts an interrupted or crashed attempt and folds in its
groups.tsv (a FAIL, or a group left `started`, whose log is scanned for FAIL lines).
Each group of scripts/candidate_groups.tsv runs once in SRC with a ceiling (timeout_s): on a timeout or interrupt the group and
every process it started are killed (SIGTERM, then SIGKILL; a stop request is held back until the record is on disk, then stops the run) and its log is still read. Group verdict:
a `VERDICT <name> FAIL` line, a `VERDICT: FAIL` line, or a failed repetition in an own-run batch is FAIL whatever the exit code
and even after a timeout; an own-run batch cut at its ceiling with no failed repetition is NOTRUN, its cut
labels listed (`CUT at the ceiling:`), and the run exits non-zero. A row on a batch is judged by
the repetitions its `reps` column names (checks `OT/label`; `*` the whole batch; `-` none answers): FAIL if one of them failed,
NOTRUN if one did not run in full or (RDMA) does not show the transport, else PASS. Whatever failed in a group and fails no row
gets a line of its own (`no row: key`) and fails the run; exit 0 PASS, exit 3 or 77 NOTRUN, other exits FAIL; a NOTRUN verdict line, or a batch
repetition that does not show every member and mount on rdma (`proof` @members), is NOTRUN. A row with the gate `SK=memory` also takes
the soak's memory verdict from its o/result.json: FAIL fails the row, an absent one reads NOTRUN, and a NOTRUN whose only reason is the run length does not hold the row (memory_verdict; the coordinator's reading of D68). G (make test-all through scripts/make_test_summary.sh) answers each recipe test of a row from this run's own
timings.tsv and summary.txt (stale ones are deleted first) and only when G finished; --make-test DIR is used only when G is not
run here and DIR/commit names --sha (the operator's word). Q cells answer each row from the gates it names in run.json, or from
the `[ts] gate NAME FAIL` lines of qualify.py's output when it left none; a gate of an RDMA cell needs `transport rdma: rdma on <dev>`,
and no other transport line, from every member and mount of the cell's cluster.json and from every member and mount log the
gate kept, else it is NOTRUN (a gate that failed stays FAIL). A row that names a Q cell without a gate, or a batch without a
repetition, is refused at start. Trees must carry the candidate's build identity, and
their efs-fuse must load the libfuse of scripts/deps/libfuse.version (logs/libfuse.log). results.tsv,
results.md, groups.tsv and SHA256SUMS are rewritten after every group and on interrupt, the `complete` marker last.
Exit 0 when no row is FAIL, no group was cut at its ceiling and the attempt finished.
"""
import argparse
import contextlib
import functools
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'tests'))
from store_root import mount_path  # noqa: E402
FIELDS = ('SRC', 'FAULTS', 'SHA', 'DIR', 'RDMA_DEV', 'RDMA_IP', 'COPY_TO')
GROUP_HEAD = 'group\tstatus\trc\twall_s\tlog\tverdict\tnote\n'
RANK = {'PASS': 0, 'NOTRUN': 1, 'FAIL': 2}
FAIL_LINE = re.compile(r'(?m)^VERDICT:?\s+(?:\S+\s+)?FAIL\b.*')  # `VERDICT K9 FAIL ...` and `VERDICT: FAIL (...)` of tests/sanitizer_check.sh
CELL_FAIL = re.compile(r'(?m)^\[[^\]]*\]\s+gate\s+(\S+)\s+FAIL\b')  # qualify.py: `[ts] gate NAME VERDICT reason`
NOTRUN_LINE = re.compile(r'(?m)^(?:VERDICT\s+\S+\s+NOTRUN\b|NOTRUN\b|[\w .-]{1,60}: NOTRUN\b).*')
SUBLOGS = ('OT', 'OR', 'SIT', 'SIR')  # shortcut: only the own-run batches keep per-command logs under DIR/<group>/; upgrade if another group needs it
SOAKS = ('SK', 'SR')
CELL = re.compile(r'Q\d[TR]')
SAID = re.compile(r'(?:efsd|efs-fuse): transport .*')  # the one line each member and mount start prints (efs_transport_startup)
# the names the harnesses give member and mount logs; NN-name.log is qualify's log of one command
MEMBER_LOG = re.compile(r'(?!\d+-)(?:efsd.*|efs-fuse.*|n\d+|(?:.*-)?mnt(?:-.*)?|(?:.*-)?fuse(?:[A-Z]|-.*)?)\.log')


def table(path):
    """Rows of a TSV as dicts; '#' lines and blank lines are skipped, the first other line is the header."""
    lines = [l for l in Path(path).read_text().splitlines() if l.strip() and not l.startswith('#')]
    head = lines[0].split('\t')
    return [dict(zip(head, l.split('\t'))) for l in lines[1:]]


def worst(vs):
    return max(vs, key=RANK.get, default='NOTRUN')


def put(path, text):
    """Write through a temp file and os.replace, so a reader never sees half a file."""
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(text)
    os.replace(tmp, path)


def read_json(path):
    """The JSON in path, or None when it is absent or malformed (a malformed file is a failed check, never an exception)."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def expand(cmd, a):
    for k in FIELDS:
        cmd = cmd.replace('{' + k + '}', str(getattr(a, k.lower()) or ''))
    return cmd


# ---- answering rows ----------------------------------------------------------------------------------

def make_test_results(d, sha):
    """((command, seconds, rc) lines, failed commands, NOTRUN commands, OVERBUDGET commands) or (None, reason)."""
    d = Path(d)
    if not ((d / 'commit').is_file() and (d / 'commit').read_text().strip() == sha):
        return None, f'make test result in {d} is not for commit {sha[:12]}'
    if not ((d / 'timings.tsv').is_file() and (d / 'summary.txt').is_file()):
        return None, f'no timings.tsv and summary.txt in {d}'
    timed = [l.split('\t') for l in (d / 'timings.tsv').read_text().splitlines()[1:] if l.count('\t') >= 3]
    rest = [l.split('\t') for l in (d / 'summary.txt').read_text().splitlines()[1:]]
    return ([(c, float(sec), int(rc)) for _, sec, rc, c, *_ in timed], [f[2] for f in rest if len(f) > 2 and f[0].isdigit()],
            [f[2] for f in rest if f[0] == 'NOTRUN' and len(f) > 2], [f[4] for f in rest if f[0] == 'OVERBUDGET' and len(f) > 4]), ''


# timings.tsv and summary.txt keep only a command's first line. A recipe test that line cannot name, by what it does hold.
IN_HEAD = {'test_rdma_message': 'efs-rdma-message'}


def head_pattern(t):
    """Matches the recorded first line of the make test-all command that runs test t."""
    return re.compile(rf'(?<![\w])(?:{re.escape(t)}|{re.escape(IN_HEAD.get(t, t))})(?![\w])')


def test_check(t, mt, solid=True):
    if mt[0] is None:
        return f'G/{t}', 'NOTRUN', f'{t}: {mt[1]}', 0.0
    timed, failed, notrun, over = mt[0]
    pat = head_pattern(t)
    hit = [x for x in timed if pat.search(x[0])]
    sec = sum(x[1] for x in hit)
    if any(x[2] for x in hit) or any(pat.search(c) for c in failed):  # a failure listed in summary.txt counts even without a timing line
        return f'G/{t}', 'FAIL', f'{t} failed in the make test result', sec
    if any(pat.search(c) for c in notrun):
        return f'G/{t}', 'NOTRUN', f'{t}: NOTRUN in the make test result', sec
    if not hit:
        return f'G/{t}', 'NOTRUN', f'{t}: not in the make test result', 0.0
    if not solid:  # G did not finish: a pass in its partial result proves nothing
        return f'G/{t}', 'NOTRUN', f'{t}: G did not finish', sec
    return f'G/{t}', 'PASS', f'{t} ok' + (' (OVERBUDGET)' if any(pat.search(c) for c in over) else ''), sec


SHORT_RUN = re.compile(r'peak [\d.]+ MiB within cap [\d.]+ MiB; trend not judged: (?:[\d.]+ h in the load window, under \d+ h|'
                       r'no sample in the load window)|trend not judged: (?:[\d.]+ h in the load window, under \d+ h|'
                       r'restarted, \d+ processes in the load window|no sample in the load window)')


def memory_verdict(rss):
    """The row's verdict from a soak's `rss` report (scripts/soak/memory_rule.py). FAIL and PASS as said, nothing said NOTRUN.
    D68 says the 4 h candidate soak reads the trend NOTRUN by design and that this does not fail it; the coordinator reads that
    as: such a NOTRUN does not hold the row either, if the run length is its only reason. So NOTRUN passes only when every
    process is unjudged for its short life or its restart and a mount's peak was compared with its cap; an undecided or
    growing trend, an unread cap or a report without a mount stays NOTRUN."""
    said, rows = dig(rss, 'verdict'), dig(rss, 'judged')
    if said != 'NOTRUN':
        return said if said in ('PASS', 'FAIL') else 'NOTRUN'
    rows = [x for x in rows if isinstance(x, dict)] if isinstance(rows, list) else []
    mount = any(str(x.get('role', '')).startswith('client') and x.get('cap_mib') is not None for x in rows)
    return 'PASS' if mount and all(SHORT_RUN.fullmatch(str(x.get('reason', ''))) for x in rows) else 'NOTRUN'


def dig(o, *keys):
    """o[k1][k2]... through dicts only; None when the shape is wrong."""
    for k in keys:
        o = o.get(k) if isinstance(o, dict) else None
    return o


def gate_map(run):
    """{gate: verdict} of a run.json, or None when its shape is wrong; a gate entry without a verdict is FAIL."""
    gates = dig(run, 'gates')
    if not isinstance(gates, list) or not all(isinstance(x, dict) and isinstance(x.get('gate'), str) for x in gates):
        return None
    return {x['gate']: x['verdict'] if isinstance(x.get('verdict'), str) and x['verdict'] in RANK else 'FAIL' for x in gates}


def gates_for(spec, cell):
    """Gate names a plan row's gates cell asks of one Q cell."""
    for item in spec.split(';'):
        cells, _, gates = item.partition('=')
        if cells == '*' or cell in cells.split('+'):
            return gates.split('+')
    return []


def on_rdma(dev):
    return rf'(?:efsd|efs-fuse): transport rdma: rdma on {re.escape(dev)}(?!\w)'


def off_rdma(text, dev):
    """The first transport line in text that is not `transport rdma: rdma on <dev>` (D63), or ''."""
    return next((x for x in SAID.findall(text) if not re.match(on_rdma(dev), x)), '')


@functools.lru_cache(maxsize=None)
def member_log(f, dev, size, mtime_ns):  # size and mtime key the cache: every row of a cell asks the same large logs
    said = False
    with f.open(errors='replace') as lines:  # line by line: a soak member's log runs to hundreds of MB
        for line in lines:
            if SAID.search(line):
                if off := off_rdma(line, dev):
                    return f'{f.name}: {off[:80]!r}'
                said = True
    return '' if said else f'{f.name} has no transport line'


def member_unshown(f, dev):
    """Why one member or mount log does not show rdma on dev, or ''."""
    if not f.is_file():
        return f'{f.name} is missing'
    return member_log(f, dev, f.stat().st_size, f.stat().st_mtime_ns)


def cell_unshown(out, g, dev):
    """gate -> why that gate of an RDMA cell is not shown on rdma, or ''. Every member and mount the cell's cluster.json
    names, and every member and mount log the gate kept of a cluster of its own, must show it."""
    o = out / g.lower() / 'o'
    c = read_json(o / 'cluster.json')
    nodes, mounts = dig(c, 'nodes'), dig(c, 'mounts')
    if not all(isinstance(x, list) and x and all(isinstance(y, dict) for y in x) for x in (nodes, mounts)):
        return lambda x: 'no cluster.json names the members and mounts'
    logs = [f'efsd-n{n.get("id")}.log' for n in nodes] + [f'efs-fuse-{Path(str(m.get("path"))).name}.log' for m in mounts]
    shared = next(filter(None, (member_unshown(o / 'loopback' / n, dev) for n in logs)), '')

    def gate(x):
        if shared:
            return shared
        if dig(read_json(o / 'gates' / x / 'result.json'), 'fixture', 'transport') == 'tcp':
            return 'the gate runs on tcp'
        own = sorted(f for f in (o / 'gates' / x).rglob('*.log') if MEMBER_LOG.fullmatch(f.name))
        return next(filter(None, (member_unshown(f, dev) for f in own)), '')
    return gate


def soak_unshown(out, g, dev):
    """Why a soak does not show every member and mount on rdma, or ''. scripts/soak.py keeps their logs in o/logs; the
    schedule in its result.json names the members it adds and the mounts it remounts."""
    o = out / g.lower() / 'o'
    events = dig(read_json(o / 'result.json'), 'schedule')
    if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
        return 'no result.json with the schedule'
    logs = o / 'logs'
    names = [f'n{i}.log' for i in [1, 2, 3, 4, 5] + [e.get('victim') for e in events if e.get('kind') == 'add']]
    names += [f'mnt-{x}.log' for x in ('0', '1', 'final-0', 'final-1')]
    for victim in (0, 1):
        owed = sum(e.get('kind') == 'client' and e.get('victim') == victim for e in events)
        found = len(list(logs.glob(f'mnt-{victim}-r*.log')))
        if found < owed:
            return f'mount {victim} was remounted {owed} times and {found} remount logs are kept'
    names += sorted(f.name for f in logs.glob('*.log') if MEMBER_LOG.fullmatch(f.name) and f.name not in names)
    return next(filter(None, (member_unshown(logs / n, dev) for n in names)), '')


def rep_unshown(text, dev):
    """Why one repetition's log does not show every member and mount on rdma, or ''. run_cmds.sh and tests/k33_daemons.py
    write a MEMBER-TRANSPORT line per member and mount log, MEMBER-TRANSPORT-NONE for a log without a transport line."""
    if m := re.search(r'(?m)^MEMBER-TRANSPORT-NONE (\S+)', text):
        return f'{m[1]} has no transport line'
    if off := off_rdma(text, dev):
        return repr(off[:80])
    return '' if re.search(rf'(?m)^MEMBER-TRANSPORT \S+ (?=efsd:){on_rdma(dev)}', text) else 'no member start line'


def scan(out, g):
    """Failures a group's logs show: [(gate, repetition label or '', reason)]."""
    f = out / 'logs' / f'{g}.log'
    text = f.read_text(errors='replace') if f.is_file() else ''
    if CELL.fullmatch(g):
        return [(x, f'{g} gate {x}: a FAIL line in the log') for x in dict.fromkeys(CELL_FAIL.findall(text))]
    bad = [(x, f'{g} {why}') for x, (v, why) in rep_checks(out, g).items() if v == 'FAIL'] if g in SUBLOGS else []
    return bad + ([('', f'{g}: a FAIL line in the group log')] if FAIL_LINE.search(text) else [])


def rep_checks(out, g, dev=None):
    """{label: (verdict, why)} of an own-run batch: planned.tsv (run_cmds.sh, written before the first repetition) names the
    repetitions owed, results.tsv those that finished, label-i.log what each showed. dev: every repetition must show every member and mount on rdma on this device."""
    owed, done = {}, {}
    d = out / g.lower()
    for f in sorted(d.rglob('planned.tsv')):
        for c in (l.split('\t') for l in f.read_text(errors='replace').splitlines()[1:]):
            if len(c) == 2 and c[1].isdigit():
                owed[c[0]] = int(c[1])
    for f in sorted(d.rglob('results.tsv')):
        for c in (l.split('\t') for l in f.read_text(errors='replace').splitlines()[1:]):
            if len(c) >= 3:
                done.setdefault(c[0], []).append((c[1], c[2]))
    res = {}
    for label in sorted(set(owed) | set(done)):
        ran, n = done.get(label, []), owed.get(label)
        logs = {x.name: x.read_text(errors='replace') for x in sorted(d.rglob(f'{label}-[0-9]*.log'))}
        bad = next((f'{label} rep {i} rc {rc}' for i, rc in ran if rc != '0'), '') or next(
            (f'{label}: a FAIL line in {name}' for name, text in logs.items() if FAIL_LINE.search(text)), '')
        unproven = [(i, w) for i, _ in ran if dev is not None and (w := rep_unshown(logs.get(f'{label}-{i}.log', ''), dev))]
        if bad:
            res[label] = 'FAIL', bad
        elif n is None or len(ran) < n:
            res[label] = 'NOTRUN', f'{label}: {len(ran)} of {n if n is not None else "?"} repetitions ran'
        elif said := next((m[0] for t in logs.values() if (m := NOTRUN_LINE.search(t))), ''):
            res[label] = 'NOTRUN', f'{label}: {said[:120]!r}'
        elif unproven:
            res[label] = 'NOTRUN', f'{label}: transport not shown by rep {",".join(i for i, _ in unproven)}: {unproven[0][1]}'
        else:
            res[label] = 'PASS', f'{label} {len(ran)} of {n} repetitions ok'
    return res


def checks(r, groups, mt, out, a):
    """[(key, verdict, reason, seconds)] of one plan row from this directory's groups. A group with no record (other transport, not
    selected, not reached) gives verdict SKIP: the row here counts it as NOTRUN, --combine does not count it at all."""
    res = []
    for g in (x for x in r['groups'].split(',') if x != '-'):
        rec = groups.get(g)
        gr = a.groups_all[g]
        sec = float(rec['wall_s']) if rec else 0.0
        cell = CELL.fullmatch(g)
        batch = g in SUBLOGS
        if cell:  # a cell is always keyed cell/gate
            names = gates_for(r['gates'], g)
        elif batch:  # keyed batch/label; '' is the whole batch (reps item `*`, or none), '-' says no repetition answers
            names = ['' if x == '*' else x for x in gates_for(r['reps'], g)]
        else:
            names = ['']
        key = lambda x: f'{g}/{x}' if x else g
        if g == 'G':
            if rec is None and not a.make_test:
                res += [(f'G/{t}', 'SKIP', f'{t}: G not run here', 0.0) for t in r['tests'].split(',') if t != '-']
            else:
                solid = rec is None or rec['status'] == 'done'
                res += [test_check(t, mt, solid) for t in r['tests'].split(',') if t != '-']
        elif rec is None:
            why = (f'skipped in this attempt: {a.skip}' if g in a.skip.split(',') else f'{g} needs a {gr["transport"]} host'
                   if gr['transport'] not in ('any', a.transport) else f'{g} not run')
            res += [(key(x), 'SKIP', why, 0.0) for x in names]
        elif batch and names != ['']:  # judged by its own repetitions: a ceiling or a stop leaves only those not run NOTRUN
            reps, died = rep_checks(out, g, a.rdma_dev if gr['proof'] == '@members' else None), rec['status'] == 'started'
            for x in names:
                v, why = reps.get(x, ('NOTRUN', 'no repetition of this batch answers this row' if x == '-' else f'{x}: not among the repetitions of this attempt'))
                if died and v == 'PASS':  # the driver died in the group: no record, so no pass
                    v, why = 'NOTRUN', f'{x}: {g} started, no record'
                res.append((f'{g}/{x}', v, f'{g} {why}', sec))
        elif rec['status'] == 'started':  # no record: what its log already shows
            bad = dict(scan(out, g))
            res += [(key(x), 'FAIL' if x in bad or (not cell and bad) else 'NOTRUN', next(iter(bad.values()), f'{g} started, no record'), 0.0) for x in names]
        elif cell:
            seen = gate_map(read_json(out / 'logs' / f'{g}.run.json'))
            logged = {x for x, _ in scan(out, g)}  # `[ts] gate NAME FAIL` lines: qualify writes run.json only at the end
            rdma = (a.transport if gr['transport'] == 'any' else gr['transport']) == 'rdma'
            unshown = cell_unshown(out, g, a.rdma_dev) if rdma else lambda x: ''  # D63: every member and mount
            for x in names:
                if seen is not None:
                    v, why = seen.get(x, 'NOTRUN'), f'{g} gate {x} {seen.get(x, "absent")}'
                elif x in logged:
                    v, why = 'FAIL', f'{g} gate {x}: a FAIL line in the log, no run.json'
                else:  # no usable run.json: a finished run is a FAIL, an unfinished one NOTRUN
                    v = 'FAIL' if rec['status'] == 'done' or rec['verdict'] == 'FAIL' else 'NOTRUN'
                    why = f'{g} rc {rec["rc"]}, run.json absent or malformed ({rec["note"]})'
                if rec['status'] == 'timeout':
                    v, why = 'FAIL', f'{g} TIMEOUT'
                elif v != 'FAIL' and (no := unshown(x)):  # a gate that failed stays failed without the proof
                    v, why = 'NOTRUN', f'{g} gate {x}: not shown to be rdma, {no}'
                res.append((f'{g}/{x}', v, why, sec))
        else:
            v, why = rec['verdict'], f'{g} {rec["note"]}'
            if batch:  # the whole batch: every repetition, with its transport proof
                for rv, rwhy in rep_checks(out, g, a.rdma_dev if gr['proof'] == '@members' else None).values():
                    if RANK[rv] > RANK[v]:
                        v, why = rv, f'{g} {rwhy}'
            if g in SOAKS and 'memory' in gates_for(r['gates'], g):  # a soak that passed has not thereby judged memory
                rss = dig(read_json(out / g.lower() / 'o' / 'result.json'), 'rss')
                said, mv = dig(rss, 'verdict'), memory_verdict(rss)
                if said == 'NOTRUN' and mv == 'PASS' and v == 'PASS':
                    why += '; memory trend not judged for the run length, every mount under its cap'
                if RANK[mv] > RANK[v]:
                    v, why = mv, f'{g} memory {said or "verdict absent"} in o/result.json'
            res.append((g, v, why, sec))
    return res


def row_result(r, groups, mt, out, a):
    if r['tier'] == 'c' or r['groups'] == '-':
        return 'NOTRUN', 'no command asserts this row' + (' (it needs a group that keeps member logs and shows a candidate-gone line)' if r['row'] == 'K105' else ''), 0.0, []
    cs = checks(r, groups, mt, out, a)
    if not cs:
        return 'NOTRUN', 'no evidence: the row names no check this run can answer', 0.0, []
    cs = [(k, 'NOTRUN' if v == 'SKIP' else v, why, sec, v) for k, v, why, sec in cs]  # the row here: a skipped check is NOTRUN
    v = worst(c[1] for c in cs)
    # each reason once; a group's wall once however many of its gates or repetitions the row asks (G: each test's own time)
    wall = sum({c[0] if c[0].startswith('G/') else c[0].split('/')[0]: c[3] for c in cs}.values())
    return v, '; '.join(dict.fromkeys(c[2] for c in cs if c[1] == v)), wall, cs


def descendants(pid):
    """pid and every process below it, by parent links (tests and qualify start their own sessions, so a process group misses them)."""
    ps = subprocess.run(['ps', '-A', '-o', 'pid=,ppid='], capture_output=True, text=True).stdout.split('\n')
    kids = {}
    for line in ps:
        f = line.split()
        if len(f) == 2:
            kids.setdefault(int(f[1]), []).append(int(f[0]))
    out, todo = [], [pid]
    while todo:
        out.append(todo.pop())
        todo += kids.get(out[-1], [])
    return out


STOPS = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT}


def kill_tree(p):
    """SIGTERM every process below p, poll their exit for up to 10 s, then SIGKILL those still alive (and the group)."""
    pids = [x for x in descendants(p.pid) if x != p.pid]
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in ([p.pid] + pids if sig == signal.SIGTERM else [x for x in [p.pid] + pids if alive(x)]):
            try:
                os.kill(pid, sig)
            except OSError:  # gone, or a recycled pid of another user
                pass
        end = time.time() + (10 if sig == signal.SIGTERM else 30)
        while time.time() < end and (p.poll() is None or any(alive(x) for x in pids)):
            time.sleep(0.1)  # polling for exit with a deadline, not waiting out a fixed time
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        pass


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:  # gone, or a process of another user (EPERM): never ours to kill
        return False


def rep_counts(out, g):
    """(repetitions finished, repetitions owed) of an own-run batch."""
    ran, owed = 0, 0
    for name in ('results.tsv', 'planned.tsv'):
        for f in (out / g.lower()).rglob(name):
            c = [l.split('\t') for l in f.read_text(errors='replace').splitlines()[1:]]
            if name == 'results.tsv':
                ran += sum(1 for x in c if len(x) >= 3)
            else:
                owed += sum(int(x[1]) for x in c if len(x) == 2 and x[1].isdigit())
    return ran, owed


def outcome(g, gr, rc, status, text, out, dev=''):
    """(verdict, note) of one finished group. A recorded failure is read first: it survives a timeout or an interrupt."""
    bad = FAIL_LINE.search(text)
    reps = rep_checks(out, g) if g in SUBLOGS else {}
    rep = next((why for v, why in reps.values() if v == 'FAIL'), '')
    if bad or rep:
        return 'FAIL', (f'{status}, ' if status != 'done' else '') + (rep or f'a FAIL line: {bad.group(0)[:100]!r}')
    if status == 'timeout':
        ran = rep_counts(out, g) if g in SUBLOGS else (0, 0)
        if ran[0]:  # a batch ceiling does not fail repetitions that passed; its rows are judged per repetition
            cut = '; '.join(w for v, w in reps.values() if v == 'NOTRUN' and w.endswith('repetitions ran'))
            return 'NOTRUN', f'TIMEOUT after {gr["timeout_s"]} s with no failed repetition: {ran[0]} ran, {ran[1] - ran[0]} did not' + (f'; cut: {cut}' if cut else '')
        return 'FAIL', f'TIMEOUT after {gr["timeout_s"]} s'
    if status == 'interrupted':
        return 'NOTRUN', 'interrupted'
    if rc not in (0, 3, 77):
        return 'FAIL', f'rc {rc}' + (' (command not found)' if rc == 127 else '')
    if rc in (3, 77) and not CELL.fullmatch(g):  # 3: NOTRUN of make_test_summary.sh, qualify.py and v1; 77: soak.py's skip. A Q cell's gates decide.
        m = re.search(r'(?m)^VERDICT \S+ NOTRUN\b.*', text)  # the cause a group prints with its refusal
        return 'NOTRUN', f'exit {rc} (NOTRUN)' + (f', {m.group(0)[:100]}' if m else '')
    if NOTRUN_LINE.search(text) and not CELL.fullmatch(g):
        return 'NOTRUN', 'a NOTRUN verdict line, exit 0'
    if gr['proof'] == '@members' and g in SUBLOGS + SOAKS:  # a cell is proven gate by gate, in checks()
        if g in SOAKS:
            no = soak_unshown(out, g, dev)
        else:
            shown = rep_checks(out, g, dev)
            no = next((w for v, w in shown.values() if v == 'NOTRUN'), '' if shown else 'no repetition ran')
        if no:
            return 'NOTRUN', f'not shown to be rdma: {no}'
    m = re.search(r'(?m)^VERDICT \S+ PASS\b.*', text)  # a group may report its own count (K106: 30 of 30)
    return 'PASS', f'rc {rc}' + (f', {m.group(0)[:80]}' if m else '')


def processes():
    """(pid, args) of every process on this host."""
    ps = subprocess.run(['ps', '-axwwo', 'pid=,args='], capture_output=True, text=True).stdout.splitlines()
    return [(int(c[0]), c[1]) for c in (l.split(None, 1) for l in ps) if len(c) == 2]


def own_roots(out):
    """The directories whose processes and mounts belong to this run: --dir, TMPDIR when it is a directory of its own, and
    where the mounts of work under either go (under /data1/efs/runs that is not the same directory)."""
    tmp = os.environ.get('TMPDIR', '').rstrip('/')
    roots = [str(Path(out).resolve())] + ([str(Path(tmp).resolve())] if tmp and str(Path(tmp).resolve()) not in ('/', str(Path('/tmp').resolve())) else [])
    return roots + [m for r in roots if (m := str(mount_path(r))) != r]


def sweep(roots, before, mounts='/proc/mounts'):
    """After a group: kill, by exact pid, every efs-fuse, efsd or fault client that was not there before the group and names one of
    the run's directories (a daemonized client leaves the group's process tree, so kill_tree misses it), then unmount every FUSE
    mount below those directories. Returns one line per thing removed."""
    under = tuple(r + '/' for r in roots)
    left = {pid: args for pid, args in processes() if pid not in before and any(u in args for u in under)
            and os.path.basename(args.split(' ')[0]) in ('efs-fuse', 'efsd', 'symlink-replay-client')}
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in left:
            if alive(pid):
                with contextlib.suppress(OSError):
                    os.kill(pid, sig)
        end = time.time() + 10
        while time.time() < end and any(alive(x) for x in left):
            time.sleep(0.1)  # polling for exit with a deadline
    lines = [f'LEFTOVER {"STILL ALIVE" if alive(pid) else "killed"} pid {pid} {args[:200]}\n' for pid, args in left.items()]
    table_ = Path(mounts).read_text(errors='replace').splitlines() if Path(mounts).is_file() else []
    for f in (l.split() for l in table_):
        if len(f) > 2 and f[2].startswith('fuse') and f[1].startswith(under):
            r = subprocess.run(['fusermount3', '-u', f[1]], capture_output=True, text=True, timeout=30)
            if r.returncode:
                r = subprocess.run(['fusermount3', '-uz', f[1]], capture_output=True, text=True, timeout=30)
            lines.append(f'LEFTOVER {"unmounted" if not r.returncode else "STILL MOUNTED"} {f[1]}{"" if not r.returncode else " " + r.stderr.strip()[:120]}\n')
    return lines


def foreign_efsd():
    """Every efsd process on this host: groups run one at a time, so at a group's start and end none of them is the group's own."""
    ps = subprocess.run(['ps', '-axo', 'pid=,etime=,args='], capture_output=True, text=True).stdout.splitlines()
    return [l.strip()[:200] for l in ps if os.path.basename((l.split(None, 2) + ['', '', ''])[2].split(' ')[0]) == 'efsd']


def foreign_line(when):
    found = foreign_efsd()
    return f'FOREIGN {when} {time.strftime("%H:%M:%S")} efsd processes: {len(found)}{"" if not found else " | " + " | ".join(found)} | load {os.getloadavg()[0]:.1f}\n'


def wait_group(p, ceiling):
    """(status, rc) of a started group. Called with STOPS blocked: a stop request is looked for, never delivered here, so
    none can skip the kill, the sweep or the record."""
    end = time.monotonic() + ceiling
    while True:
        try:
            return 'done', p.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            if any(signal.getsignal(s) != signal.SIG_IGN for s in STOPS & signal.sigpending()):  # nohup: SIGHUP stays ignored
                return 'interrupted', -2
            if time.monotonic() >= end:
                return 'timeout', -9


def start(command, a, env, f):
    """A group's command or its evidence copy, in a session of its own, with the stop requests it inherited unblocked."""
    return subprocess.Popen(['bash', '-c', expand(command, a)], cwd=a.src, env=env, stdout=f, stderr=subprocess.STDOUT,
                            start_new_session=True, preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_UNBLOCK, STOPS))


def supervise(p, ceiling, out, before):
    """wait_group; anything but a finished command is killed, and an error in the wait also sweeps before it goes on."""
    status = 'failed'
    try:
        status, rc = wait_group(p, ceiling)
    finally:
        if status != 'done':
            kill_tree(p)
        if status == 'failed':
            sweep(own_roots(out), before)
    return status, rc


def with_copy(verdict, note, status, rc, limit):
    """A group's verdict after its evidence copy (copy_decoder.sh: 0 copied and verified, 4 the copy does not verify). A pass
    needs the verified copy; a copy that does not verify is a FAIL; any other copy failure leaves a passed check NOTRUN and
    changes no FAIL."""
    if status == 'done' and rc == 0:
        return verdict, f'{note}; evidence copied and verified'
    wrong = status == 'done' and rc == 4
    why = 'the evidence copy does not verify' if wrong else 'evidence not copied: ' + (
        f'TIMEOUT after {limit} s' if status == 'timeout' else 'interrupted' if status == 'interrupted' else f'rc {rc}')
    if verdict == 'FAIL':
        return 'FAIL', f'{note}; {why}'
    return ('FAIL', why) if wrong else ('NOTRUN', f'{why}; the check: {verdict}, {note}')


def run_group(g, a, out):
    gr = a.groups_all[g]
    log = out / 'logs' / f'{g}.log'
    tr = gr['transport'] if gr['transport'] != 'any' else a.transport
    # a group's own `make` in a `git archive` tree must keep the candidate's build identity, or it rebuilds the binaries as
    # "(no git metadata)" and every later group runs those
    env = dict(os.environ, EFS_TRANSPORT=tr, RDMA_DEV=a.rdma_dev or '', RDMA_IP=a.rdma_ip or '',
               EFS_GIT_ID=a.sha, EFS_GIT_DESCRIBE=a.sha, EFS_GIT_BRANCH='candidate')
    if tr == 'rdma':
        env['EFS_RDMA_DEV'] = a.rdma_dev
    if g == 'G':  # the test suite runs as a gate runs it: an exported transport fails test_settings_listing; stale results never answer this run
        env.pop('EFS_TRANSPORT', None)
        for n in ('timings.tsv', 'summary.txt'):
            (Path(a.src) / n).unlink(missing_ok=True)
    t0 = time.time()
    before = {pid for pid, _ in processes()}
    with log.open('w') as f:
        f.write(foreign_line('start')); f.flush()
        signal.pthread_sigmask(signal.SIG_BLOCK, STOPS)  # stays blocked: main unblocks once the record is on disk, and stops
        status, rc = supervise(start(gr['command'], a, env, f), int(gr['timeout_s']), out, before)
        try:
            left = sweep(own_roots(out), before)
        except (OSError, subprocess.SubprocessError) as e:  # the group's record matters more than its cleanup
            left = [f'LEFTOVER cleanup failed: {e}\n']
        f.seek(0, 2)
        f.writelines(left)
        f.write(foreign_line('end'))
    if g == 'G':
        (out / 'make-test').mkdir()
        for n in ('timings.tsv', 'summary.txt'):
            if (Path(a.src) / n).is_file():
                shutil.copy(Path(a.src) / n, out / 'make-test' / n)
        put(out / 'make-test' / 'commit', a.sha + '\n')
    if CELL.fullmatch(g) and (out / g.lower() / 'o' / 'run.json').is_file():
        shutil.copy(out / g.lower() / 'o' / 'run.json', out / 'logs' / f'{g}.run.json')
    text = log.read_text(errors='replace')
    if g in SUBLOGS:
        text += ''.join(f.read_text(errors='replace') for f in sorted((out / g.lower()).rglob('*.log')))
    verdict, note = outcome(g, gr, rc, status, text, out, a.rdma_dev)
    # the evidence copy: under its own limit, after the check's; 77: the check refused to start, there is nothing to copy
    if gr.get('copy') and rc != 77:
        if status == 'interrupted' or not a.copy_to:
            none = (status, rc) if status == 'interrupted' else ('done', 'of no copy: no --copy-to')
            verdict, note = with_copy(verdict, note, *none, 0)
        else:
            t1 = time.time()
            with log.open('a') as f:
                c_status, c_rc = supervise(start(gr['copy'], a, env, f), int(gr['copy_s']), out, before)
                f.write(f'evidence copy: {c_status} rc {c_rc} in {time.time() - t1:.1f} s (limit {gr["copy_s"]} s)\n')
            verdict, note = with_copy(verdict, note, c_status, c_rc, gr['copy_s'])
    if g == 'G' and status != 'done':
        logs = sorted(str(f) for f in (Path(a.src) / 'tmp').glob('fail-*.log'))
        note += f'; failure logs left in the tree: {", ".join(logs)}' if logs else ''
    return dict(group=g, status=status, rc=rc, wall_s=f'{time.time() - t0:.1f}', log=f'logs/{g}.log', verdict=verdict, note=note)


def plan_hash(a):
    return hashlib.sha256(Path(a.plan).read_bytes() + Path(a.groups_file).read_bytes()).hexdigest()[:16]


def write_groups(out, groups):
    put(out / 'groups.tsv', GROUP_HEAD + ''.join('\t'.join(str(r[k]) for k in GROUP_HEAD.split()) + '\n' for r in groups.values()))


def unowned(res, groups, mt, out):
    """[(key, group, reason)] of what failed in a group and no row of this attempt fails on: a failed gate or repetition never fails
    nothing. A group that failed with nothing more specific to name is listed itself."""
    owned = {c[0] for x in res for c in x[4] if c[4] == 'FAIL'}
    lines = []
    for g, rec in groups.items():
        if CELL.fullmatch(g):
            seen = gate_map(read_json(out / 'logs' / f'{g}.run.json')) or {}
            names = dict.fromkeys([x for x, v in seen.items() if v == 'FAIL'] + [x for x, _ in scan(out, g)])
            bad = {f'{g}/{x}': f'{g} gate {x} failed' for x in names}
        elif g in SUBLOGS:
            bad = {f'{g}/{x}' if x else g: why for x, why in scan(out, g)}
        elif g == 'G':
            tests = [k[2:] for k in owned if k.startswith('G/')]
            left = [c for c in (mt[0][1] if mt[0] else []) if not any(re.search(rf'(?<![\w]){re.escape(t)}(?![\w])', c) for t in tests)]
            bad = {'G': 'failed in G: ' + '; '.join(left)[:300]} if left else {}
            if tests and not left:
                continue
        else:
            bad = {}
        if not bad and rec['verdict'] == 'FAIL' and not any(k.split('/')[0] == g for k in owned):
            bad = {g: f'{g} {rec["note"]}'}
        lines += [(k, g, why.replace('\t', ' ').replace('\n', ' ')) for k, why in bad.items() if k not in owned and g not in owned]
    return lines


def emit(rows, groups, a, out):
    """Evaluate every selected row now; write the files unless out is None."""
    mt = (make_test_results(out / 'make-test', a.sha) if 'G' in groups else make_test_results(a.make_test, a.sha) if a.make_test
          else (None, 'no make test result (G not run here)'))
    if 'G' in groups and mt[0] is None:
        mt = (None, f'G {groups["G"]["status"]}, rc {groups["G"]["rc"]}: no result ({groups["G"]["note"]})')
    res = [(r['row'], *row_result(r, groups, mt, out, a), r['groups']) for r in rows]
    if out is not None:
        res += [(f'no row: {k}', 'FAIL', why, float(groups[g]['wall_s']), [(k, 'FAIL', why, 0.0, 'FAIL')], g) for k, g, why in unowned(res, groups, mt, out)]
    md = [f'Candidate `{a.sha}`, host {socket.gethostname()}', '', '| row | verdict | reason | wall |', '| --- | --- | --- | ---: |'] + [
        f'| {row} | {v} | {why} | {sec:.0f} s |' for row, v, why, sec, _, _ in res]
    count = {v: sum(1 for x in res if x[1] == v) for v in RANK}
    md += [''] + [f'CUT at the ceiling: {g}: {x["note"]}' for g, x in groups.items() if x['status'] == 'timeout']
    md += [', '.join(f'{k} {n}' for k, n in count.items())]
    if out is not None:
        put(out / 'results.tsv', 'row\tverdict\treason\twall_s\tgroups\tsha\thost\tplan\tchecks\n' + ''.join(
            f'{row}\t{v}\t{why}\t{sec:.1f}\t{g}\t{a.sha}\t{socket.gethostname()}\t{plan_hash(a)}\t{",".join(f"{c[0]}:{c[4]}" for c in cs)}\n'
            for row, v, why, sec, cs, g in res))
        put(out / 'results.md', '\n'.join(md) + '\n')
        write_groups(out, groups)
        keep = [out / n for n in ('groups.tsv', 'results.tsv', 'results.md', 'complete')] + sorted(
            p for sub in ('logs', 'make-test') for p in (out / sub).rglob('*') if p.is_file())  # logs and results, not the sub-drivers' stores
        keep += [out / 'decoder' / n for n in ('SHA256SUMS', 'summary.json', 'build.log')]  # its SHA256SUMS seals all of decoder/ but build/
        put(out / 'SHA256SUMS', ''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}\n'
                                                for p in keep if p.is_file()))
    return md, count


def verify_sums(d):
    """Every file d's SHA256SUMS lists must be there and match, and so must every file decoder/SHA256SUMS lists when that
    one is listed: a partial or changed copy is refused. Without the `complete` marker the driver may have written on after
    its last sums, so there only the tables must match."""
    def sums_of(f):
        lines = f.read_text().splitlines() if f.is_file() else []
        return dict(l.split('  ', 1)[::-1] for l in lines if '  ' in l)

    def check(base, sums, exact):
        for n, want in sums.items():
            if not (base / n).is_file() or exact(n) and want != hashlib.sha256((base / n).read_bytes()).hexdigest():
                sys.exit(f'candidate_run: {base}/{n} is missing or does not match its SHA256SUMS; nothing written')
    sealed = (d / 'complete').is_file()
    tables = ('results.tsv', 'groups.tsv') + (('complete',) if sealed else ())
    sums = sums_of(d / 'SHA256SUMS')
    if unlisted := [n for n in tables if n not in sums]:
        sys.exit(f'candidate_run: {d}/{unlisted[0]} does not match its SHA256SUMS; nothing written')
    check(d, sums, lambda n: sealed or n in tables)
    if 'decoder/SHA256SUMS' in sums:
        check(d / 'decoder', sums_of(d / 'decoder' / 'SHA256SUMS'), lambda n: True)


def combine(dirs, incomplete_ok=False, ignore=(), plan=None):
    """The table of several attempts (one directory each). Per check: FAIL if any attempt failed it, else NOTRUN if any attempt has it
    NOTRUN, else PASS; SKIP (a check this attempt did not run) counts for nothing, a check with only SKIP is NOTRUN. --ignore DIR:GROUP leaves an inconclusive
    (NOTRUN) group of one attempt out and says so; a FAIL cannot be ignored. A directory without the `complete` marker is refused
    unless incomplete_ok; then the groups recorded in its groups.tsv (FAIL, or started with no record) are folded into each row that
    names them. Returns (text, any row FAIL)."""
    runs, seen_dirs = [], set()
    for d in map(Path, dirs):
        if d.resolve() in seen_dirs:
            sys.exit(f'candidate_run: {d} is named twice; nothing written')
        seen_dirs.add(d.resolve())
        if not (d / 'results.tsv').is_file() or not (d / 'groups.tsv').is_file():
            sys.exit(f'candidate_run: {d} has no results.tsv and groups.tsv; nothing written')
        verify_sums(d)
        done = (d / 'complete').read_text().strip() if (d / 'complete').is_file() else ''
        if done != 'complete' and not incomplete_ok:
            sys.exit(f'candidate_run: {d} is not a finished attempt ({done or "no complete marker"}); --incomplete-ok folds in what it recorded; nothing written')
        runs.append((d, table(d / 'results.tsv'), {g['group']: g for g in table(d / 'groups.tsv')}, done == 'complete'))
    for field in ('sha', 'plan'):
        vals = {r[field] for _, rows, _, _ in runs for r in rows}
        if len(vals) != 1:
            sys.exit(f'candidate_run: the directories differ in {field} ({", ".join(sorted(v[:12] for v in vals))}); nothing written')
    skip = {}
    for item in ignore:
        d, _, g = item.rpartition(':')
        hit = [r for r in runs if r[0].resolve() == Path(d).resolve() and g in r[2]]
        if not hit:
            sys.exit(f'candidate_run: --ignore {item}: no such directory among the attempts or no such group in it; nothing written')
        if hit[0][2][g]['verdict'] == 'PASS':
            sys.exit(f'candidate_run: --ignore {item}: that group passed; nothing to ignore; nothing written')
        skip[(hit[0][0].resolve(), g)] = item
    keys, notes, attempts = {}, {}, {}
    for d, rows, grp, complete in runs:
        for r in rows:
            row = r['row']
            attempts.setdefault(row, []).append(f'{r["host"]} {d.name}: {r["verdict"]}')
            mine = dict(c.rpartition(':')[::2] for c in r['checks'].split(',') if c)
            for g in filter(lambda x: x in mine and grp.get(x, {}).get('verdict') == 'FAIL', r['groups'].split(',')):
                mine[g] = 'FAIL'  # a plain group's FAIL in groups.tsv, whatever results.tsv says
            for g in filter(lambda x: x in grp and grp[x]['status'] == 'started', r['groups'].split(',')):  # the driver died in g
                bad = dict(scan(d, g))
                for k in [x for x in mine if x.split('/')[0] == g] or [g]:
                    mine[k] = 'FAIL' if k.partition('/')[2] in bad or '' in bad or (bad and '/' not in k) else worst([mine.get(k, 'NOTRUN'), 'NOTRUN'])
            for k, v in mine.items():
                ign = skip.get((d.resolve(), k.split('/')[0]))
                if ign and v == 'NOTRUN':
                    notes.setdefault(row, []).append(f'ignored by operator: {ign}, was NOTRUN ({grp[k.split("/")[0]]["note"]})')
                    v = 'SKIP'  # the check stays, with nothing behind it from this attempt
                elif ign:
                    notes.setdefault(row, []).append(f'{ign}: a FAIL cannot be ignored')
                keys.setdefault(row, {}).setdefault(k, []).append(v)
            keys.setdefault(row, {})
        failed = {k for r in rows for k, v in (c.rpartition(':')[::2] for c in r['checks'].split(',') if c) if v == 'FAIL'}
        for g in (g for g, x in grp.items() if x['status'] == 'started'):  # the driver died in g: its failures that no row names
            mine = {k for r in rows for k in (c.rpartition(':')[0] for c in r['checks'].split(',') if c) if k.split('/')[0] == g and g in r['groups'].split(',')}
            for x, why in scan(d, g):
                k = f'{g}/{x}' if x else g
                covered = k in failed or g in failed or k in mine or g in mine or (not x and mine)  # a row naming it was failed above
                if not covered:
                    keys.setdefault(f'no row: {k}', {})[k] = ['FAIL']
                    attempts.setdefault(f'no row: {k}', []).append(f'{d.name}: {why}')
    out = [f'Candidate `{next(iter({r["sha"] for _, rows, _, _ in runs for r in rows}))}`', '', '| row | verdict | attempts |', '| --- | --- | --- |']
    bad = False
    for r in (table(plan) if plan else []):
        keys.setdefault(r['row'], {})
        attempts.setdefault(r['row'], ['in no attempt'])  # a plan row no attempt lists is NOTRUN, not absent
    for row in sorted(keys):
        per = [('FAIL' if 'FAIL' in x else 'NOTRUN' if 'NOTRUN' in x or set(x) == {'SKIP'} else 'PASS') for x in keys[row].values()]  # SKIP counts for nothing; only SKIP left is NOTRUN
        v = worst(per)  # no check at all: NOTRUN
        bad = bad or v == 'FAIL'
        out.append(f'| {row} | {v} | {"; ".join(attempts[row] + sorted(set(notes.get(row, []))))} |')
    return '\n'.join(out), bad


def unanswered(plan):
    """Rows that name a Q cell without a gate of it, or a batch without a repetition (`-`: none answers): refused at start,
    such a row would have nothing of its own to be judged by."""
    return [f'{r["row"]}: {g} names no {"gate" if CELL.fullmatch(g) else "repetition"}' for r in plan for g in r['groups'].split(',')
            if CELL.fullmatch(g) and not gates_for(r.get('gates', '-'), g) or g in SUBLOGS and not gates_for(r.get('reps', '-'), g)]


def unproven(a):
    """Groups whose transport the driver could not judge: refused at start. An rdma group needs the member proof (D63), and
    the proof exists for Q cells, the own-run batches and the soaks."""
    bad = []
    for g, x in a.groups_all.items():
        if x['proof'] not in ('-', '@members'):
            bad.append(f'{g}: unknown proof {x["proof"]!r}')
        elif x['proof'] == '@members' and not (CELL.fullmatch(g) or g in SUBLOGS + SOAKS):
            bad.append(f'{g}: no member proof exists for it')
        elif x['proof'] == '-' and (a.transport if x['transport'] == 'any' else x['transport']) == 'rdma':
            bad.append(f'{g}: rdma without a member proof')
    return bad


def select(plan, a):
    rows = {x for x in (a.rows or '').split(',') if x}
    groups = {x for x in (a.groups or '').split(',') if x}
    unknown = (rows - {r['row'] for r in plan}) | (groups - set(a.groups_all))
    if unknown:
        sys.exit(f'candidate_run: not in the plan: {", ".join(sorted(unknown))}')
    keep = [r for r in plan if (not rows and not groups) or r['row'] in rows or groups & set(r['groups'].split(','))]
    need = {g for r in keep for g in r['groups'].split(',') if g in a.groups_all}
    return keep, [g for g in a.groups_all if g in need]  # groups in file (run) order


def inside_git(path):
    p = Path(path).resolve()
    while not p.exists():
        p = p.parent
    return subprocess.run(['git', '-C', str(p), 'rev-parse', '--is-inside-work-tree'], capture_output=True).returncode == 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--plan', default=str(HERE / 'candidate_plan.tsv'))
    p.add_argument('--groups-file', default=str(HERE / 'candidate_groups.tsv'))
    p.add_argument('--rows', help='comma list of K rows')
    p.add_argument('--groups', help='comma list of run groups')
    p.add_argument('--list', action='store_true')
    p.add_argument('--dry', action='store_true')
    p.add_argument('--combine', nargs='+', metavar='DIR', help='print the table of several finished attempts')
    p.add_argument('--ignore', action='append', default=[], metavar='DIR:GROUP', help='with --combine: after reading its log, leave one inconclusive (NOTRUN) group of one attempt out; a FAIL cannot be ignored')
    p.add_argument('--incomplete-ok', action='store_true', help='with --combine: accept an interrupted or crashed attempt and fold in its recorded FAILs')
    p.add_argument('--skip', default='', help='comma list of groups this attempt leaves out; their checks read SKIP (a dry run without the long soaks)')
    p.add_argument('--transport', choices=('tcp', 'rdma'), default='tcp', help='what this host can run')
    p.add_argument('--src')
    p.add_argument('--faults')
    p.add_argument('--sha')
    p.add_argument('--dir')
    p.add_argument('--copy-to', help='where group DC copies and verifies its output (absolute, outside --dir and Git); without it DC is NOTRUN')
    p.add_argument('--rdma-dev')
    p.add_argument('--rdma-ip')
    p.add_argument('--make-test', help='a directory with timings.tsv, summary.txt and commit (the candidate) of a make test-all run')
    a = p.parse_args(argv)
    if a.combine:
        text, bad = combine(a.combine, a.incomplete_ok, a.ignore, a.plan)
        print(text)
        return 1 if bad else 0
    plan = table(a.plan)
    a.groups_all = {g['group']: g for g in table(a.groups_file)}
    if bad := unanswered(plan) + unproven(a):
        p.error('; '.join(bad))
    rows, groups = select(plan, a)
    if a.list:
        for r in rows:
            print('\t'.join(r[k] for k in ('row', 'tier', 'groups', 'transport', 'members', 'wall_min')))
        for g in groups:
            x = a.groups_all[g]
            print(f'GROUP {g}\t{x["transport"]}\t{x["wall_min"]} min\tceiling {x["timeout_s"]} s ({x["ceiling_src"]})\t{x["command"]}')
        return 0
    missing = [k for k in ('src', 'faults', 'sha', 'dir') if not getattr(a, k)]
    if missing:
        p.error('needs --' + ', --'.join(missing))
    if not re.fullmatch(r'[0-9a-f]{9,40}', a.sha):
        p.error('--sha must be 9 to 40 lowercase hexadecimal digits')
    if a.transport == 'rdma' and not (a.rdma_dev and a.rdma_ip):
        p.error('--transport rdma needs --rdma-dev and --rdma-ip')
    if inside_git(a.dir):
        p.error(f'--dir {a.dir} is inside a Git tree: raw artifacts stay outside Git')
    if a.copy_to and (not Path(a.copy_to).is_absolute() or inside_git(a.copy_to)
                      or Path(a.dir).resolve() in (Path(a.copy_to).resolve(), *Path(a.copy_to).resolve().parents)):
        p.error(f'--copy-to {a.copy_to}: an absolute path outside --dir and outside Git')
    if a.copy_to and (Path(a.copy_to) / 'decoder').exists():
        p.error(f'--copy-to {a.copy_to}: {a.copy_to}/decoder exists: one destination per attempt')
    out = Path(a.dir)
    if out.exists() and any(out.iterdir()):
        p.error(f'--dir {out} is not empty: one directory is one attempt; use a new one and --combine')
    skip = {x for x in a.skip.split(',') if x}
    if skip - set(a.groups_all):
        p.error(f'--skip: not a group: {", ".join(sorted(skip - set(a.groups_all)))}')
    todo = [g for g in groups if g not in skip and not a.groups_all[g]['command'].startswith('@') and a.groups_all[g]['transport'] in ('any', a.transport)]
    done = {}
    if a.dry:
        for g in groups:
            print(f'{g}\t{"run" if g in todo else "SKIP (--skip)" if g in skip else "SKIP (needs " + a.groups_all[g]["transport"] + ")"}\tceiling {a.groups_all[g]["timeout_s"]} s\t{expand(a.groups_all[g]["command"], a)}')
        print('\n'.join(emit(rows, done, a, None)[0]))
        return 0
    for t in (a.src, a.faults):
        if not Path(t).is_dir():
            p.error(f'{t} is not a directory')
    q = importlib.util.module_from_spec(importlib.util.spec_from_file_location('qualify', HERE / 'qualify.py'))
    q.__spec__.loader.exec_module(q)
    for t in (a.src, a.faults):  # the identity gate of scripts/qualify.py
        exe = Path(t) / 'efsd'
        if not exe.is_file():
            sys.exit(f'candidate_run: {exe} is missing: build the tree first')
        verdict, why = q.candidate_mismatch(q.identity_key(subprocess.run([str(exe), '--version'], capture_output=True, text=True, timeout=30).stdout), a.sha)
        if verdict:
            sys.exit(f'candidate_run: {t}: {why}')
    pin = (HERE / 'deps/libfuse.version').read_text().strip()
    loaded = []  # one libfuse for every measurement: what each tree's efs-fuse loads at run time, io_uring marker included
    for t in dict.fromkeys((a.src, a.faults)):
        exe = Path(t) / 'efs-fuse'
        if not exe.is_file():
            if t == a.src:
                sys.exit(f'candidate_run: {exe} is missing: build the tree first')
            continue  # the groups that need it in the faults tree build it there, where make checks the pin
        m = re.search(r'(?m)^libfuse (\S+)( io_uring=\S+)?$', subprocess.run([str(exe), '--version'], capture_output=True, text=True, timeout=30).stdout)
        if not m or m.group(1) != pin:
            sys.exit(f'candidate_run: {exe} loads libfuse {m.group(1) if m else "unknown"}, not the pinned {pin}')
        loaded.append(f'{exe}: libfuse {pin}{m.group(2) or " io_uring=unknown"}')
    if len({x.split(': ', 1)[1] for x in loaded}) > 1:
        sys.exit('candidate_run: the trees load different libfuse builds: ' + '; '.join(loaded))
    (out / 'logs').mkdir(parents=True, exist_ok=True)
    put(out / 'logs' / 'libfuse.log', ''.join(x + '\n' for x in loaded))
    print('\n'.join(loaded))
    interrupted = False
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    for s in STOPS - {signal.SIGINT}:
        if signal.getsignal(s) != signal.SIG_IGN:
            signal.signal(s, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    try:
        for g in todo:  # once each; a failed group is not retried
            done[g] = dict(group=g, status='started', rc='', wall_s='0', log=f'logs/{g}.log', verdict='NOTRUN', note='started, no record')
            emit(rows, done, a, out)  # the started line is on disk before the group runs
            rec = done[g] = run_group(g, a, out)
            emit(rows, done, a, out)
            signal.pthread_sigmask(signal.SIG_UNBLOCK, STOPS)  # a pending stop request arrives here, after the record
            if rec['status'] == 'interrupted':
                interrupted = True
                break
    except KeyboardInterrupt:
        interrupted = True
    finally:
        try:
            md, count = emit(rows, done, a, out)
        finally:  # also when the driver dies in a group: a mask left blocked is inherited by every process started after
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    put(out / 'complete', 'interrupted\n' if interrupted else 'complete\n')  # last: a directory without it did not finish
    emit(rows, done, a, out)  # seal it into SHA256SUMS
    print('\n'.join(md))
    return 1 if interrupted or count['FAIL'] or any(d['verdict'] == 'FAIL' or d['status'] == 'timeout' for d in done.values()) else 0


if __name__ == '__main__':
    sys.exit(main())
