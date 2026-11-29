"""Shared plumbing of the V1 owed-harness scripts (docs/status/2026-11/owed-harnesses-20261122.md).

One host, N members on private loopback ports (tests/k33_daemons.py picks and holds free ports, never 17xxx),
stores and mounts under --work. TCP by default; --rdma-dev HCA --rdma-ip IPV4 puts the members on that HCA's
address and sets EFS_TRANSPORT=rdma for daemons and mounts. Run from the tree that holds the built binaries
(`make tests/faults/efsd efs-fuse efs-mgmt`; a harness that needs client hooks says so and needs
`make EFS_FAULTS=1 efs-fuse`). Every process is a Popen of the cluster helper and is stopped by its pid.

Output: one `VERDICT <row> PASS|FAIL <detail>` line per K row; exit 0 only when every row passed, 1 on a FAIL,
3 (NOTRUN) when FUSE is unavailable.
"""
import argparse, os, sys, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, mgmt, payload, place_leaders, free_ports  # noqa: E402,F401


def parse(description, extra=lambda p: None):
    p = argparse.ArgumentParser(description=description)
    p.add_argument('--work', type=Path, required=True, help='empty directory for stores, mounts and logs')
    p.add_argument('--rdma-dev', help='HCA name (ibv_devices); needs --rdma-ip')
    p.add_argument('--rdma-ip', help='IPv4 of that HCA, used as the members\' address')
    extra(p)
    a = p.parse_args()
    if bool(a.rdma_dev) != bool(a.rdma_ip):
        p.error('--rdma-dev and --rdma-ip go together')
    a.work.mkdir(parents=True, exist_ok=True)
    if any(a.work.iterdir()):
        p.error(f'{a.work} is not empty')
    a.work = a.work.resolve()   # /proc/mounts names resolved paths (Mount.mounted)
    return a


def base_env(a):
    e = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    e['EFS_TRANSPORT'] = 'rdma' if a.rdma_dev else 'tcp'
    if a.rdma_dev:
        e['EFS_RDMA_DEV'] = a.rdma_dev
    return e


def cluster(a, name, ids, env, **kw):
    hosts = {i: a.rdma_ip for i in ids} if a.rdma_ip else None
    return Cluster(a.work, name, list(ids), env, hosts=hosts, **kw)


def form(c, ids=(1, 2, 3), **start_kw):
    """Seed node ids[0], the rest join it; wait until every one logs the formed cluster."""
    c.start(ids[0], **start_kw)
    for i in ids[1:]:
        c.start(i, join=ids[0], **start_kw)
    for i in ids:
        c.wait_log(i, rf'raft-host: formed: {len(ids)} members')


class Verdicts:
    def __init__(self):
        self.ok = []

    def row(self, row, ok, detail):
        print(f'VERDICT {row} {"PASS" if ok else "FAIL"} {detail}', flush=True)
        self.ok.append(bool(ok))

    def code(self):
        return 0 if self.ok and all(self.ok) else 1


def main(body, v, clusters):
    """Run body(); a raised failure is a FAIL row; the clusters' daemons and mounts always stop."""
    if not fuse_ok():
        print('VERDICT all NOTRUN FUSE unavailable (no /dev/fuse, fusermount3 or efs-fuse)')
        return 3
    try:
        body()
    except BaseException:  # a harness failure is a result, with its trace
        traceback.print_exc()
        v.row('harness', False, 'raised; see trace above')
    finally:
        for c in clusters:
            try:
                c.stop_all()
            except BaseException:
                traceback.print_exc()
    return v.code()
