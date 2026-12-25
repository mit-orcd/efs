#!/usr/bin/env python3
"""K387C's one allowed red, if the user accepts it: every failed call has the shape of K510 (SETATTR's fixed 8 s) or of
K395 (a member at its connection cap does not take its leader's connection).

usage: k510_judge.py P10_OUT TCP_DIR       part 10a (TCP_DIR: <store>/c/tcp)
       k510_judge.py --cell LOG LINE_DIR   part 7c (LOG: the k387 line's output; LINE_DIR: <store>/k387)
Exit 0 and one ALLOWED line when the only red has these names; else exit 1 and the reason. The item is never counted as
passed. For the run: the cell's failure is "a writer call failed"; the failed writer calls are those the cell counts, at
most 4 (both names together); a mount met a full member (the restart was reached); in part 10a every other item PASS.
K510, a call back before 30 s: open() (the writer's has O_TRUNC), truncate() or ftruncate(); within 0.5 s before it
returned the mount's log has "retry-stop type=47|63 ... reason=deadline" and, for EIO, "reply-eio call=ll_setattr_run
ms=N" with N 7900 to 8200 (the step), or for EBUSY "conn pool node=N checkout deadline reached", where the whole call of
7.9 to 8.2 s stands in for the step (reply-eio is printed for EIO only, so no line times an EBUSY step). The checkout
line is printed for a mount's first 10 timeouts and then every 100th: an EBUSY without it is red.
K395, a call back at 30 s or later (p3_judge.py's bound): fsync() or close() with EIO. The window is member 3's new
process's own (member 3 is fixed: the cell restarts member 3; another member is red), from its first "accept-starved: set" after its start line to its "cleared", with no change left unprinted
inside; it lies inside the call, the call returns within 0.5 s after "cleared", and the window with the restart (from the
old process's shutdown line) covers all but the first 3 s of the call.
Not checked here: whether the failed calls' bytes were stored. If they were not, the red has no name."""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from p3_judge import early

CELL = 'K387C'
CELL_FAIL = 'K387 gate: FAIL restart: a writer call failed'
CLUSTER = 'k387/rt/c/k387cap-gate-1'
MOST = 4
TS = r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3})Z '
REPLY = re.compile(TS + r'reply-eio call=ll_setattr_run ms=(\d+)$', re.M)
STOP = re.compile(TS + r'inode-rpc: retry-stop type=(?:47|63) .*reason=deadline ', re.M)
POOL = re.compile(TS + r'efs: conn pool node=\d+ checkout deadline reached ', re.M)


def stamp(text):
    return datetime.strptime(text, '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=timezone.utc).timestamp()


def read(path):
    return Path(path).read_text(errors='replace')


DOWN = re.compile(TS + r'shutdown: outcome=')
UP = re.compile(TS + r'efsd .*: node \d+ listening on ')
STARVED = re.compile(TS + r'accept-starved: (set|cleared) \((.*)\)$')


def restarted(log):
    """(old process's shutdown, new process's first "set", its "cleared"), or None"""
    down = up = since = None
    for line in log.splitlines():
        if down is None:
            m = DOWN.match(line)
            down = m and stamp(m[1])
        elif not up:
            up = UP.match(line)
        elif m := STARVED.match(line):
            if since is None:
                since = stamp(m[1]) if m[2] == 'set' else None
            elif 'changes not printed' in m[3]:
                return None
            elif m[2] == 'cleared':
                return down, since, stamp(m[1])
    return None


def k395(o, what, member):
    """why o is not K395, or None"""
    if o['op'] not in ('fsync', 'close') or o['rc'] != 'EIO':
        return 'another shape: ' + what
    if member is None:
        return 'no restart of member 3 with an accept-starved window of its new process for ' + what
    down, since, cleared = member
    start, end = o['wall'], o['wall'] + o['secs']
    if since < start or not -0.001 <= end - cleared <= 0.5:
        return 'the window is not inside the call, ending within 0.5 s of its return: ' + what
    if down - start > 3:
        return 'the window and the restart leave more than the first 3 s of the call: ' + what
    return None


def judge(cell_log, base):
    """(None, (names, window text), the calls) when every failed call has a name, else (why not, name, [])"""
    if CELL_FAIL not in read(cell_log).splitlines():
        return 'the cell did not fail at "%s"' % CELL_FAIL, 'K510', []
    counted = re.findall(r'^RL CELL .*"writer_failed_calls": (\d+)\}', read(base / 'k387/rt.log'), re.M)
    if len(counted) != 1 or int(counted[0]) < 1:
        return 'no single RL CELL line with failed calls', 'K510', []
    bad = [o for f in sorted((base / 'k387/rt').glob('ops-*.json')) for o in json.loads(read(f)) if o['rc'] != 'OK']
    if len(bad) != int(counted[0]):
        return 'the cell counts %s failed calls, ops-*.json hold %d' % (counted[0], len(bad)), 'K510', []
    logs = {p.name: read(p) for p in (base / CLUSTER).glob('*.log')}
    if not any('node-full: node=' in t for n, t in logs.items() if n.startswith('w')):
        return 'the restart was not reached: no mount log names a full member', 'K510', []
    if len(bad) > MOST:
        return '%d failed calls, more than %d' % (len(bad), MOST), 'K510', []
    used, calls, member = set(), [], restarted(logs.get('n3.log', ''))
    names = set()
    for o in bad:
        what = 'mount %d writer %d %s() %s after %.2f s' % (o['mount'], o['writer'], o['op'], o['rc'], o['secs'])
        if not early(o['secs']):
            why = k395(o, what, member)
            if why:
                return why, 'K395', []
            names.add('K395')
            calls.append('K395: ' + what)
            continue
        if o['op'] not in ('open', 'truncate', 'ftruncate') or o['rc'] not in ('EIO', 'EBUSY'):
            return 'another shape: ' + what, 'K510', []
        log, end = logs.get('w%d-gate-1.log' % o['mount'], ''), o['wall'] + o['secs']
        just_before = lambda t: -0.001 <= end - stamp(t) <= 0.5
        if not any(just_before(t) for t in STOP.findall(log)):
            return 'no retry-stop type=47|63 reason=deadline for ' + what, 'K510', []
        if o['rc'] == 'EBUSY':
            if not any(just_before(t) for t in POOL.findall(log)):
                return 'no conn pool checkout deadline line (it is rate-limited) for ' + what, 'K510', []
            if not 7.9 <= o['secs'] <= 8.2:
                return 'an EBUSY call outside 7.9 to 8.2 s: ' + what, 'K510', []
        else:
            for t, ms in REPLY.findall(log):
                if (o['mount'], t) not in used and just_before(t) and 7900 <= int(ms) <= 8200:
                    used.add((o['mount'], t))
                    break
            else:
                return 'no reply-eio ll_setattr_run of 7900 to 8200 ms for ' + what, 'K510', []
        names.add('K510')
        calls.append('K510: ' + what)
    tail = ', K395 window %.2f s' % (member[2] - member[1]) if 'K395' in names else ''
    return None, (' and '.join(sorted(names)), tail), calls


def main(*args):
    try:
        if args[0] == '--cell':
            passed, log, base = None, args[1], Path(args[2])
        else:
            out, base = read(args[0]), Path(args[1])
            items = re.findall(r'^ITEM (\S+) (\S+) \|', out, re.M)
            red = [(n, v) for n, v in items if v != 'PASS']
            passed, log = len(items) - 1, base / 'logs' / (CELL + '.log')
            if red != [(CELL, 'FAIL')]:
                print('p10 judge: not K510: the items not passed are %s, not %s FAIL alone' % (red, CELL))
                return 1
            if 'COUNT p10: %d items, PASS %d, FAIL 1, NOTRUN 0' % (len(items), passed) not in out.splitlines():
                print('p10 judge: not K510: the COUNT line does not fit the items')
                return 1
        why, name, calls = judge(log, base)
    except (OSError, ValueError, KeyError) as e:
        why, name, calls = 'cannot read: %s' % e, 'K510', []
    if why:
        print('judge: not %s: %s' % (name, why))
        return 1
    for c in calls:
        print('judge: ' + c)
    names, window = name
    print('ALLOWED %s1 known red %s (%s), %d calls%s'
          % ('' if passed is None else '%d items passed, ' % passed, names, CELL, len(calls), window))
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
