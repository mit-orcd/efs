"""Check archived slot 09 easy-write evidence and print trial rates."""
from pathlib import Path
import csv
from hashlib import sha256
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'ior-resume'))
from extract import (CLIENT, HOSTS, ENDPOINTS, check, counters, holds, view,
                     check_ior, read, require, stores)


def checked(folder):
    plan = json.loads(read(folder / 'options.json'))
    e = folder / 'evidence'
    shared, other = holds(folder)
    check(plan['reps'] == 3 and not plan['mixed'] and not plan['settings'], 'case count or environment')
    for file in ('device.py', 'config.py', 'server.py', 'driver.py', 'settings.py'):
        check((folder/file).read_bytes() == (e/file).read_bytes(), file)
    for host in HOSTS + (CLIENT,):
        check(read(e/host/'run.exit').strip() == '0', host)
        check(read(e/(host+'.steps')).splitlines()[-1] == 'done', host)
        checks = len(plan['legs']) + (len(set(plan['builds'].values())) if host == CLIENT else 0)
        for binary in ('efsd', 'efs-mgmt', 'efs-fuse', 'scripts/evidence/ior/ior_scaling.py'):
            check(read(e/host/'run.out').count(binary+': OK') == checks, binary)
    items = [json.loads(l) for l in read(e / CLIENT / 'events.jsonl').splitlines()]
    check(all(not ('invalid' in r or 'failure' in r or r.get('rc', 0)) for r in items), 'failed event')
    check([r['completed'] for r in items if 'completed' in r] == plan['legs'], 'completion order')
    fragments = re.split(r'^@ (\S+)\n', read(e / 'member-checks.txt'), flags=re.M)
    members = dict(zip(fragments[1::2], fragments[2::2]))
    clusters = set()
    for i, tag in enumerate(plan['legs']):
        check(tag.startswith('128-') and plan['placements'][tag] == dict.fromkeys(HOSTS, 9), tag)
        tr = tag.split('-')[1]
        check(tr == ('tcp' if i % 2 else 'rdma') and tag.endswith('-ib') == (tr == 'tcp'), 'transport order')
        if i % 2:
            check(tag == plan['legs'][i-1].replace('-rdma-', '-tcp-') + '-ib', 'transport pair')
        build = plan['builds'][tag]
        src = e/build
        source, = re.findall(r'^Source ([0-9a-f]{40})$', read(src/'build.log'), re.M)
        manifest = (src/'binary.sha256').read_bytes()
        check(read(src/'build.exit').strip() == '0', build)
        check('Uninstrumented production' in read(src/'probe.py'), 'profile build')
        check(all(line in read(src/'build.log') for line in manifest.decode().splitlines()), build)
        workers = [plan['writers'][tag].get(h, 8) for h in HOSTS]
        for host,n in zip(HOSTS,workers):
            require(members[f'{host}/{tag}/member.log'], tag, f'writers={n} shared')
        arm = [r for r in items if r['tag'] == tag]
        root = e / CLIENT / tag
        pins = [r['pin'] for r in arm if 'pin' in r]
        pinned = pins[-1]
        check(pins[-2] == pinned and pinned['leaders'] == [0, 0] and pinned['ids'][0] == 1, tag)
        endpoints = ENDPOINTS[tr]
        banner = 'transport tcp' if tr == 'tcp' else 'transport rdma: rdma on mlx5_2'
        stores(e, tag, plan['name'], pinned, arm, members, source[:12], banner, endpoints)
        cluster = view(root, 'settled', pinned)
        check(cluster not in clusters, 'reused cluster')
        clusters.add(cluster)
        for key in ('attach','begin','end','detach'):
            check([x[key] for x in arm if key in x] == ['write','verify'] * 3, tag)
        check(all(x['detached'] for x in arm if 'detach' in x), 'mounted')
        for rep in (1,2,3):
            events = [r for r in arm if r.get('rep') == rep]
            first,last = [r['foreign'] for r in events if 'foreign' in r]
            write, = [r for r in events if 'ior' in r]
            verify, = [r for r in events if 'verify' in r]
            cpu, = [r for r in events if 'mount_cpu_s' in r]
            check(events[-1]['success'] and verify['files'] == 16, tag)
            check(write['sample'] == verify['verified_sample'], tag)
            check(bytes.fromhex(verify['header']) == b''.join(
                  (271828+rep+j).to_bytes(8,'little') for j in range(8)), 'signature')
            if tr == 'tcp':
                check(cpu['network']['ibs1f0']['tx_bytes'] >= 8*2**30, 'TCP over IB')
            w = root / f'r{rep}'
            check_ior(w / 'ior-easy_write.log', write)
            require(read(w / 'ior-easy_read.log'), 'verification', ' -R', 'Finished')
            for label in ('write','verify'):
                for side in ('before','after'):
                    check(view(w,label+'-'+side,pinned) == cluster, label)
                log = read(w/(label+'.mount.log'))
                require(log, tag, banner, 'build='+source[:12], *endpoints, '3 members, cluster '+cluster,
                        'put tickets outstanding at unmount: 0 (settle rc=0)',
                        'degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0')
                counters(log, tr, tag)
            yield dict(series=folder.name, leg=tag, transport=tr, rep=rep,
                       writers_007_008_005='/'.join(map(str, workers)), slot='09', leader=HOSTS[0],
                       shared=shared, other_work=other, foreign_start=first, foreign_end=last,
                       wall_MiBs=round(write['mibs'],3), phase_MiBs=write['phase'],
                       verify_MiBs=round(verify['verify'],3), mount_cpu_s=cpu['mount_cpu_s'],
                       build=build, revision=source, manifest=sha256(manifest).hexdigest(),
                       cluster=cluster, term0=pinned['terms'][0], term2=pinned['terms'][1])


if __name__ == '__main__':
    rows = [r for arg in sys.argv[1:] for r in checked(Path(arg))]
    writer = csv.DictWriter(sys.stdout, list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
