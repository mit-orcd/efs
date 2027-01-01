"""Check archived slot 09 screening evidence and print trial rates."""
from pathlib import Path
import csv
from hashlib import sha256
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'ior-resume'))
from extract import (CLIENT, HOSTS, ENDPOINTS, check, counters, holds, view,
                     check_ior, check_verify, read, require, stores)


def checked(folder):
    plan = json.loads(read(folder / 'options.json'))
    e = folder / 'evidence'
    shared, other = holds(folder)
    check(plan['reps'] in (1,2,3) and not plan['mixed'] and not plan['settings'], 'case count or environment')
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
        patch = src / 'candidate.patch'
        digest = sha256(patch.read_bytes()).hexdigest() if patch.is_file() else 'none'
        if patch.is_file():
            require(read(src/'build.log'), tag, digest + '  candidate.patch')
        labels = ['write','easy_read','hard_read'] * plan['reps']
        for key in ('attach','detach'):
            check([x[key] for x in arm if key in x] == labels, tag)
        check(all(x['detached'] and x['rc']==0 for x in arm if 'detach' in x), 'mounted')
        soft,hard = {'ref1': (128,256), 'ref2': (768,1024), 'ref3': (1536,2048), 'ref4': (3072,4096), 'ref5': (256,512), 'ref6': (64,128)}[tag.split('-')[2]]
        for rep in range(1,plan['reps']+1):
            sub = root/f'r{rep}'
            events = [r for r in arm if r.get('folder') == sub.name]
            first,last = [r['foreign'] for r in events if 'foreign' in r]
            phases = ['easy_write','easy_read','hard_write','hard_read']
            steps = ['ior-easy_write','ior-easy_read','verify-easy','ior-hard_write',
                     'ior-hard_read','verify-hard']
            check([r['ior'] for r in events if 'ior' in r] == phases, tag)
            check([r['verify'] for r in events if 'verify' in r] == ['easy','hard'], tag)
            check([r['success'] for r in events if 'success' in r] == [True],tag)
            for key,side in [('begin','-before'),('end','-after')]:
                check([r[key] for r in events if key in r] == steps, tag)
                for r in events:
                    if key in r:
                        check(r['view']==pinned and view(sub,r[key]+side,pinned)==cluster, tag)
            for r in events:
                if 'verify' in r:
                    check_verify(r,rep)
                if 'attach' in r:
                    text=read(sub/(r['attach']+'.mount.log'))
                    require(text,tag,banner,'build='+source[:12],'3 members, cluster '+cluster,
                            'buf-budget hard='+str(hard<<20)+' ', *endpoints)
                    counters(text,tr,tag)
                if 'ior' not in r:
                    continue
                op=r['ior']
                check_ior(sub/('ior-'+op+'.log'),r)
                traffic=r['network']['ibs1f0']
                mount={'easy_write':'write','easy_read':'easy_read','hard_write':'easy_read','hard_read':'hard_read'}[op]
                peak,=[ev['peak_rss_MiB'] for ev in events if ev.get('mount_name')==mount]
                if op=='easy_write' and tr=='tcp':
                    check(traffic['tx_bytes']>=8*2**30,'IB link')
                yield dict(series=folder.name, leg=tag, transport=tr, rep=rep, operation=op,
                           shared=shared, other_work=other, foreign_start=first, foreign_end=last,
                           wall_MiBs=round(r['mibs'],3), phase_MiBs=r['phase'], mount_cpu_s=r['mount_cpu_s'],
                           hard_MiB=hard, soft_MiB=soft, peak_rss_MiB=peak, leader=HOSTS[0], slot='09',
                           tx_MiB=round(traffic['tx_bytes']/2**20,2),rx_MiB=round(traffic['rx_bytes']/2**20,2),
                           revision=source, manifest=sha256(manifest).hexdigest(), patch=digest,
                           cluster=cluster, term0=pinned['terms'][0], term2=pinned['terms'][1])


if __name__ == '__main__':
    rows = [r for arg in sys.argv[1:] for r in checked(Path(arg))]
    writer = csv.DictWriter(sys.stdout, list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
