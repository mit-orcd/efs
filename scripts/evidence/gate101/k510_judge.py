#!/usr/bin/env python3
"""K387C's one allowed red, if the user accepts it: every failed call has the shape of K510 (SETATTR's fixed 8 s), or
every failed call the shape of K538 (below).

usage: k510_judge.py P10_OUT TCP_DIR       part 10a (TCP_DIR: <store>/c/tcp)
       k510_judge.py --cell LOG LINE_DIR   part 7c (LOG: the k387 line's output; LINE_DIR: <store>/k387)
Exit 0 and one ALLOWED line when the only red is K510; else exit 1 and the reason. The item is never counted as passed.
All must hold (fable's form): the cell's failure is "a writer call failed"; the failed writer calls are those the cell
counts, at most 4; each is open() (the writer's has O_TRUNC), truncate() or ftruncate(), under 30 s; within 0.5 s before
it returned the mount's log has "retry-stop type=47|63 ... reason=deadline" and, for EIO, "reply-eio call=ll_setattr_run
ms=N" with N 7900 to 8200 (the step), or for EBUSY "conn pool node=N checkout deadline reached", where the whole call of
7.9 to 8.2 s stands in for the step (reply-eio is printed for EIO only, so no line times an EBUSY step); a mount
met a full member (the restart was reached); in part 10a every other item PASS.
The checkout line is printed for a mount's first 10 timeouts and then every 100th: an EBUSY without it is red.

The other name, K538 (p3_judge.py's 30 s bound): a failed call came back at 30 s or later, so ALL must: fsync(), write()
or close() with EIO, and one window of member 3's log, "accept-starved: set" to "cleared" with no change left unprinted
inside it, covers 30 s or more of the call. A run with both shapes is a plain red.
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


STARVED = re.compile(TS + r'accept-starved: (set|cleared) \((.*)\)$', re.M)


def windows(log):
    """the (set, cleared) times of the member's log between which no change was left unprinted"""
    out, since = [], None
    for t, what, rest in STARVED.findall(log):
        if since is not None and 'changes not printed' in rest:
            since = None
        if what == 'set' and since is None:
            since = stamp(t)
        elif what == 'cleared':
            if since is not None:
                out.append((since, stamp(t)))
            since = None
    return out


def k538(bad, log):
    """(None, 'K538', the calls) or (why not, 'K538', [])"""
    calls, held = [], windows(log)
    for o in bad:
        what = 'mount %d writer %d %s() %s after %.2f s' % (o['mount'], o['writer'], o['op'], o['rc'], o['secs'])
        if early(o['secs']) or o['op'] not in ('fsync', 'write', 'close') or o['rc'] != 'EIO':
            return 'another shape: ' + what, 'K538', []
        if not any(not early(min(o['wall'] + o['secs'], to) - max(o['wall'], since)) for since, to in held):
            return 'no accept-starved set..cleared window of member 3 covers 30 s of ' + what, 'K538', []
        calls.append(what)
    return None, 'K538', calls


def judge(cell_log, base):
    """(None, name, the calls) when the cell's red has one of the two names, else (why not, name, [])"""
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
    if any(not early(o['secs']) for o in bad):
        return k538(bad, logs.get('n3.log', ''))
    if len(bad) > MOST:
        return '%d failed calls, more than %d' % (len(bad), MOST), 'K510', []
    used, calls = set(), []
    for o in bad:
        what = 'mount %d writer %d %s() %s after %.2f s' % (o['mount'], o['writer'], o['op'], o['rc'], o['secs'])
        if o['op'] not in ('open', 'truncate', 'ftruncate') or o['rc'] not in ('EIO', 'EBUSY') or not o['secs'] < 30:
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
            calls.append(what)
            continue
        for t, ms in REPLY.findall(log):
            if (o['mount'], t) not in used and just_before(t) and 7900 <= int(ms) <= 8200:
                used.add((o['mount'], t))
                calls.append(what)
                break
        else:
            return 'no reply-eio ll_setattr_run of 7900 to 8200 ms for ' + what, 'K510', []
    return None, 'K510', calls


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
        print('judge: %s: %s' % (name, c))
    print('ALLOWED %s1 known red %s (%s), %d calls' % ('' if passed is None else '%d items passed, ' % passed, name, CELL, len(calls)))
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
