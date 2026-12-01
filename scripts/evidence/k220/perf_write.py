#!/usr/bin/env python3
"""python3 perf_write.py <out dir of run_write.sh> [...]: what perf saw in the mount while the write()s ran.

Reads the .stat files (EFS_WR_PERF=stat) and the .perf.data files (EFS_WR_PERF=record) written next to each run's
JSON by write_rate.py; run it on the host that has the built trees (perf needs the binaries). Prints, per build and
writer, summed over the runs:
- CPU time and context switches of the mount's process per write() call;
- samples whose call chain holds a write handler, per write() call, and the share of them whose chain also holds each
  of the named functions (a share counts a sample once per name; names nest, so shares do not add up);
- the same for the context-switch samples (one in SWITCH_PERIOD), which is where a thread stopped running."""
import collections, json, re, subprocess, sys
from pathlib import Path

HANDLERS = {'ll_write_run', 'll_write_buf_run'}
NAMES = ['fuse_kill_write_privileges', 'efs_client_stat_local', 'efs_client_lock_dir', 'efs_client_unlock_dir',
         'efs_export_get_inode', 'pthread_mutex_lock', 'pthread_mutex_unlock', 'futex_wait', 'futex_wake']
SWITCH_PERIOD = 5


def symbol(name):
    """___pthread_mutex_lock, __pthread_mutex_unlock_usercnt, name.isra.0 and name+0x12 as the plain name."""
    name = re.sub(r'^_*(GI_+)?', '', re.split(r'[+.@ ]', name.strip())[0])
    for n in ('pthread_mutex_lock', 'pthread_mutex_unlock', 'futex_wait', 'futex_wake'):
        if name.startswith(n):
            return n
    return name


def samples(path):
    text = subprocess.run(['perf', 'script', '--no-inline', '-i', str(path), '-F', 'event,ip,sym'],
                          check=True, capture_output=True, text=True).stdout
    event, chain = None, set()
    for line in text.splitlines() + ['']:
        if not line.strip():
            if event:
                yield event, chain
            event, chain = None, set()
        elif line.rstrip().endswith(':'):
            event = 'switch' if 'context-switches' in line else 'cpu'
        else:
            part = line.split(None, 1)
            if len(part) == 2:
                chain.add(symbol(part[1]))


def run_key(p):
    _, build, who, _ = p.name.split('.json')[0].split('-')
    cell = p.name.split('.json.')[1].split('.')[0]
    return cell, who, build


def writes_of(p):
    r = json.loads(Path(str(p).split('.json')[0] + '.json').read_text())
    cell = p.name.split('.json.')[1].split('.')[0].replace('-', ':')
    assert r['verdict'] == 'RUN', (p, r.get('error'))
    return next(c['writes'] for c in r['cells'] if c['cell'] == cell)


def main():
    for root in map(Path, sys.argv[1:]):
        stat = collections.defaultdict(lambda: collections.Counter())
        for p in sorted(root.glob('*.json.*.stat')):
            got = stat[run_key(p)]
            for line in p.read_text().splitlines():
                f = line.split(',')
                if len(f) > 2 and f[2] in ('task-clock', 'context-switches'):
                    got[f[2]] += float(f[0])
            got['writes'] += writes_of(p)
            got['runs'] += 1
        if stat:
            print('\n%s\n\n| cell | writer | build | runs | mount CPU us per write() | switches per write() |' % root.name)
            print('|---|---|---|---|---|---|')
            for k, g in sorted(stat.items()):
                print('| %s | %s | %s | %d | %.2f | %.3f |' % (
                    *k, g['runs'], 1000 * g['task-clock'] / g['writes'], g['context-switches'] / g['writes']))
        prof = collections.defaultdict(collections.Counter)
        for p in sorted(root.glob('*.json.*.perf.data')):
            got = prof[run_key(p)]
            for event, chain in samples(p):
                got[event, 'all'] += 1
                if chain & HANDLERS:
                    got[event, 'handler'] += 1
                    for n in NAMES:
                        got[event, n] += n in chain
                        if n.startswith(('pthread', 'futex')):
                            got[event, n + ' under check'] += n in chain and 'fuse_kill_write_privileges' in chain
            got['writes'] += writes_of(p)
            got['runs'] += 1
        for event in ('cpu', 'switch'):
            keys = sorted(prof)
            if not keys:
                continue
            print('\n%s, %s samples\n' % (root.name, event))
            print('| | ' + ' | '.join(' '.join(k) for k in keys) + ' |')
            print('|---' * (len(keys) + 1) + '|')
            row = lambda name, f: print('| %s | %s |' % (name, ' | '.join(f(prof[k]) for k in keys)))
            row('runs', lambda g: str(g['runs']))
            row('samples', lambda g: str(g[event, 'all']))
            row('under a write handler', lambda g: str(g[event, 'handler']))
            scale = SWITCH_PERIOD if event == 'switch' else 1
            row('under a write handler, per 1000 write()', lambda g:
                '%.1f' % (1000 * scale * g[event, 'handler'] / g['writes']))
            for n in NAMES + [n + ' under check' for n in NAMES if n.startswith(('pthread', 'futex'))]:
                row('share: ' + n, lambda g: '%.1f%%' % (100 * g[event, n] / max(1, g[event, 'handler'])))


main()
