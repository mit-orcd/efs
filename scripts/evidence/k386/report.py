#!/usr/bin/env python3
"""K386: summarise the trace.log files of a same_chunk_writers run: report.py TRACE.log..."""
import re, sys
kv = lambda s: {k: int(v) for k, v in re.findall(r'(\w+)=(-?\d+)', s)}
runs, calls, long_handlers, fsync_handler_max = [], {'write': 0, 'fsync': 0}, {'write': 0, 'fsync': 0}, 0
for f in sys.argv[1:]:
    for l in open(f, errors='replace'):
        m = re.search(r'handler call=(\w+) tid=\d+ enter_ms=\d+ ms=(\d+)', l)
        if m:
            long_handlers[m[1]] += int(m[2]) >= 8000
            if m[1] == 'fsync': fsync_handler_max = max(fsync_handler_max, int(m[2]))
        m = re.search(r'report-run (.*)', l)
        if m: runs.append(kv(m[1]))
        m = re.search(r'slow writer=\d mount=\w+ call=(\w+) start=[\d.]+ s=([\d.]+)', l)
        if m: calls[m[1]] += float(m[2]) >= 8
print(f'calls over 8 s: {calls}; handlers that ran 8 s or more: {long_handlers}; longest fsync handler {fsync_handler_max} ms')
runs.sort(key=lambda r: -r['ms'])
print(f'REPORT runs over 2 s: {len(runs)}')
for r in runs[:6]: print(' ', ' '.join(f'{k}={v}' for k, v in r.items() if k != 'ino'))
if runs:
    n = sum(r['rounds'] for r in runs); t = sum(r['ms'] for r in runs)
    print(f"all of them: rounds={n} ms/round={t / n:.0f} stale={sum(r['stale'] for r in runs)} aborted={sum(r['aborted_all'] for r in runs)} "
          f"busy={sum(r['busy'] for r in runs)} renew_applied={sum(r['renew_applied'] for r in runs)} renew_epoch={sum(r['renew_epoch'] for r in runs)} "
          + ' '.join(f"{k}%={100 * sum(r[k] for r in runs) / t:.0f}" for k in ('rpc_ms', 'replay_ms', 'stale_sleep_ms', 'abort_pace_ms')))
