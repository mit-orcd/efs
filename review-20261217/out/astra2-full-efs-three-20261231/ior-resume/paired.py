"""Verify the paired IOR and mixed workload captures, then print the trial table."""
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

from extract import (CLIENT, ENDPOINTS, HOSTS, check, check_ior, check_mixed, counters, holds,
                     read, require, stores, view)


def trials(folder):
    check(__debug__, 'enable assertions')
    plan = json.loads(read(folder / 'options.json'))
    shared, other = holds(folder)
    ev = folder / 'evidence'
    events = [json.loads(s) for s in read(ev / CLIENT / 'events.jsonl').splitlines()]
    check(not any('invalid' in r or 'failure' in r or r.get('rc', 0) for r in events), 'invalid')
    check(plan['reps'] == plan['mixed'] == 3 and not plan['settings'], 'flags')
    check([x['completed'] for x in events if 'completed' in x] == plan['legs'], 'order')
    check(not any(plan['writers'].values()), 'worker override')
    logs = re.split(r'^@ (\S+)\n', read(ev / 'member-checks.txt'), flags=re.M)
    members = dict(zip(logs[1::2], logs[2::2]))
    for host in HOSTS + (CLIENT,):
        check(read(ev / host / 'run.exit').strip() == '0', host)
        check(read(ev / (host + '.steps')).splitlines()[-1] == 'done', host)
    clusters = set()
    for tag in plan['legs']:
        check(plan['placements'][tag] == dict.fromkeys(HOSTS, 9), 'slot')
        tr, variant = tag.split('-')[1], tag.split('-')[3]
        info = ev / plan['builds'][tag]
        manifest = (info / 'binary.sha256').read_bytes()
        check(read(info / 'build.exit').strip() == '0', 'build failed')
        source, = re.findall(r'^Source ([0-9a-f]{40})$', read(info / 'build.log'), re.M)
        endpoints = ENDPOINTS[tr]
        banner = 'transport tcp' if tr == 'tcp' else 'transport rdma: rdma on mlx5_2'
        arm = [e for e in events if e['tag'] == tag]
        pins = [e['pin'] for e in arm if 'pin' in e]
        pinned = pins[-1]
        check(pins[-2] == pinned and pinned['leaders'] == [0, 0] and pinned['ids'][0] == 1, tag)
        stores(ev, tag, plan['name'], pinned, arm, members, source[:12], banner, endpoints)
        root = ev / CLIENT / tag
        cluster = view(root, 'settled', pinned)
        check(cluster not in clusters, tag)
        clusters.add(cluster)
        phases = ['write', 'verify'] * 3 + ['mixed-run', 'mixed-verify'] * 3
        for key in ('attach', 'begin', 'end', 'detach'):
            check([e[key] for e in arm if key in e] == phases, tag + key)
        check(all(e['detached'] for e in arm if 'detach' in e), 'detach')
        check([e['mixed_ok'] for e in arm if 'mixed_ok' in e] == [1, 2, 3], 'mixed')
        for rep in (1, 2, 3):
            trial = [e for e in arm if e.get('rep') == rep]
            mixed = [e for e in arm if e.get('mixed_rep') == rep]
            start, end = [e['foreign'] for e in trial if 'foreign' in e]
            check(trial[-1]['success'], 'incomplete')
            write, = [e for e in trial if 'ior' in e]
            verify, = [e for e in trial if 'verify' in e]
            cpu, = [e for e in trial if 'mount_cpu_s' in e]
            if tr == 'tcp':
                check(cpu['network']['ibs1f0']['tx_bytes'] >= 8 * 2**30, 'IPoIB')
            check(verify['verified_sample'] == write['sample'] and verify['files'] == 16, 'digest')
            path = root / f'r{rep}'
            check_ior(path / 'ior-easy_write.log', write)
            require(read(path / 'ior-easy_read.log'), 'read verification', ' -R', 'Finished')
            mixpath = root / f'mixed-{rep}'
            diag = variant not in ('prod', 'prod2')
            for d, names in [(path, phases[:2]), (mixpath, phases[-2:])]:
                for label in names:
                    for side in ('before', 'after'):
                        check(view(d, label+'-'+side, pinned) == cluster, tag + label)
                    log = read(d / (label + '.mount.log'))
                    require(log, tag, banner, 'build=' + source[:12], *endpoints, '3 members, cluster ' + cluster)
                    require(log, tag, 'put tickets outstanding at unmount: 0 (settle rc=0)',
                            'degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0')
                    counters(log, tr, tag)
                    if label in ('write', 'mixed-run'):
                        check(('T1_RESUME' in log) == diag, 'profiling mismatch')
            row = dict(leg=tag, rep=rep, transport=tr, variant=variant, diagnostics=int(diag),
                       source=source, manifest_sha256=hashlib.sha256(manifest).hexdigest(),
                       cluster=cluster, leader=HOSTS[0], slot='09', shared=shared, other_work=other,
                       matches_start=start, matches_end=end, wall_MiBs=round(write['mibs'], 3),
                       phase_MiBs=write['phase'], mount_cpu_s=cpu['mount_cpu_s'],
                       verify_MiBs=round(verify['verify'], 3))
            run, verify = [e for e in mixed if 'mixed' in e]
            for event in (run, verify):
                for op, value in check_mixed(mixpath, event, rep).items():
                    row['mixed_'+op+'_MiBs'] = round(value, 3)
            for kind in ('writer', 'copy', 'hot'):
                row[kind+'_fsync_p95_ms'] = run['mixed']['ops_ms'][kind+'_fsync']['p95']
            yield row


if __name__ == '__main__':
    rows = list(trials(Path(sys.argv[1])))
    w = csv.DictWriter(sys.stdout, list(rows[0]), lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
