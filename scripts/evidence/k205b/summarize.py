#!/usr/bin/env python3
"""python3 summarize.py <run dir> ...: one block per K205 stopped-member run kept by run_stall.sh.

valid    both transports in the log as asked, stall about [3, 43], no writer capped.
write    per file: every errno, short counts, longest call, fsync/close, read-back.
mount    the counts and lines of put-ticket and node-waiter-cut in mnt.log.
path a   a running member (n1, n2; member 3 is the stopped one) logged a forward that took 20 s or more
         (trace_forward.py's forward-slow line); that wait is the server path of K205, fixed elsewhere."""
import json, os, re, sys
from pathlib import Path

for arg in sys.argv[1:]:
    d = Path(arg)
    run = (d / 'run.log').read_text(errors='replace')
    line = [x for x in run.splitlines() if x.startswith('K201 stall_long ')]
    if not line:
        print(f'== {d.name} NO RESULT\n' + run[-1500:])
        continue
    o = json.loads(line[-1][len('K201 stall_long '):])
    if 'f' not in o or 'fsync' not in o.get('g', {}):
        print(f'== {d.name} INCOMPLETE\n' + run[-1500:])
        continue
    want = d.name.split('-')[0]
    said = ' | '.join(o.get('transport', []))
    names = [x.split(':')[0] for x in o.get('transport', []) if want in x]
    a, b = o['stall']
    valid = {'efsd', 'efs-fuse'} <= set(names) and 2.5 <= a <= 4 and 42 <= b <= 45 and \
        not any(o[n]['capped'] for n in 'fg')
    mnt = (d / 'mnt.log').read_text(errors='replace').splitlines()
    ticket = [x for x in mnt if 'put-ticket' in x]
    cut = [x for x in mnt if 'node-waiter-cut' in x]
    slow = []
    for i in (1, 2):
        for x in (d / f'n{i}.log').read_text(errors='replace').splitlines():
            m = re.search(r'forward-slow .*?\bms=(\d+)', x)
            if m and int(m.group(1)) >= 20000:
                slow.append(f'n{i}: {x[x.index("forward-slow"):]}')
    bad = any(o[n]['errno'] or o[n]['short'] for n in 'fg')
    print(f"== {d.name} valid={valid} app={'ERRNO-OR-SHORT' if bad else 'full'} path_a={bool(slow)} stall={o['stall']}")
    if not valid:
        print('   transport', said)
    for n in 'fg':
        v = o[n]
        print(f"   {n}: errno={v['errno']} errors={v['errors']} first={v['first_errors'][:3]} short={v['short']} "
              f"{v['first_shorts'][:3]} longest={v['longest_call']} fsync={v['fsync']} close={v['close']} "
              f"readback_wrong={v['readback']['MiB_wrong']} size_ok={v['readback']['size'] == v['readback']['accepted_to']}")
    print(f'   put-ticket={len(ticket)} node-waiter-cut={len(cut)} '
          f"write-admission-fail={sum('write-admission-fail' in x for x in mnt)}")
    for x in cut + ticket[:int(os.environ.get('K205B_LINES', 6))]:
        print('     ' + x[:220])
    for x in slow[:6]:
        print('   a| ' + x[:220])
