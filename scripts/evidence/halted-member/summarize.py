#!/usr/bin/env python3
"""python3 summarize.py <series dir> [<series dir> ...]

Tables from the runs halted_calls.py left (<dir>/<tag>/result.json): per transport and pass, seconds of each call as
median/worst over the runs of one condition, bold when the worst is over 3 s, with the errno and wrong-result counts.
Then, for every pass-1 and pass-2 cell over 3 s, what the mount's log shows in that call's window (signature: runs
that show it) and the stack of the first sample. Solo-control runs (tag with -solo-) are listed apart. New mounts count only from runs that timed nothing else.
"""
import collections, json, re, sys
from pathlib import Path

ORDER = ['open', 'open_creat', 'stat', 'readdir', 'read_cold', 'read_cached', 'write', 'fsync', 'unlink', 'rename',
         'ftruncate', 'futimens', 'append_write', 'append_fsync', 'mount', 'first_stat', 'mount (halted first)', 'first_stat (halted first)']
CONDS = [(3, c) for c in ('N1', 'N2', 'I1', 'I2', 'O1', 'O2')] + [(6, c) for c in ('N1', 'N2', 'I1', 'I2', 'O2', 'O3', 'D5')]
TYPES = {43: 'LOOKUP', 45: 'CREATE', 47: 'GETATTR', 49: 'READDIR', 51: 'UNLINK', 63: 'SETATTR', 67: 'REPORT',
         69: 'GETCHUNKS', 83: 'HOLD', 87: 'RENAME', 107: 'WRITER_VIEW', 109: 'LANE_WRITER_VIEW', 113: 'PUBLICATION',
         125: 'CREATE_RETAINED', 151: 'DATA_COMMIT'}


def kind(n):
    return TYPES.get(int(n), 'type %s' % n)


def signatures(lines, ports):
    out = set()
    for line in lines:
        if 'RDMA counters' in line:
            continue
        m = re.search(r'node-waiter-cut: node=(\d+)', line)
        if m:
            out.add('node-waiter-cut n%s' % m.group(1))
        m = re.search(r'inode-rpc: retry type=(\d+) attempt=\d+ why=(\S+).*?(?:nid|from)=(\d+)', line)
        if m:
            out.add('retry %s why=%s n%s' % (kind(m.group(1)), m.group(2), m.group(3)))
        m = re.search(r'inode-rpc: slow-ok type=(\d+) attempts=(\d+)', line)
        if m:
            out.add('slow-ok %s attempts=%s' % (kind(m.group(1)), m.group(2)))
        m = re.search(r'inode-rpc: retry-stop type=(\d+).*?reason=(\S+)', line)
        if m:
            out.add('retry-stop %s %s' % (kind(m.group(1)), m.group(2)))
        m = re.search(r'node (\d+) refused or did not answer the protocol', line)
        if m:
            out.add('declaration unanswered n%s' % m.group(1))
        m = re.search(r'node (\S+:\d+) did not answer the protocol', line)
        if m:
            out.add('declaration unanswered n%s' % ports.get(m.group(1), '?'))
        m = re.search(r'put-ticket: lost exchange op=\d+ shard=\d+ nid=(\d+)', line)
        if m:
            out.add('put-ticket lost exchange n%s' % m.group(1))
        m = re.search(r'degraded acknowledgement, fragment \d+ for node (\d+)', line)
        if m:
            out.add('PUT degraded n%s' % m.group(1))
        m = re.search(r'Z (?:efs(?:-fuse)?: )?([a-z][a-z0-9_-]+(?:-fail|-exhausted|-wait|-slow))\b', line)
        if m:
            out.add(m.group(1))
    return out


def waiting_stack(path):
    chains = collections.Counter()
    for block in path.read_text(errors='replace').split('TID ')[1:]:
        names = re.findall(r'^#\d+ +0x[0-9a-f]+(?: - \d+)? +(\S+)', block, re.M)
        ours = [n for n in names if re.match(r'(efs|rpc|node|fuse_(?:read|write|flush|fsync|setattr|lookup)|raft)_', n)]
        if any(re.search(r'recv|declare|exchange|connect', n) for n in ours):
            chains[' < '.join(ours[:7])] += 1
    return chains


def secs(v):
    return '%.1f' % v if v >= 1 else '%.2f' % v if v >= 0.0095 else '%.3f' % v


FRESH = ('mount', 'mount_halted_first')
cells = collections.defaultdict(list)  # (transport, members, cond, part, pass) -> [record]
skipped_fresh = set()
elections = []
verdicts, solo, other = collections.Counter(), collections.defaultdict(list), []
for top in sys.argv[1:]:
    for path in sorted(Path(top).glob('*/result.json')):
        r = json.loads(path.read_text())
        key = (r['transport'], r['members'], r['cond'])
        verdicts[key + (r['verdict'], '-solo-' in path.parent.name)] += 1
        if r['verdict'] != 'RUN':
            other.append('%s: %s' % (path.parent.name, r.get('error', '')[:200]))
            continue
        for extra in ('stop_error', 'notes', 'close_errors', 'not_started_at_cap'):
            if r.get(extra):
                other.append('%s: %s %s' % (path.parent.name, extra, str(r[extra])[:200]))
        ports = {}
        for log in path.parent.glob('n[0-9].log'):
            first = [l for l in log.read_text(errors='replace').splitlines() if l.startswith('==== start')][0]
            ports[re.findall(r'\d+\.\d+\.\d+\.\d+:\d+', first)[-1]] = log.stem[1:]
        mixed = any(x not in FRESH for x in r['only'])
        if 'election' in r:
            e = r['election']
            elections.append((r['transport'], r['members'], r['cond'], e['led_by_halted'], e['new_leader']))
        for c in r['calls']:
            if mixed and c['call'] in FRESH:
                skipped_fresh.add(path.parent.parent.name)
                continue  # delayed by the harness (see halted_calls.py): not a mount time
            if 'parts' not in c:
                other.append('%s: %s pass %d has no result %s' % (path.parent.name, c['call'], c['pass'],
                             {k: c[k] for k in ('harness_error', 'blocked_over_s', 'never_returned') if k in c}))
                continue
            if 'blocked_over_s' in c:
                other.append('%s: %s pass %d ran over the cap (%s s)' % (path.parent.name, c['call'], c['pass'],
                                                                         c['blocked_over_s']))
            sig = signatures(c.get('log', []), ports)
            stack = path.parent / ('stack-%s-p%d-0.txt' % (c['call'], c['pass']))
            for q in c['parts']:
                part = q['part']
                if c['call'] == 'mount_halted_first':
                    part += ' (halted first)'
                rec = {'s': q['s'], 'errno': q['errno'], 'ok': q['ok'], 'sig': sig,
                       'stack': waiting_stack(stack) if stack.exists() else None, 'run': path.parent.name}
                where = key + (part, c['pass'])
                (solo if '-solo-' in path.parent.name else cells)[where].append(rec)

print('Runs (transport, members, condition, verdict, solo): n')
for k, n in sorted(verdicts.items()):
    print('  %s %d %s %s%s: %d' % (k[0], k[1], k[2], k[3], ' solo' if k[4] else '', n))
for line in other:
    print('  NOTE ' + line)
if skipped_fresh:
    print('  NOTE new-mount times of runs that also timed other calls are left out (%s)' % ', '.join(sorted(skipped_fresh)))


def cell(recs):
    if not recs:
        return '-'
    v = sorted(x['s'] for x in recs)
    med = (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2
    text = '%s/%s' % (secs(med), secs(v[-1]))
    if v[-1] > 3:
        text = '**%s**' % text
    errs = collections.Counter(x['errno'] for x in recs if x['errno'])
    wrong = sum(1 for x in recs if not x['errno'] and not x['ok'])
    text += ''.join(' %s×%d' % kv for kv in sorted(errs.items())) + (' WRONG×%d' % wrong if wrong else '')
    return text + (' (n=%d)' % len(recs) if len(recs) != 5 else '')


for transport in ('tcp', 'rdma'):
    for p in (1, 2):
        cols = [(m, c) for m, c in CONDS if any(k[:3] == (transport, m, c) and k[4] == p for k in cells)]
        if not cols:
            continue
        print('\n### %s, pass %d: seconds, median/worst\n' % (transport.upper(), p))
        print('| call | ' + ' | '.join('%d: %s' % mc for mc in cols) + ' |')
        print('|---' * (len(cols) + 1) + '|')
        for part in ORDER:
            print('| %s | ' % part + ' | '.join(cell(cells.get((transport, m, c, part, p))) for m, c in cols) + ' |')

if elections:
    print('\n## Election after the stop\n')
    for t, m, c, led, new in sorted(elections, key=lambda x: x[:3]):
        print('- %s %d %s: halted member led %s; new leader at seconds (member): %s' % (t, m, c, led, new or 'none'))

for title, table in (('Cells over 3 s', cells), ('Solo control', solo)):
    print('\n## %s\n' % title)
    for k in sorted(table, key=lambda k: (k[0], k[1], ORDER.index(k[3]), k[4], k[2])):
        recs = table[k]
        if title == 'Cells over 3 s' and max(x['s'] for x in recs) <= 3:
            continue
        slow = [x for x in recs if x['s'] > 3]
        sig = collections.Counter(s for x in slow for s in x['sig'])
        stacks = collections.Counter(c for x in slow if x['stack'] for c in x['stack'])
        print('- %s %d %s %s pass %d: %d of %d runs over 3 s, seconds %s' % (
            k[0], k[1], k[2], k[3], k[4], len(slow), len(recs), ' '.join(secs(x['s']) for x in recs)))
        if sig:
            print('  - log: ' + '; '.join('%s: %d' % kv for kv in sorted(sig.items(), key=lambda kv: (-kv[1], kv[0]))[:10]))
        for chain, n in stacks.most_common(2):
            print('  - stack in %d: %s' % (n, chain))
