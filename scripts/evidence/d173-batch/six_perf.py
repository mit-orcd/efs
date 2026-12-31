#!/usr/bin/env python3
"""Self CPU samples from perf script --ns -F time,ip,sym,dso on one PID.

Use pipefail and also check perf's stderr for lost records. The process
label is informational. Keep library and unresolved samples in all shares.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

TRIM = 20_000_000
SAMPLE = re.compile(r'(\d+)\.(\d{9}):\s+(?:0x)?[\da-fA-F]+\s+(.+?)\s+\(.+\)')
CLONE = re.compile(r'(?:\.(?:(?:isra|constprop|part|llvm)\.\d+|cold(?:\.\d+)?))+$')


def windows(lines):
    spans = {}
    for line in lines:
        name, start, end = line.rstrip('\n').split('\t')
        a, b = int(start), int(end)
        if not name or name in spans or a < 0 or b-a <= 2*TRIM:
            raise ValueError(f'invalid phase: {line!r}')
        if any(a < y and x < b for x, y in spans.values()):
            raise ValueError(f'overlapping phase: {name}')
        spans[name] = a, b
    if not spans:
        raise ValueError('empty phase list')
    return spans


def summarize(lines, spans, offset, exe):
    counts = {name: Counter() for name in spans}
    first, last = {}, {}
    seen = unknown = assigned = 0
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        m = SAMPLE.fullmatch(line.strip())
        if not m:
            raise ValueError(f'unexpected perf line {i}: {line[:200]!r}')
        when = int(m[1])*1_000_000_000 + int(m[2]) + offset
        symbol = re.sub(r'\+0x[\da-fA-F]+$', '', m[3].strip())
        symbol = CLONE.sub('', symbol)
        seen += 1
        if symbol in ('[unknown]', 'unknown', '??') or re.fullmatch(r'0x[\da-fA-F]+', symbol):
            symbol = '[unknown]'
            unknown += 1
        for name, (start, end) in spans.items():
            if start + TRIM <= when < end - TRIM:
                rel = when-start
                first[name] = min(first.get(name, rel), rel)
                last[name] = max(last.get(name, rel), rel)
                counts[name][symbol] += 1
                assigned += 1
                break
    if not assigned:
        raise ValueError(f'no samples in measured intervals ({seen} seen), check time base')
    phases = {}
    for name, count in counts.items():
        n = sum(count.values())
        phases[name] = dict(n=n, unknown=count['[unknown]'],
                            first_ns=first.get(name), last_ns=last.get(name),
                            top=[[s, c, round(100*c/n, 2)] for s, c in count.most_common(15)])
    return dict(exe=exe, offset_ns=offset, trim_ns=TRIM, seen=seen, assigned=assigned,
                unknown=unknown, phases=phases)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe', choices=['efsd', 'six'], required=True)
    p.add_argument('--offset-ns', type=int, required=True, help='realtime minus monotonic')
    p.add_argument('--phases', type=Path, required=True, help='TSV: name, start ns, end ns')
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    spans = windows(args.phases.read_text().splitlines())
    data = summarize(sys.stdin, spans, args.offset_ns, args.exe)
    with args.out.open('x') as f:
        json.dump(data, f, separators=(',', ':'))
        f.write('\n')
