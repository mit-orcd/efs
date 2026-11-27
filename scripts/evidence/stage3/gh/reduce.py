#!/usr/bin/env python3
"""Fail-closed private server G/H census; never invent client/file attribution."""
import argparse
import hashlib
import json
from pathlib import Path
import re

LIMIT = 16 * 1024 * 1024
CAPACITY = 65536
PHASES = ('hold', 'mu', 'append', 'spin', 'persist', 'mu_after', 'propose',
          'commit_apply', 'wake', 'verdict', 'apply', 'cover', 'report_mu')


def exact(row, fields):
    if not isinstance(row, dict) or set(row) != set(fields.split()):
        raise ValueError('unknown/missing fields')


def uint(value, minimum=0, maximum=(1 << 64)-1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('invalid unsigned integer')
    return value


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError('duplicate JSON key')
        result[k] = v
    return result


def reduce_stream(raw, session, source):
    if len(raw) > LIMIT or not raw.endswith(b'\n'):
        raise ValueError('oversized/truncated input')
    rows = [json.loads(line, object_pairs_hook=unique) for line in raw.splitlines()]
    if len(rows) < 2:
        raise ValueError('missing capture boundaries')
    start, end = rows[0], rows[-1]
    exact(start, 'kind schema session source host pid capacity')
    exact(end, 'kind events lost clock_bad incomplete')
    if start['kind'] != 'start' or uint(start['schema']) != 1 or end['kind'] != 'end':
        raise ValueError('wrong schema/boundary')
    if (not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', session) or
            not re.fullmatch(r'[0-9a-f]{64}', source) or
            (start['session'], start['source']) != (session, source)):
        raise ValueError('session/source mismatch')
    if not isinstance(start['host'], str) or not re.fullmatch(r'(?:[0-9a-f]{2}){1,255}', start['host']):
        raise ValueError('invalid host identity')
    uint(start['pid'], 1); uint(start['capacity'], 1, CAPACITY)
    if any(uint(end[k]) for k in ('lost', 'clock_bad', 'incomplete')):
        raise ValueError('lost/overflow/clock/in-flight records')
    if uint(end['events'], 0, start['capacity']) != len(rows)-2:
        raise ValueError('terminal count mismatch')
    commits, phases, waits, clocks, pending = {}, {}, [], {}, {}
    callbacks = 0
    for seq, row in enumerate(rows[1:-1], 1):
        exact(row, 'seq kind thread ns a b c d')
        for value in row.values(): uint(value)
        if row['seq'] != seq or not row['thread'] or not row['ns']:
            raise ValueError('sequence gap/reordering or missing thread/time')
        kind, thread, ns, a, b, c, d = (row[k] for k in ('kind', 'thread', 'ns', 'a', 'b', 'c', 'd'))
        if ns < clocks.get(thread, 0):
            raise ValueError('thread clock reset')
        clocks[thread] = ns
        if kind == 1:
            uint(a, 0, 255); uint(b, 1); uint(c, 1); uint(d, 0, 255)
            key, value = (a, b), (c, d)
            if key in commits and commits[key] != value:
                raise ValueError('conflicting committed group/index/term/tag')
            commits[key] = value; callbacks += 1
        elif kind == 2:
            uint(a, 0, len(PHASES)-1)
            if c or d or b > ns//1000:
                raise ValueError('invalid phase duration/payload')
            phases.setdefault(PHASES[a], []).append(b)
        elif kind in (3, 4):
            uint(a, 0, 255); uint(b, 1); uint(c)
            key = (a, b, c)
            if kind == 3:
                if d or thread in pending:
                    raise ValueError('nested/invalid server wait')
                pending[thread] = (key, ns)
            else:
                if thread not in pending or pending[thread][0] != key:
                    raise ValueError('unmatched server wait')
                _, begin = pending.pop(thread)
                waits.append(dict(group=a, index=b, term=c, term_constraint='exact' if c else 'unspecified', rc=d if d < (1 << 63) else d-(1 << 64), duration_ns=ns-begin))
        else:
            raise ValueError('unknown event')
    if pending:
        raise ValueError('unfinished server wait')
    return dict(host=start['host'], pid=start['pid'], input_sha256=hashlib.sha256(raw).hexdigest(),
                events=len(rows)-2, callbacks=callbacks, commits=commits,
                phases={name: dict(n=len(values), sum_us=sum(values), max_us=max(values),
                                   mean_us=sum(values)/len(values)) for name, values in phases.items()},
                server_waits=waits)


def summarize(captures, session, source):
    if not 1 <= len(captures) <= 64:
        raise ValueError('expected 1..64 process captures')
    parsed = [reduce_stream(raw, session, source) for raw in captures]
    if len({(p['host'], p['pid']) for p in parsed}) != len(parsed):
        raise ValueError('duplicate process lifetime; use separate sessions after restart')
    commits = {}
    for p in parsed:
        for key, value in p.pop('commits').items():
            if key in commits and commits[key] != value:
                raise ValueError('replicas disagree on committed identity')
            commits[key] = value
    histogram = {}
    for term, tag in commits.values():
        histogram[str(tag)] = histogram.get(str(tag), 0)+1
    return dict(verdict='PASS', meaning='complete supplied server captures only',
                session=session, source=source, processes=parsed,
                committed_entries=len(commits), committed_tags=histogram,
                per_file_histogram=None, writer_blocked_rounds=None,
                handoff_latency_us=None, phases_additive=False,
                observation_overhead='NOTRUN: requires paired disabled/enabled workload captures',
                population_coverage='NOTRUN: expected daemon roster and workload boundaries not established',
                live_gates={k:'NOTRUN' for k in ('P1', 'private_AB', 'affected_Stage2', 'P3-G', 'P3-H', 'P4')},
                performance_comparable=False)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--session', required=True)
    p.add_argument('--source', required=True)
    p.add_argument('captures', type=Path, nargs='+')
    a = p.parse_args()
    raw = []
    for path in a.captures:
        with path.open('rb') as f: raw.append(f.read(LIMIT+1))
    print(json.dumps(summarize(raw, a.session, a.source), indent=2, sort_keys=True))
