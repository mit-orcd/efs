#!/usr/bin/env python3
"""Short direct-client cases, on fresh three-member TCP clusters."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from store_root import store_root
from test_d173_cycle import free_endpoints

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('case', choices=('bench', 'mgmt', 'close'))
    p.add_argument('--base', type=int)
    args = p.parse_args()
    os.environ['EFS_TRANSPORT'] = 'tcp'
    os.environ.setdefault('EFS_EVIDENCE_PORTS', '24600-24699')
    lo, hi = map(int, os.environ['EFS_EVIDENCE_PORTS'].split('-'))
    base = args.base or lo + {'bench': 60, 'mgmt': 70, 'close': 80}[args.case]
    assert base + 3 <= hi
    free_endpoints(base)
    if args.case == 'bench':
        argv = ['scripts/evidence/d173-bench/bench.py', '--base', str(base)]
    else:
        work = Path(tempfile.mkdtemp(prefix='direct-', dir=store_root()))
        print('kept', work, flush=True)
        argv = [f'tests/live/d173_meta_{args.case}.py', str(work / args.case), str(base)]
    subprocess.run([sys.executable, '-u', *argv], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
