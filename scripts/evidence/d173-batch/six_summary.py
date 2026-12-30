#!/usr/bin/env python3
"""Validate D173 six-operation receipts and report per-operation measurements."""
import argparse
import json
from pathlib import Path
import re
import statistics

OPS = ['lookup', 'getattr', 'readdir', 'rename', 'unlink', 'mkdir']


def require(value, msg):
    if not value:
        raise ValueError(msg)


def parse(path, profile, split):
    log = (path/'six.log').read_text()
    rounds = 1 if profile else 5
    require('failed round=' not in log and
            re.findall(r'^verified (\d+)$', log, re.M) == list(map(str, range(rounds+1))), path)
    data = {op: [] for op in OPS}
    phases = (path/'phase.tsv').read_text().splitlines()
    samples = re.findall(r'^six (.*)$', log, re.M)
    require(len(samples) == len(phases) == (rounds+1)*6, 'sample count')
    previous = 0
    for i, (line, phase) in enumerate(zip(samples, phases)):
        number, op, *values = line.split()
        n, elapsed, total, p50, p95, p99, worst, pages, calls, checkout, send, recv, busy, retries = map(int, values)
        j = int(number)
        label, start, end = phase.split()
        require(j == i//6 and op == OPS[i%6] and label == f'r{j}-{op}', 'phase order')
        require(previous < int(start) < int(end) and abs(int(end)-int(start)-elapsed) < 1000000,
                'time base')
        previous = int(end)
        points = 65536 if j else 4096
        lists = (512 if profile else 128) if j else 32
        writes = (4096 if profile else 2048) if j else 128
        require(n == [points, points, lists, writes, writes, writes][i%6], 'job size')
        require(0 < p50 <= p95 <= p99 <= worst <= elapsed and 0 < total <= 32*elapsed, 'latency')
        require(pages >= n*4 if op == 'readdir' else pages == 0, 'pages')
        if not profile:
            require(not any([calls, checkout, send, recv, busy, retries]), 'profiling enabled')
        if j:
            data[op].append(dict(rate=n*1e9/elapsed, ms=elapsed/1e6, mean=total/n/1e3,
                                 p50=p50/1e3, p95=p95/1e3, p99=p99/1e3, worst=worst/1e3,
                                 pages=pages/n, calls=calls/n, checkout=checkout/n,
                                 send=send/n, recv=recv/n, backoff=busy/n, retries=retries))
    leaders = {0: 1, 2: 3 if split else 1}
    terms = {}
    for name in ('ready','post','final'):
        raw = (path/(name+'.txt')).read_text()
        require(raw.count(f'leaders group0=node1 group2=node{leaders[2]}') == 3, name)
        if name == 'final':
            require(raw.count('formation_complete=1') == 3, 'formation')
        for g in (0,2):
            matches = re.findall(rf'^group {g} role=(\w+) term=(\d+) commit=(\d+) applied=(\d+) voters=0x7$', raw, re.M)
            require(len(matches) == 3, (g,name))
            for node,(role,term,commit,applied) in enumerate(matches,1):
                require(role == ('LEADER' if node==leaders[g] else 'FOLLOWER') and
                        terms.setdefault(g,int(term)) == int(term), 'leadership')
    raw = (path/'digest.txt').read_text()
    for g in (0,2):
        digests = re.findall(rf'^kvdigest group={g} applied=(\d+) commit=(\d+) keys=(\d+)\n((?:kind .+\n)+)',raw,re.M)
        require(len(digests)==3 and len(set(digests))==1 and digests[0][0]==digests[0][1], 'digest')
        require(int(digests[0][2])==sum(map(int,re.findall(r'count=(\d+)',digests[0][3]))), 'coverage')
    for i in (1,2,3):
        stops=(path/f'exit-efs{i}.txt').read_text().splitlines()
        require({'rc=0','metadata_persist=done','outcome=orderly'}.issubset(stops), 'shutdown')
    a,b,_ = (path/'rows.txt').read_text().split()
    require(int(b)-int(a)==(4288 if profile else 10560), 'inode delta')
    require(sum(map(int,re.findall(r'^kind 2 count=(\d+)',raw,re.M)))==int(b)*3, 'inodes')
    return dict(terms=terms, before=int(a), after=int(b), samples=data)


def render(result, profile):
    print('terms', result['terms'], 'inodes', result['before'], result['after'])
    for op, rows in result['samples'].items():
        med = {k: statistics.median(r[k] for r in rows) for k in rows[0]}
        print(op, 'rates', *[round(r['rate']) for r in rows], 'med', round(med['rate']),
              'p50,p95,p99 us', *[round(med[q], 1) for q in ('p50','p95','p99')],
              'max us', round(max(r['worst'] for r in rows)), 'pages/op', med['pages'])
        if profile:
            for k in ('mean', 'calls', 'checkout', 'send', 'recv', 'backoff','retries'):
                print(k, round(med[k], 2), end=' ')
            print()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--split', action='store_true')
    parser.add_argument('--profile',action='store_true')
    parser.add_argument('--json',action='store_true')
    args=parser.parse_args()
    result=parse(args.folder,args.profile,args.split)
    if args.json:
        print(json.dumps(result))
    else:
        render(result,args.profile)
