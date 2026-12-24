#!/usr/bin/env python3
"""Part 10a's one allowed red, if the user accepts it: K387C failing only in the shape of K510 (SETATTR's fixed 8 s).

usage: p10_k510_judge.py P10_OUT TCP_DIR      (TCP_DIR: the candidate_run directory, <store>/c/tcp)
Exit 0 and one ALLOWED line when the part's only red is K510; else exit 1 and the reason. The item is never counted as
passed. All must hold: every other item PASS; the cell's failure is "a writer call failed"; the failed writer calls are
exactly those the cell counts; each is an open() or truncate with EIO or EBUSY that ended after 7.9 to 8.2 s, and that
mount's log has "reply-eio call=ll_setattr_run ms=80xx" within 0.5 s of the call's return with "retry-stop type=47 ...
reason=deadline" within 0.5 s of that line."""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

CELL = 'K387C'
CELL_FAIL = 'K387 gate: FAIL restart: a writer call failed'
CLUSTER = 'k387/rt/c/k387cap-gate-1'
TS = r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3})Z '
REPLY = re.compile(TS + r'reply-eio call=ll_setattr_run ms=80\d\d$', re.M)
STOP = re.compile(TS + r'inode-rpc: retry-stop type=47 .*reason=deadline ', re.M)


def stamp(text):
    return datetime.strptime(text, '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=timezone.utc).timestamp()


def read(path):
    return Path(path).read_text(errors='replace')


def judge(out, tcp):
    """(None, items passed, the calls) when the red is K510, else (why not, 0, [])"""
    items = re.findall(r'^ITEM (\S+) (\S+) \|', out, re.M)
    red = [(n, v) for n, v in items if v != 'PASS']
    if red != [(CELL, 'FAIL')]:
        return 'the items not passed are %s, not %s FAIL alone' % (red, CELL), 0, []
    want = 'COUNT p10: %d items, PASS %d, FAIL 1, NOTRUN 0' % (len(items), len(items) - 1)
    if want not in out.splitlines():
        return 'no line "%s"' % want, 0, []
    if CELL_FAIL not in read(tcp / 'logs' / (CELL + '.log')).splitlines():
        return 'the cell did not fail at "%s"' % CELL_FAIL, 0, []
    counted = re.findall(r'^RL CELL .*"writer_failed_calls": (\d+)\}', read(tcp / 'k387/rt.log'), re.M)
    if len(counted) != 1 or int(counted[0]) < 1:
        return 'no single RL CELL line with failed calls', 0, []
    bad = [o for f in sorted((tcp / 'k387/rt').glob('ops-*.json')) for o in json.loads(read(f)) if o['rc'] != 'OK']
    if len(bad) != int(counted[0]):
        return 'the cell counts %s failed calls, ops-*.json hold %d' % (counted[0], len(bad)), 0, []
    used, calls = set(), []
    for o in bad:
        what = 'mount %d writer %d %s() %s after %.2f s' % (o['mount'], o['writer'], o['op'], o['rc'], o['secs'])
        if o['op'] not in ('open', 'truncate') or o['rc'] not in ('EIO', 'EBUSY') or not 7.9 <= o['secs'] <= 8.2:
            return 'another shape: ' + what, 0, []
        log, back = read(tcp / CLUSTER / ('w%d-gate-1.log' % o['mount'])), o['wall'] + o['secs']
        stops = [stamp(t) for t in STOP.findall(log)]
        for t in REPLY.findall(log):
            at = stamp(t)
            if (o['mount'], t) not in used and abs(at - back) <= 0.5 and any(abs(s - at) <= 0.5 for s in stops):
                used.add((o['mount'], t))
                calls.append(what)
                break
        else:
            return 'no reply-eio and retry-stop type=47 pair for ' + what, 0, []
    return None, len(items) - 1, calls


def main(out_path, tcp):
    try:
        why, passed, calls = judge(read(out_path), Path(tcp))
    except (OSError, ValueError, KeyError) as e:
        why, passed, calls = 'cannot read: %s' % e, 0, []
    if why:
        print('p10 judge: not K510: ' + why)
        return 1
    for c in calls:
        print('p10 judge: K510: ' + c)
    print('ALLOWED %d items passed, 1 known red K510 (%s), %d calls' % (passed, CELL, len(calls)))
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
