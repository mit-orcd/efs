#!/usr/bin/env python3
"""python3 open_after_abort.py <built tree> after-abort-write | after-abort-truncate

The K205 second order (scripts/evidence/k205/forced_prepare.py, needs `make all tests/faults/efsd`) run unchanged but
for four additions: when the halted member was stopped, when the second mount's open() started, that mount's threads'
stacks (eu-stack) 3, 8 and 13 s after the call was started, and at the end its log lines from the stop to the open()'s
return, in seconds from the open()'s start. Prints forced_prepare's own line, then one line `OPEN <json>`.
EFS_TRANSPORT, EFS_RDMA_DEV and EFS_K205_PORTS as there; the run's directory stays under TMPDIR.
"""
import calendar, json, re, sys, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
script = tree / 'scripts/evidence/k205/forced_prepare.py'
src = script.read_text()


def patch(old, new):
    global src
    assert src.count(old) == 1, f'forced_prepare.py changed: {src.count(old)} matches of {old!r}'
    src = src.replace(old, new)


patch("t = time.monotonic()\nfd = os.open(path, os.O_WRONLY)\n",
      "t = time.monotonic()\nr['open_at'] = time.time()\nfd = os.open(path, os.O_WRONLY)\n")
patch("c.procs[TARGET].send_signal(signal.SIGSTOP)\n        out['tx'] = tx\n",
      "c.procs[TARGET].send_signal(signal.SIGSTOP)\n        out['stopped_at'] = time.time()\n        out['tx'] = tx\n")
# No descriptor on a mount is held here, so starting the sampler cannot wait on a flush.
patch("        release(path(REPLY, THIRD))\n        done(t2, 'second')\n",
      "        release(path(REPLY, THIRD))\n"
      "        procs.append(subprocess.Popen(['/bin/sh', '-c', 'at=0; for t in 3 8 13; do sleep $((t - at)); at=$t; '\n"
      "            'kill -0 $2 2>/dev/null || exit 0; timeout 20 eu-stack -p $1 > $3/stack-open-$t.log 2>&1; done',\n"
      "            'sh', str(b.p.pid), str(t2.pid), str(c.dir)]))\n"
      "        done(t2, 'second')\n")

g = {'__name__': '__main__', '__file__': str(script)}
code = 0
try:
    exec(compile(src, str(script), 'exec'), g)
except SystemExit as e:
    code = e.code

out, c = g['out'], g['c']
second = out.get('second', {})
if 'open_at' in second and 'stopped_at' in out:
    t0, lines = second['open_at'], []
    for line in (c.dir / 'mnt2.log').read_text(errors='replace').splitlines():
        m = re.search(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z', line)
        if not m:
            continue
        at = calendar.timegm(time.strptime(m.group(1), '%Y-%m-%dT%H:%M:%S')) + float(m.group(2) or 0)
        if out['stopped_at'] <= at <= t0 + second['open_s'] + .05:
            lines.append('%+.3f %s' % (at - t0, line[m.end():].strip()[:240]))
    stacks = {}
    for t in (3, 8, 13):
        p = c.dir / f'stack-open-{t}.log'
        if t < second['open_s'] and p.exists():
            chains = []
            for block in p.read_text(errors='replace').split('TID ')[1:]:
                names = re.findall(r'^#\d+ +0x[0-9a-f]+(?: - \d+)? +(\S+)', block, re.M)
                if any(re.search(r'lookup|getattr|declare|exchange|ll_open', n) for n in names):
                    chains.append(' < '.join(n for n in names if re.match(r'(efs|rpc|node|ll)_', n))[:300])
            stacks[t] = chains
    print('OPEN', json.dumps({'case': out['case'], 'verdict': out['verdict'], 'open_s': second['open_s'],
                              'open_after_stop_s': round(t0 - out['stopped_at'], 3), 'stacks': stacks,
                              'mount_lines': lines}), flush=True)
else:
    print('OPEN', json.dumps({'case': out.get('case'), 'verdict': 'NOTRUN: no second open()'}), flush=True)
sys.exit(code)
