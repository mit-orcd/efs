#!/usr/bin/env python3
"""Run from the reserved metadata-only test client's bin directory.
Use a fresh, aligned 16,000-file range and an empty output prefix.
One full scan per voter, two Raft groups. Never compare different positions.
"""
import argparse
import concurrent.futures
import json
from pathlib import Path
import re
import subprocess
import time

clock = time.monotonic


def require(good, why):
    if not good:
        raise ValueError(why)


def parse_status(text, node, leaders):
    require(f'node {node} ' in text and 'halted:' not in text and 'resync=1' not in text
            and 'REFUSED' not in text, (node, 'health'))
    groups = {}
    for line in text.splitlines():
        fields = line.split()
        if not fields or fields[0] not in ('group', 'peer'):
            continue
        attrs = dict(f.split('=', 1) for f in fields[2:] if '=' in f)
        if fields[0] == 'group':
            g = int(fields[1])
            leader = leaders[g]
            role = 'LEADER' if node == leader else 'FOLLOWER'
            expect = dict(leader=str(leader-1), role=role, hosted='1', voters='0x7',
                          joint='0', retired='0')
            require(all(attrs[k] == v for k, v in expect.items()), (node, line))
            current = {k: int(attrs[k]) for k in ('term', 'commit', 'applied')}
            current['ack'] = []
            groups[g] = current
        elif int(fields[1]) != node-1 and attrs['ack_age'] != '-':
            current['ack'].append(int(attrs['ack_age']))
    require(groups.keys() == leaders.keys(), ('groups', node))
    return groups


def digest(text, group):
    head = re.fullmatch(r'kvdigest group=(\d+) applied=(\d+) commit=(\d+) keys=(\d+)',
                        text.splitlines()[0])
    require(head and int(head[1]) == group and head[2] == head[3], ('position', text[:120]))
    kinds = re.findall(r'^kind (\d+) count=(\d+) digest=([0-9a-f]{16})$', text, re.M)
    require(len(kinds) == len(set(row[0] for row in kinds)) and
            sum(int(row[1]) for row in kinds) == int(head[4]) > 0, 'incomplete digest')
    return int(head[2]), {int(k): (int(c), h) for k, c, h in kinds}


def command(args, budget):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=budget).stdout


def run(args):
    out, nodes = args.output, args.nodes
    leaders = {0: 1, 2: args.target}
    start = clock()
    samples = []
    scans = {}
    terms = {}
    nearest = {0: 0, 2: 0}
    status_log = (out/'live-probes.jsonl').open('x')

    pending = []

    def sample(boundary=False):
        t = clock()
        lines = [command(['./efs-mgmt', 'raft-status', addr], 4) for addr in nodes]
        status_log.write(json.dumps([t-start, clock()-start, lines])+'\n')
        status_log.flush()
        # host_formation_complete also checks each local durable cursor.
        # An apply can move ahead of that cursor during foreground writes.
        for i, raw in enumerate(lines, 1):
            m = re.search(r'^  formation_complete=([01])$', raw, re.M)
            require(m is not None, ('missing formation state', i))
            if m[1] == '0':
                require(not boundary, ('formation at boundary', i))
                pending.append((t-start, i))
        rows = [parse_status(raw, i+1, leaders) for i, raw in enumerate(lines)]
        for g, leader in leaders.items():
            a = rows[leader-1][g]
            terms.setdefault(g, a['term'])
            require(all(r[g]['term'] == terms[g] for r in rows), ('term', g, rows))
            require(a['ack'] and min(a['ack']) < 100, ('peer freshness', g, a))
            nearest[g] = max(nearest[g], min(a['ack']))
        samples.append((t-start, clock()-start, rows))

    def check(label, node, g):
        t = clock()
        text = command(['./efs-mgmt', 'kvdigest', nodes[node-1], str(g)], 315)
        end = clock()
        name = f'{label}-g{g}-n{node}'
        (out/f'live-{name}.txt').write_text(text)
        pos, kinds = digest(text, g)
        scans[name] = dict(start=t-start, end=end-start, seconds=end-t,
                           applied=pos, inodes=kinds[2][0])
        print(name, round(end-t, 3), pos, kinds[2][0], flush=True)
        return pos, kinds

    def fill(threads):
        t = clock()
        text = command(['./efs-bench', '--meta-fill', nodes[0], '1000',
                        str(args.first), '16000', str(threads)], 270)
        end = clock()
        lines = [l for l in text.splitlines() if l.startswith('created ') or 'plan ok' in l]
        (out/f'live-fill-{threads}.txt').write_text('\n'.join(lines)+'\n')
        require(text.count('plan ok') == 16, ('file check', threads))
        return t-start, end-start

    def watch(jobs):
        while not all(j.done() for j in jobs):
            sample()
            concurrent.futures.wait(jobs, timeout=.25)
        sample()
        return [j.result() for j in jobs]

    time.sleep(1)
    sample(boundary=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        # With co-located leaders, scan group 2 on its third voter.
        busy = [pool.submit(check, 'busy', n, g) for n, g in [(1, 0), (3, 2)]]
        time.sleep(.5)
        sample()
        writer = pool.submit(fill, 16)
        watch(busy + [writer])
        t0, t1 = writer.result()
        require(all(x['start'] < t0 < t1 < x['end'] for x in scans.values()),
                ('missing write overlap', scans, t0, t1))
        advance = {}
        for g, n in leaders.items():
            last = min(x['end'] for x in scans.values())
            seen = [r[n-1][g]['commit'] for t, end, r in samples if t >= t0 and end < last]
            require(seen and seen[-1] > seen[0], ('no progress during checks', g))
            advance[g] = seen[-1] - seen[0]
        watch([pool.submit(fill, 0)])
        for _ in range(20):
            time.sleep(.25)
            sample()
        count = 0
        for g in (0, 2):
            cuts = watch([pool.submit(check, 'quiet', i, g) for i in (1, 2, 3)])
            require(cuts[0] == cuts[1] == cuts[2], ('unequal cut or digest', g))
            count += cuts[0][1][2][0]
    require(count == args.expected, ('inode count', count, args.expected))
    sample(boundary=True)
    status_log.close()
    result = dict(formation_zero=pending, samples=len(samples), terms=terms, max_nearest_ack_ticks=nearest,
                  elapsed=clock()-start, scans=scans, commit_growth_during_scans=advance,
                  max_interval=max(b[0]-a[0] for a, b in zip(samples, samples[1:])),
                  max_poll=max(end-t for t, end, rows in samples),
                  write_start=t0, write_finish=t1, inodes=count)
    with (out/'live-result.json').open('x') as f:
        json.dump(result, f, indent=2)
    print('probes', len(samples), terms, nearest, advance, count, flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--nodes', nargs=3, required=True)
    p.add_argument('--target', type=int, choices=[1, 3], required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--first', type=int, required=True)
    p.add_argument('--expected', type=int, required=True)
    args = p.parse_args()
    require(args.first > 0 and args.first % 1000 == 0, 'need a fresh aligned file range')
    run(args)
