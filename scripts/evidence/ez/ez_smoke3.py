#!/usr/bin/env python3
"""Step 0 smoke for the ez agents: start three members on three hosts, wait until the
cluster forms, print the group status, stop the members and the agents.

  python3 ez_smoke3.py --ctl CTL --bin TREE --store-root /data1/NN/smoke \
     --member fcstor003=172.16.223.57:31301 --member fcstor005=172.16.223.59:31302 \
     --member fcstor006=172.16.223.60:31303

--bin is a built tree (efsd in it). The members listen on the given addresses.
"""
import argparse, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ez_remote as R  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--ctl', type=Path, required=True)
    p.add_argument('--bin', type=Path, required=True)
    p.add_argument('--store-root', required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--member', action='append', required=True, type=lambda s: s.split('=', 1))
    a = p.parse_args()
    placement = {i: (h, ep.split(':')[0], int(ep.split(':')[1])) for i, (h, ep) in enumerate(a.member, 1)}
    env = {'EFS_TRANSPORT': 'tcp'}
    c = R.RemoteCluster(a.out, 'smoke', placement, env, a.ctl, a.out / 'logs', a.bin / 'efsd', a.store_root)
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
        print('FORMED 3 members on', sorted({h for h, _, _ in placement.values()}), flush=True)
    finally:
        c.stop_all()
        for h in {h for h, _, _ in placement.values()}:
            (a.ctl / h / 'stop').touch()
    print('PASS smoke: started and stopped three members on three hosts', flush=True)


if __name__ == '__main__':
    main()
