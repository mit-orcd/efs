#!/usr/bin/env python3
"""Part 10 of the 1.0.1 gate: candidate_run.py on the named groups only, then the commands that are no group.

candidate_run.py also takes every group that shares a plan row with --groups; those are skipped here. Prints one
ITEM line per group and command; exit 0 all PASS, 1 any FAIL, 3 else (NOTRUN)."""
import argparse, csv, os, subprocess, sys
from pathlib import Path


def verdict(rc, text):
    if rc == 77 or (rc == 0 and any(l.startswith('NOTRUN') or ': NOTRUN' in l for l in text.splitlines())):
        return 'NOTRUN'
    return 'PASS' if rc == 0 else 'FAIL'


def main():
    p = argparse.ArgumentParser()
    for n in ('src', 'faults', 'sha', 'dir', 'out'):
        p.add_argument('--' + n, required=True)
    p.add_argument('--groups', action='append', default=[], metavar='TRANSPORT:G1,G2')
    p.add_argument('--item', action='append', default=[], nargs=2, metavar=('NAME', 'COMMAND'))
    p.add_argument('--rdma-dev', default='')
    p.add_argument('--rdma-ip', default='')
    a = p.parse_args()
    src, out = Path(a.src), Path(a.out)
    run = [sys.executable, str(src / 'scripts/candidate_run.py')]
    results = []
    for spec in a.groups:
        transport, want = spec.split(':')
        want = want.split(',')
        listed = subprocess.run(run + ['--groups', ','.join(want), '--list'], capture_output=True, text=True, check=True).stdout
        pulled = [l.split('\t')[0][6:] for l in listed.splitlines() if l.startswith('GROUP ')]
        d = Path(a.dir) / transport
        cmd = run + ['--groups', ','.join(want), '--transport', transport, '--src', a.src, '--faults', a.faults,
                     '--sha', a.sha, '--dir', str(d)]
        skip = [g for g in pulled if g not in want]
        if skip:
            cmd += ['--skip', ','.join(skip)]
        if transport == 'rdma':
            cmd += ['--rdma-dev', a.rdma_dev, '--rdma-ip', a.rdma_ip]
        with open(out / f'candidate_run-{transport}.out', 'w') as f:
            subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
        got = {}
        if (d / 'groups.tsv').is_file():
            got = {r['group']: r for r in csv.DictReader(open(d / 'groups.tsv'), delimiter='\t')}
        for g in want:
            r = got.get(g)
            results.append((g, r['verdict'], r['note']) if r else (g, 'FAIL', 'no record: see candidate_run-%s.out' % transport))
    for name, command in a.item:
        store = Path(a.dir) / name
        store.mkdir(parents=True)
        env = dict(os.environ, EFS_TRANSPORT='tcp', EFS_STORE_ROOT=str(store))
        log = out / f'{name}.out'
        with open(log, 'w') as f:
            rc = subprocess.run(['bash', '-c', command.replace('{DIR}', str(store))], cwd=src, env=env, stdout=f,
                                stderr=subprocess.STDOUT).returncode
        text = log.read_text(errors='replace')
        results.append((name, verdict(rc, text), f'rc {rc}'))
    for g, v, note in results:
        print(f'ITEM {g} {v} | {note[:200]}')
    count = {v: sum(r[1] == v for r in results) for v in ('PASS', 'FAIL', 'NOTRUN')}
    print('COUNT p10: %d items, %s' % (len(results), ', '.join(f'{k} {n}' for k, n in count.items())))
    return 1 if count['FAIL'] else 3 if count['NOTRUN'] or not results else 0


if __name__ == '__main__':
    sys.exit(main())
