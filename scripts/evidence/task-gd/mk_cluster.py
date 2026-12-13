#!/usr/bin/env python3
"""Write one cluster description for the K15 lost-reply and K21 cells (docs/status/2026-12/rdma-rows-plan-20261213.md).

  mk_cluster.py k015|k021 OUT.json --transport rdma|tcp --source TREE [--faults TREE] --store-root /data1/NN/RUN
     --mount-root /tmp/efs/mounts/RUN --node HOST=ADDR:PORT (x3, the first is the seed) --mount HOST (repeated)
     [--ssh PROG (default orcd_ssh.sh)] [--rdma-dev mlx5_2] [--jobs 8]
k015: the first --mount is the lossy one and needs --faults (an EFS_FAULTS=1 build of the same commit); one more is the peer.
Then: scripts/qualify.py run --cluster OUT.json --out DIR --gates identity,topology,<k15-lostreply|k21-clients>
     --allow restart,turnover,remount"""
import argparse, json
from pathlib import Path


def build(a):
    nodes = [dict(host=h, addr=x, store=f'{a.store_root}/n{i + 1}') for i, (h, x) in
             enumerate(n.split('=', 1) for n in a.node)]
    mounts = [dict(host=h, path=f'{a.mount_root}/mnt-{i}') for i, h in enumerate(a.mount)]
    env = {'EFS_RDMA_DEV': a.rdma_dev} if a.transport == 'rdma' else {}
    cl = dict(name=f'{a.cell}-{a.transport}', source=a.source, seed=nodes[0]['addr'], nodes=nodes, mounts=mounts,
              transport=a.transport, quota='16G per member', mgmt_host=nodes[0]['host'],
              features=dict(efs_commands='cluster commands-policy (default enabled)'),
              # the driver reads its own tree's build identity on `private.host`, not where it runs
              private=dict(host=nodes[0]['host'], root=f'{a.store_root}-live', port_base=19500),
              private_cluster=dict(root=a.store_root, mount_root=a.mount_root, quota='16G', ready_timeout_s=300, env=env))
    cl['ssh'] = a.ssh
    plugin = 'python3 "${{GD_REPO:-.}}"/scripts/evidence/task-gd/'  # the plugin runs where the driver runs
    if a.cell == 'k015':
        if not a.faults or len(mounts) != 2:
            raise SystemExit('k015 needs --faults and exactly two --mount (lossy, peer)')
        cl['sources'] = {a.mount[0]: a.faults}
        env.update(EFS_FAULT_APPEND_LOSE_EVERY='97', EFS_FAULT_APPEND_LOSE_MAX='4')
        cl['plugins'] = {'k15-lostreply': dict(
            command=plugin + 'k15_append.py --cluster {cluster} --out {gate_dir}/k15 --source {source} --records 2000 '
                             '--lost-reply --cold', host='local', deadline_s=3600, items='K15',
            ledger='POSIX and concurrent I/O', doc='lost reservation replies, warm and cold read on distinct hosts')}
    else:
        cl['plugins'] = {'k21-clients': dict(
            command=plugin + f'k21_clients.py --cluster {{cluster}} --out {{gate_dir}}/k21 --source {{source}} --jobs {a.jobs}',
            host='local', deadline_s=5400, items='K21', ledger='POSIX and concurrent I/O',
            doc='concurrent clients with query load, concurrent clean stops')}
    return cl


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('cell', choices=('k015', 'k021')); p.add_argument('out')
    p.add_argument('--transport', choices=('tcp', 'rdma'), required=True)
    for name in ('source', 'store-root', 'mount-root'):
        p.add_argument('--' + name, required=True)
    p.add_argument('--faults'); p.add_argument('--ssh', default=str(Path(__file__).resolve().with_name('orcd_ssh.sh'))); p.add_argument('--rdma-dev', default='mlx5_2')
    p.add_argument('--node', action='append', required=True); p.add_argument('--mount', action='append', required=True)
    p.add_argument('--jobs', type=int, default=8)
    a = p.parse_args(argv)
    json.dump(build(a), open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
