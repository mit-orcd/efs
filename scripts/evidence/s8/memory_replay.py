#!/usr/bin/env python3
"""Replay saved soak samples through scripts/soak/memory_rule.py.

    memory_replay.py [--leak MIB_PER_HOUR] OUT_DIR...      each a soak.py --out
    memory_replay.py --reduce FILE OUT_DIR...              write the unit test's fixture

Reads result.json (load length), plateau.json (PID roles), timeline.jsonl (VmRSS
every 10 s) and, where the run kept them, OUT_DIR/smaps/<role>-<epoch>.gz
snapshots for the client regions. --leak adds that slope to every process's
resident and outside-regions series from load start. Read-only. Fixed inputs,
because these runs recorded no settings: the product defaults SETTINGS below,
and STATIC_MIB where no snapshot gives the mount's static size."""
import glob, gzip, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'soak'))
import memory_rule as M

SETTINGS = ''.join(f'{n}\t{v}\n' for n, v in (
    ('EFS_CLIENT_META_MB', 256), ('EFS_DCACHE_HARD_BYTES', 256 << 20),
    ('EFS_DCACHE_DRAIN_BYTES', 64 << 20), ('EFS_DCACHE_READ_BYTES', 64 << 20)))
STATIC_MIB = 48.5  # virtual size of efs-fuse's static variables in the 12.5 h runs' snapshots


def samples(out, leak=0.0):
    """(procs, load, end) of one run, as memory_rule.evaluate() takes them."""
    roles = json.loads((out / 'plateau.json').read_text())['processes']
    seconds = json.loads((out / 'result.json').read_text())['config']['seconds']
    procs = {pid: dict(role=role, rss=[], regions=[]) for pid, role in roles.items()}
    load = None
    for line in open(out / 'timeline.jsonl'):
        r = json.loads(line)
        if r['kind'] == 'warmup-complete':
            load = r['epoch']
        elif r['kind'] == 'rss':
            for item in r['values']:
                pid, kib = item.split(':')
                grown = leak * max(0.0, r['epoch'] - load) / 3600
                procs[pid]['rss'].append((r['epoch'], int(kib) / 1024 + grown))
    sizes = {}
    for pid, p in procs.items():
        if not p['role'].startswith('client'):
            continue
        a, b = p['rss'][0][0], p['rss'][-1][0]
        for path in sorted(glob.glob(str(out / 'smaps' / f"{p['role']}-*.gz"))):
            t = int(path.rsplit('-', 1)[1][:-3])
            if a <= t <= b:
                with gzip.open(path, 'rt') as f:
                    got = M.regions(f.read())
                sizes[pid] = got['static_size']
                p['regions'].append((t, got['rest'] + leak * max(0.0, t - load) / 3600, got['large']))
        p['cap'] = M.cap(SETTINGS, sizes.get(pid, STATIC_MIB))
    return procs, load, load + seconds


def replay(out, leak=0.0):
    return M.evaluate(*samples(out, leak), need=1)  # one mapping snapshot per block


def reduce(out):
    """The few samples that give the same report, times from load start: of each
    process its first, last, window-edge and peak samples; of a member alive long
    enough for a trend, five copies of each block median; mapping samples as taken."""
    procs, load, end = samples(out)
    kept = {}
    for pid, p in procs.items():
        rss = p['rss']
        seen = [x for x in rss if load <= x[0] < end]
        keep = {rss[0], rss[-1], max(rss, key=lambda x: x[1]), *seen[:1], *seen[-1:]}
        if p['role'].startswith('node-') and seen and seen[-1][0] - seen[0][0] >= M.MIN_LOAD - 2 * M.EDGE:
            a = load if seen[0][0] - load <= M.EDGE else seen[0][0]
            b = end if end - seen[-1][0] <= M.EDGE else seen[-1][0]
            for mid, v in M.medians(rss, a + M.WARM, b):
                keep |= {(a + M.WARM + mid - M.BLOCK / 2 + i, v) for i in range(1, 6)}
        kept[pid] = dict(p, rss=[(round(t - load, 3), v) for t, v in sorted(keep)],
                         regions=[(round(t - load, 3), r, big) for t, r, big in p['regions']])
    return dict(name=f'{out.parent.name}/{out.name}', seconds=round(end - load, 3), procs=kept,
                lines=M.lines(M.evaluate(procs, load, end, need=1)))


def main(argv):
    if argv[:1] == ['--reduce']:
        runs = [json.dumps(reduce(Path(out)), separators=(',', ':')) for out in argv[2:]]
        Path(argv[1]).write_text('[\n' + ',\n'.join(runs) + '\n]\n')
        return
    leak = 0.0
    if argv[:1] == ['--leak']:
        leak, argv = float(argv[1]), argv[2:]
    for out in map(Path, argv):
        report = replay(out, leak)
        print(f"\n## {out.parent.name}/{out.name}: {report['load_hours']:.2f} h load, leak {leak:+g} MiB/h: "
              f"memory {report['verdict']}")
        got = [r['verdict'] for r in report['judged']]
        print('processes: ' + ', '.join(f'{v} {got.count(v)}' for v in ('PASS', 'FAIL', 'NOTRUN')))
        for line in M.lines(report):
            print(line)


if __name__ == '__main__':
    main(sys.argv[1:])
