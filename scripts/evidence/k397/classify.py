#!/usr/bin/env python3
"""K397 wall-clock diagnostics from timed.py and exchanges.py. Never a release verdict.

Usage: classify.py 'st*/c-*/mnt1-*.log'. Each physical file is one log instance.
Exit 2 indicates missing or ambiguous evidence. Exit 0 means readable diagnostics only.
"""
import collections
import datetime
import glob
import json
import os
from pathlib import Path
import re
import sys

MS = 1_000_000  # ns; compare before truncating elapsed time for display
STAMP = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z (.+)')
EXCHANGE = re.compile(r'nid=\d+ grp=\d+ cmd=(\d+) (?:noconn|xrc=(-?\d+) rc=(-?\d+) ms=-?\d+)')


def utc_ns(match):
    date = datetime.datetime.strptime(match[1], '%Y-%m-%dT%H:%M:%S')
    delta = date - datetime.datetime(1970, 1, 1)  # both UTC, never convert via local time
    return (delta.days * 86400 + delta.seconds) * 10**9 + int((match[2] or '').ljust(9, '0'))


def proxies(call, events, tails):
    """Historical windows only. No proof of forward progress or of a retry deadline."""
    start, end = call['start_ns'], call['end_ns']
    prev = last = start
    last_line = call['start']
    move = delegation = None
    waits = 0
    admission = None
    for line, now, kind, body in events:
        begin = re.fullmatch(r'admit-begin ino=(\d+) ci=(\d+)', body)
        finish = re.fullmatch(r'admit-end ino=(\d+) ci=(\d+) rc=-?\d+', body)
        if kind == 'x':
            x = EXCHANGE.fullmatch(body)
            if not x:
                return 'malformed exchange'
            last, last_line = now, line
            if x[1] in ('39', '112') and admission is None:
                return 'unbound exchange'
            ok = x[2] == x[3] == '0'
            if x[1] == '39' and ok:
                move = now
            if x[1] == '112':
                if delegation is None:
                    delegation = prev
                if ok:
                    delegation = None
        elif begin and admission is None and begin[1] == call['ino']:
            admission = begin.groups()
        elif finish and admission == finish.groups():
            admission = delegation = None
        elif admission and re.fullmatch(r'admit-(generation|ledger|session) rc=-?\d+', body):
            if body.startswith('admit-ledger') and delegation is not None:
                waits += now - delegation >= 25000 * MS
                delegation = None
        else:
            return 'unmatched or malformed admission'
        prev = now
    if admission is not None:
        return 'missing admission end'
    gap = end - (start if move is None else move)
    call.update(admit_ok_ms=None if move is None else (move-start)//MS,
                since_admit_or_start_ms=gap//MS, proxy_over_32s=gap > 32000*MS,
                delegation_25s_proxies=waits)
    if last_line != call['start'] and end-last < 5000*MS:
        call['tail_proxy'] = 'recent exchange'
    else:
        seen = {tag for line, now, tag in tails[call['ino']]
                if last_line < line and last <= now and line < call['end']+40 and abs(now-end) < 500*MS}
        call['tail_proxy'] = '+'.join(sorted(seen)) or 'unrecorded'


def classify(lines):
    calls, issues, active = [], [], {}
    tails = collections.defaultdict(list)
    previous = None

    def issue(line, reason, affected):
        issues.append([line, reason])
        for call in affected:
            call['incomplete'] = True

    for line, raw in enumerate(lines, 1):
        if not raw.endswith('\n'):
            issue(line, 'unterminated record', active.values())
            continue
        stamp = STAMP.fullmatch(raw.rstrip('\r\n'))
        try:
            if not stamp:
                raise ValueError
            now = utc_ns(stamp)
        except ValueError:
            issue(line, 'bad UTC stamp', active.values())
            continue
        if previous is not None and now < previous:
            issue(line, 'clock reversal', active.values())
        previous = now
        msg = stamp[3]
        tail = re.match(r'(report-loop|dcache-flush-fail) ino=(\d+)(?: |$)', msg)
        if tail:
            tails[tail[2]].append((line, now, tail[1]))
        if not msg.startswith(('k397t', 'k397x')):
            continue
        tag = re.fullmatch(r'k397([tx]) tid=(\d+) (.+)', msg)
        if not tag:
            issue(line, 'malformed tag', active.values())
            continue
        kind, tid, body = tag.groups()
        begin = re.fullmatch(r'fsync-begin ino=(\d+)', body)
        end = re.fullmatch(r'fsync-end rc=(0|-?[1-9]\d{0,9})', body)
        if kind == 't' and begin:
            call = dict(tid=tid, ino=begin[1], start=line, start_ns=now, events=[], incomplete=False)
            calls.append(call)
            if tid in active:
                issue(line, 'overlapping tid', [active[tid], call])
                call['depth'] = active[tid].get('depth', 1) + 1
            active[tid] = call
        elif kind == 't' and end:
            if tid not in active:
                issue(line, 'orphan end', [])
                continue
            call = active[tid]
            if 'depth' in call:
                call['depth'] -= 1
                issue(line, 'ambiguous end', [call])
                if not call['depth']:
                    del active[tid]
                continue
            del active[tid]
            call.update(end=line, end_ns=now, rc=int(end[1]))
        elif body.startswith('fsync'):
            issue(line, 'malformed boundary', [active[tid]] if tid in active else [])
        elif tid in active:
            active[tid]['events'].append((line, now, kind, body))
    for call in active.values():
        issue(call['start'], 'missing end', [call])
    if not calls:
        issue(0, 'no calls', [])
    for call in calls:
        events = call.pop('events')
        if call['incomplete']:
            continue
        elapsed = call['end_ns'] - call['start_ns']
        call.update(elapsed_ms=elapsed//MS, eio_over_31s=call['rc'] == -5 and elapsed > 31000*MS)
        error = proxies(call, events, tails)
        if error:
            issue(call['start'], error, [call])
    # An inode-only tail has no TID. Do not assign it to competing calls.
    by_inode = collections.defaultdict(list)
    for call in calls:
        by_inode[call['ino']].append(call)
    for group in by_inode.values():
        for call in group:
            if call.get('tail_proxy', 'unrecorded') in ('recent exchange', 'unrecorded'):
                continue
            if any(other is not call and other['start_ns'] <= call['end_ns'] + 500*MS
                   and ('end_ns' not in other or other['end_ns'] > call['end_ns'] - 1000*MS) for other in group):
                call['tail_proxy'] = 'ambiguous'
                issues.append([call['end'], 'ambiguous inode tail'])
    return calls, issues


def main(patterns):
    selected = []
    incomplete = False
    paths, seen, duplicates = [], {}, []
    for pattern in patterns:
        matches = glob.glob(pattern)
        if not matches:
            print(json.dumps(dict(unmatched=pattern)))
            incomplete = True
        paths.extend(sorted(matches))
    if not patterns:
        print(json.dumps(dict(issues=[[0, 'no input logs']])))
    for path in paths:
        try:
            with Path(path).open(errors='replace', newline='') as stream:
                stat = os.fstat(stream.fileno())
                identity = stat.st_dev, stat.st_ino
                if identity in seen:
                    duplicates.append(dict(path=path, first=seen[identity]))
                    continue
                seen[identity] = path
                calls, issues = classify(stream)
        except OSError as error:
            calls, issues = [], [[0, str(error)]]
        print(json.dumps(dict(log=path, calls=calls, issues=issues)))
        incomplete |= bool(issues)
        selected.extend(c for c in calls if not c['incomplete'] and c['eio_over_31s'])
    print(json.dumps(dict(diagnostic='UTC wall only, 30 s gate unresolved',
                          incomplete=incomplete or not paths, logs=len(seen), ignored_duplicates=duplicates,
                          eio_over_31s=len(selected), proxy_over_32s=sum(c['proxy_over_32s'] for c in selected),
                          neither_proxy=sum(not c['proxy_over_32s'] and not c['delegation_25s_proxies'] for c in selected),
                          delegation_25s_histogram=collections.Counter(c['delegation_25s_proxies'] for c in selected),
                          tail_proxies=collections.Counter(c['tail_proxy'] for c in selected))))
    return 2 if incomplete or not paths else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
