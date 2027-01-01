#!/usr/bin/env python3
"""Validate slot 09 production suites offline and emit all throughput rows as CSV."""
import argparse
import ast
import csv
import json
import math
import re
import sys
from pathlib import Path

from array import array
from functools import lru_cache
from hashlib import sha256


LEGS = ['128-rdma-alt857', '128-tcp-alt857-ib']
HOSTS = ('fcstor007', 'fcstor008', 'fcstor005')
CLIENT = 'fcstor003'
ENDPOINTS = {tr: tuple(net + end for end in ('61:26351', '62:26352', '59:26353'))
             for tr, net in [('rdma', '10.1.223.'), ('tcp', '172.16.223.')]}
MOUNT = '/tmp/efs/mounts/astra2-f3'
BENCH = [f'bench-{n}-{op}' for n in (1, 8) for op in ('write', 'read')]
MIXED_SHA = '925317a18404e6b71586337c447cd60f53e8e5c7f76e96aec606bd90aec68870'
HARNESS_SHA = 'b20df0c0312adb685ea396b2a5ce7e61ab7d25db40a31d6782ab1231701cbda0'
COMMON_SHA = '2c150e077c3fe8e937eeed76dc29a6decabbef9108247b9137155a6df15bd79e'  # 128 KiB default
PLAIN_SHA = '29ebb13354c8686f3068d5cc45ff141cee51055700a6c62f13113e3c5bdeefac'


def check(ok, reason):
    if not ok:
        raise ValueError(str(reason))


def read(path):
    return path.read_text(errors='replace')


def require(text, label, *pieces):
    for piece in pieces:
        check(piece in text, f'{label} missing {piece!r}')


def holds(folder):
    tracker = json.loads(read(folder / 'run-holds.json'))
    ours, = set.intersection(*({h['session_id'] for h in tracker if h['host'] == host}
                               for host in (*HOSTS, CLIENT)))
    shared, other = [], []
    for host in (*HOSTS, CLIENT):
        here = [h for h in tracker if h['host'] == host]
        mine, = [h for h in here if h['session_id'] == ours]
        if mine['activity'] == 'performance':
            check(mine['alone'] and len(here) == 1, host + ' reservation')
        else:
            check(mine['activity'] == 'cluster' and not mine['alone'], host + ' reservation')
            shared.append(host)
            other.extend(host + ' ' + h['purpose'] for h in here if h is not mine)
    return ','.join(shared) or 'none', ' | '.join(other) or 'none observed'


def build(folder, ev, options):
    for name in ('driver.py', 'server.py', 'settings.py', 'config.py', 'device.py', 'mixed.py'):
        check((folder / name).read_bytes() == (ev / name).read_bytes(), f'{name} changed')
    assignments = ast.parse(read(ev / 'settings.py')).body
    settings = {x.targets[0].id: ast.literal_eval(x.value) for x in assignments}
    check(settings == options, 'settings.py does not match options.json')
    check(sha256((ev / 'mixed.py').read_bytes()).hexdigest() == MIXED_SHA, 'mixed program')
    check(read(ev / 'build.exit').strip() == '0', 'build exit')
    build_log = read(ev / 'build.log')
    source, = re.findall(r'^Source ([0-9a-f]{40})$', build_log, re.M)
    require(build_log, 'build log', PLAIN_SHA + '  probe.py', PLAIN_SHA + '  instrument.py')
    for name in ('probe.py', 'instrument.py'):
        check(sha256((ev / name).read_bytes()).hexdigest() == PLAIN_SHA, name)
    check('EFS_PUT_PHASE_DIAGNOSTICS=1' not in read(ev / 'build.sh'), 'diagnostic build')
    require(read(ev / 'expected.sha256'), 'source digest', COMMON_SHA + '  include/efs/common.h')
    require(read(ev / 'binary.sha256'), 'harness', HARNESS_SHA + '  scripts/evidence/ior/ior_scaling.py')
    ref = re.fullmatch(r'astra2-f3-rsm-([a-z0-9-]+)-0101-build', options['build'])
    check(ref, 'build label')
    local = folder.parent / ref[1]
    if (local / 'id.txt').exists():
        check(read(local / 'id.txt').strip() == source, 'source revision')
        check(read(local / 'expected.sha256') == read(ev / 'expected.sha256'), 'source digest')
    for host in (*HOSTS, CLIENT):
        check(read(ev / host / 'run.exit').strip() == '0', host + ' run exit')
        check(read(ev / (host + '.steps')).splitlines()[-1] == 'done', host + ' completion')
        output = read(ev / host / 'run.out')
        for binary in ('efs-fuse', 'efsd', 'efs-mgmt', 'efs-bench', 'scripts/evidence/ior/ior_scaling.py'):
            check(output.count(binary + ': OK') == len(LEGS), f'{host} build checks for {binary}')
    return source


def view(folder, label, pinned):
    salts = set()
    for index, node in enumerate(pinned['ids'], 1):
        path = folder / f'{label}-s{index}.log'
        text = read(path)
        require(text, path, 'formation_complete=1', 'leaders group0=node1 group2=node1')
        match = re.search(rf'^node {node} root=1 salt=(\d+) groups=2', text, re.M)
        check(match, path)
        salts.add(int(match[1]))
        groups = re.findall(r'^\s*group (\d+) (.*)$', text, re.M)
        check([g for g, _ in groups] == ['0', '2'], path)
        for (_, line), term in zip(groups, pinned['terms']):
            kv = dict(re.findall(r'(\w+)=(\S+)', line))
            wanted = dict(hosted='1', role='LEADER' if node == 1 else 'FOLLOWER',
                          leader='0', voters='0x7', term=str(term), joint='0', retired='0')
            check(wanted.items() <= kv.items(), f'leadership, membership or term changed at {path}')
    salt, = salts
    return f'{salt:016x}'


def stores(ev, tag, root, pinned, events, member_logs, source, banner, endpoints):
    folder = ev / CLIENT / tag
    ids = pinned['ids']
    t0, t2 = pinned['terms']
    paths = [f'/data1/09/astra2-f3-20261231/{root}/{tag}'] * 3
    for host, ep, node, path in zip(HOSTS, endpoints, ids, paths):
        check(read(ev / host / tag / 'member.exit').strip() == '0', f'{host}/{tag} exit')
        name = f'{host}/{tag}/member.log'
        require(member_logs[name], name, banner, 'build=' + source, f'node {node} listening on {ep}',
                'storage=' + path, 'used=0, quota=68719476736', 'direct_io=on',
                'raft-host: formed: 3 members, g0 voters 0x7, g2 voters 0x7',
                'shutdown: outcome=orderly rc=0')
    for phase in ('initial', 'final'):
        status = [e for e in events if e.get('status') == phase]
        check([s['endpoint'] for s in status] == list(endpoints), f'{tag} {phase} status')
        for i, event in enumerate(status, 1):
            path = folder / f'{phase}-s{i}.log'
            text = read(path)
            require(text, path, 'Cluster state: OK (3 up, 0 down)', 'Protection: full',
                    'Degraded chunks: 0', 'Degraded segments: 0', '3/3 identical',
                    f'node 1: leads group 0 (term {t0}), group 2 (term {t2})',
                    f'Node {event["endpoint"]} state: active', *paths)
            check(text.count(paths[0]) == 3, path)
            for node, ep in zip(ids, endpoints):
                check(re.search(rf'node {node}: {re.escape(ep)}\s+up\b', text), path)
            used = [int(n) for n in re.findall(r'bytes: used=(\d+) quota=68719476736', text)]
            check(len(used) == 3 and used == event['used'], path)
            check(all(0 < n <= 2**36 for n in used) if phase == 'final' else not any(used), path)
            if phase == 'final':
                require(text, path, 'Abandoned uploads: pending=0 ')


def counters(text, tr, label):
    lines = [s for s in text.splitlines() if 'RDMA counters' in s]
    if tr == 'tcp':
        check(not lines and 'RDMA transport up' not in text, label)
        return 0
    require(text, label, 'RDMA transport up', 'on mlx5_2')
    check(lines, f'{label} no RDMA counters')
    for line in lines:
        require(line, label, 'tcp_measured=1 ', 'post_setup_tcp=0/0 ', 'violations=0 ')
    return len(lines)


def check_ior(path, event):
    text = read(path)
    mode, op = event['ior'].split('_')
    easy = mode == 'easy'
    flags = '-F -e -i 1 -t 2m -b 512m' if easy else '-e -i 1 -t 47008 -b 47008 -s 4000'
    rep = event['rep']
    args = f'-a POSIX {flags} -o {MOUNT}/r{rep}/ior0/{mode}/f -{op[0]} -k -G {271828+rep}'
    ior = '/home/erbmi1/efs-tools/ior-4.0.0-ompi/bin/ior'
    mpi = '/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430/bin/mpirun'
    check(text.splitlines()[0] == f'{mpi} -n 16 {ior} {args}', f'{path} launch')
    require(text, path, 'IOR-4.0.0:', 'Linux ' + CLIENT, 'Finished', 'Summary of all tests:')
    check(not re.search(r'\b(WARNING|ERROR)\b|Abort', text), f'IOR complaint in {path}')
    _, summary = text.split('Summary of all tests:')
    row, = [s.split() for s in summary.splitlines() if s.startswith(('write ', 'read '))]
    seg, block, transfer = (1, 2**29, 2**21) if easy else (4000, 47008, 47008)
    amount = 16 * seg * block / 2**20
    check(row[0] == op and row[13:17] == ['16', '16', '1', str(int(easy))] and
          list(map(int, row[21:24])) == [seg, block, transfer] and
          abs(float(row[24]) - amount) <= 0.051 and row[25] == 'POSIX', f'{path} layout')
    details = event['details']
    check(float(row[1]) == event['phase'] and round(event['phase'], 1) == details['jobs_own_sum_MiBs'],
          f'{path} phase rate')
    check(details['completion_clock'] == 'parent wait observed, monotonic' and
          math.isclose(details['wall_s'], amount / event['mibs'], abs_tol=0.00501), f'{path} wall rate')


def check_bench(folder, event, tr, cluster, output):
    endpoints = ENDPOINTS[tr]
    name = event['bench']
    _, workers, op = name.split('-')
    ident = 263000 + 10 * LEGS.index(folder.name) + int(workers)
    check(event['ident'] == ident, name)
    text = read(folder / (name + '.log'))
    require(text, name, f'BENCH_OK kind={op} logical_bytes=134217728', f'workers={workers} id={ident} rc=0',
            '3 members, cluster ' + cluster)
    cmd, = [ast.literal_eval(line.split(' ', 2)[2]) for line in output.splitlines()
            if line.startswith('RUN ' + name + ' ') and f"'{ident}'" in line]
    args = [endpoints[0]] + (['--read'] if op == 'read' else [])
    args += ['--size', '128M', '--io-size', '4M', '--workers', workers, '--id', str(ident)]
    check(cmd[0].endswith('/efs-bench') and cmd[1:] == args, name)
    rate = re.search(r'wall_s=([\d.]+) logical_GiB_s=([\d.]+)', text)
    check(float(rate[1]) == event['wall'] and float(rate[2])*1024 == event['mibs'], name)
    return counters(text, tr, name)


@lru_cache(maxsize=None)
def pattern(mode, seed):
    # Construct pairs of little-endian (timestamp + word, rank) uint32s.
    n = (2**21 if mode == 'easy' else 47008) // 8
    expected = sha256()
    for rank in range(16):
        block = array('I', [rank]) * (2*n)
        block[::2] = array('I', range(seed, seed+n))
        if sys.byteorder != 'little':
            block.byteswap()
        expected.update(block)
    return expected.hexdigest()


def check_verify(event, rep):
    mode = event['verify']
    expected = (16, 16 * 2**29) if mode == 'easy' else (1, 16 * 4000 * 47008)
    check((event['files'], event['checked_bytes']) == expected and event['scan_s'] > 0,
          f'{mode} partial verification')
    check(event['rep'] == rep and event['signature'] == 271828+rep and
          event['pattern_sha256'] == pattern(mode, 271828+rep), f'{mode} verification pattern')


def check_mixed(folder, event, rep=1):
    data = event['mixed']
    mode = data['mode']
    check(data == json.loads(read(folder / f'mixed-{mode}.log')), 'mixed log')
    check(data['ok'] and data['directory'] == f'mixed-{rep}' and data['generations'] == 16 and
          data['mib_per_file'] == 128 and data['retained_MiB'] == 1408.125 and
          data['seconds'] > 0 and event['mixed_rep'] == rep, mode)
    if mode == 'run':
        expected = dict(copy_fsync=16, copy_read_64k=2048, copy_write_64k=2048,
                        hot_fsync=16, hot_read_128k=16, hot_write_128k=16, reader_128k=3072,
                        write_1024k=256, write_128k=2048, write_64k=4096, writer_fsync=96)
        check(data['read_MiB'] == 514 and data['write_MiB'] == 898, 'mixed amounts')
        rates = {'read': 514, 'write': 898, 'copy': 128}
    else:
        check(data['verified_files'] == 12, 'mixed verification')
        expected = dict(verify_128k=11265)
        rates = {'verify': 1408.125}
    check({k: d['n'] for k, d in data['ops_ms'].items()} == expected, 'mixed counts')
    for op, amount in rates.items():
        seconds = data['copy_seconds'] if op == 'copy' else data['seconds']
        check(math.isclose(amount/seconds, data[op+'_MiBs']), 'mixed rate '+op)
    return {op: data[op+'_MiBs'] for op in rates}


def check_order(events, tag):
    expected = []
    def phase(folder, name, key, value):
        expected.extend([(folder, 'begin', name), (folder, key, value), (folder, 'end', name)])
    for name in BENCH:
        phase('.', name, 'bench', name)
    for rep in range(1, 4):
        folder = f'r{rep}'
        for label, names in [('write', ('easy_write',)), ('easy_read', ('easy_read', 'hard_write')),
                             ('hard_read', ('hard_read',))]:
            expected.append((folder, 'attach', label))
            for name in names:
                phase(folder, 'ior-'+name, 'ior', name)
                if name.endswith('read'):
                    mode = name.split('_')[0]
                    phase(folder, 'verify-'+mode, 'verify', mode)
            expected.append((folder, 'detach', label))
        expected.append((folder, 'success', True))
    for mode in ('run', 'verify'):
        label = 'mixed-'+mode
        expected.append(('mixed-1', 'attach', label))
        phase('mixed-1', label, 'mixed', mode)
        expected.append(('mixed-1', 'detach', label))
    expected.append(('mixed-1', 'mixed_ok', 1))
    sequence = [(e['folder'], key, e[key]['mode'] if key == 'mixed' else e[key])
                for e in events for key in ('begin', 'end', 'bench', 'ior', 'attach', 'detach',
                                             'verify', 'success', 'mixed', 'mixed_ok') if key in e]
    check(sequence == expected, tag + ' workload, verification and remount order')
    elapsed = min(e['t'] for e in events if 'begin' in e) - max(
        e['t'] for e in events if e.get('status') == 'initial')
    check(elapsed >= 8, tag + ' settle')


def extract(folder):
    ev = folder / 'evidence'
    options = json.loads(read(folder / 'options.json'))
    check(options['legs'] == LEGS and options['reps'] == 3 and options['mixed'] == 1 and
          not options['settings'] and not options['builds'] and not any(options['writers'].values()) and
          options['placements'] == {leg: dict.fromkeys(HOSTS, 9) for leg in LEGS}, 'suite configuration')
    shared, other = holds(folder)
    source = build(folder, ev, options)
    output = read(ev / CLIENT / 'run.out')
    routes = [s.split()[:7] for s in output.splitlines() if s.startswith('route ')]
    check(routes == [['route', LEGS[0], '10.1.223.61', 'dev', 'ens10f0np0', 'src', '10.1.223.57'],
                     ['route', LEGS[1], '172.16.223.61', 'dev', 'ibs1f0', 'src', '172.16.223.57']],
          'route mismatch')
    logs = re.split(r'^@ (\S+)\n', read(ev / 'member-checks.txt'), flags=re.M)
    member_logs = dict(zip(logs[1::2], logs[2::2]))
    check(len(member_logs) == 6, 'member log count')
    all_events = [json.loads(s) for s in read(ev / CLIENT / 'events.jsonl').splitlines()]
    check([e['completed'] for e in all_events if 'completed' in e] == LEGS, 'completion order')
    check(all(e['tag'] in LEGS and not ('invalid' in e or 'failure' in e or e.get('rc', 0))
              for e in all_events), 'failed event')
    clusters = set()
    rows = []
    for tag in LEGS:
        tr = tag.split('-')[1]
        endpoints = ENDPOINTS[tr]
        banner = 'transport tcp' if tr == 'tcp' else 'transport rdma: rdma on mlx5_2'
        run = ev / CLIENT / tag
        events = [e for e in all_events if e['tag'] == tag]
        pins = [e['pin'] for e in events if 'pin' in e]
        pinned = pins[-1]
        check(pins[-2] == pinned and pinned['leaders'] == [0, 0] and pinned['ids'][0] == 1 and
              set(pinned['ids']) == {1, 2, 3} and len(pinned['terms']) == 2, tag + ' pin')
        stores(ev, tag, options['name'], pinned, events, member_logs, source[:12], banner, endpoints)
        cluster = view(run, 'settled', pinned)
        check(cluster not in clusters, tag + ' cluster reused')
        clusters.add(cluster)
        check_order(events, tag)
        counts = {}
        for name in ('.', 'r1', 'r2', 'r3', 'mixed-1'):
            keys = ['direct_start', 'direct_end'] if name == '.' else ['foreign']
            start, end = [e[k] for e in events if e['folder'] == name for k in keys if k in e]
            check(min(start, end) >= 0, tag + ' boundary counts')
            counts[name] = (start, end)
        records = 0
        for event in events:
            sub = event['folder']
            local = run / sub
            rep = int(sub[1:]) if sub.startswith('r') else 1
            for action, side in (('begin', 'before'), ('end', 'after')):
                if action in event:
                    label = event[action] + '-' + side
                    check(event['view'] == pinned and view(local, label, pinned) == cluster, tag + label)
            if 'attach' in event:
                path = local / (event['attach'] + '.mount.log')
                text = read(path)
                require(text, path, banner, 'mount=' + MOUNT, 'build=' + source[:12],
                        '3 members, cluster ' + cluster, *endpoints)
                records += counters(text, tr, path)
            if 'detach' in event:
                check(event['detached'] and event['rc'] == 0, tag + ' detach')
            if 'verify' in event:
                check_verify(event, rep)
            if 'bench' in event:
                records += check_bench(run, event, tr, cluster, output)
                rates = {event['bench']: event['mibs']}
            elif 'ior' in event:
                check(event['rep'] == rep, tag + ' repetition')
                check_ior(local / ('ior-' + event['ior'] + '.log'), event)
                if tr == 'tcp' and event['ior'] == 'easy_write':
                    check(event['network']['ibs1f0']['tx_bytes'] >= 8 * 2**30, 'TCP over IB traffic')
                rates = {event['ior']: event['mibs']}
            elif 'mixed' in event:
                rates = {'mixed_'+op: rate for op, rate in check_mixed(local, event).items()}
            else:
                continue
            for case, rate in rates.items():
                check(math.isfinite(rate) and rate > 0, case + ' rate')
                rows.append(dict(round=folder.name, transport=tr, rep=rep, case=case, wall_MiBs=rate,
                                 ior_MiBs=event.get('phase', ''), source=source[:12], shared=shared,
                                 other_work=other, rc=0, client=CLIENT, members=','.join(HOSTS), slot='09',
                                 leader_0=HOSTS[0], leader_2=HOSTS[0], term_0=pinned['terms'][0],
                                 term_2=pinned['terms'][1], cluster=cluster, run=tag,
                                 matches_start=counts[sub][0], matches_end=counts[sub][1],
                                 mount_cpu_s=event.get('mount_cpu_s', '')))
        print(f'{folder.name} {tag} {cluster} terms {pinned["terms"]} foreign {counts}, '
              f'{records} RDMA counter records', file=sys.stderr)
    check(len(rows) == 40, 'suite result count')
    print(f'{folder.name} PASS. 24 timed IOR phases, 12 full scans, 8 direct commands, '
          '2 mixed trials and remount verifications, 22 mounts, 6 orderly member exits.', file=sys.stderr)
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders', nargs='+', type=Path, help='round directories containing evidence/')
    args = parser.parse_args()
    try:
        data = [row for folder in args.folders for row in extract(folder)]
    except (OSError, ValueError, KeyError, TypeError, IndexError, ZeroDivisionError) as exc:
        parser.error(str(exc))
    writer = csv.DictWriter(sys.stdout, fieldnames=data[0].keys(), lineterminator='\n')
    writer.writeheader()
    writer.writerows(data)
