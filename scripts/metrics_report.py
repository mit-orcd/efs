#!/usr/bin/env python3
"""Read EFS process snapshots without treating nested stages as additive time."""
import argparse
import json

def rows(after, before=None):
    if after['schema'] != 1:
        raise ValueError('unsupported metrics schema')
    seconds = None
    old = {}
    if before:
        for key in ('schema', 'pid', 'process_start_us', 'mode', 'sample_every'):
            if after[key] != before[key]:
                raise ValueError('incompatible process/configuration: ' + key)
        seconds = (after['monotonic_us'] - before['monotonic_us']) / 1e6
        if seconds <= 0:
            raise ValueError('snapshots must advance monotonic time')
        old = {s['name']: s for s in before['stages']}
    result = []
    for stage in after['stages']:
        prev = old.get(stage['name'], {})
        calls = stage['calls'] - prev.get('calls', 0)
        samples = stage['samples'] - prev.get('samples', 0)
        us = stage['sampled_us'] - prev.get('sampled_us', 0)
        buckets = [a-b for a,b in zip(stage['log2_us'], prev.get('log2_us', [0]*32))]
        if len(stage['log2_us']) != 32 or min([calls,samples,us]+buckets)<0:
            raise ValueError('counter reset or inconsistent snapshot; retry collection')
        if sum(buckets) != samples or samples > calls:
            raise ValueError('publication in progress; retry collection')
        def quantile(q):
            if not samples:
                return None
            target = (samples*q+99)//100
            seen = 0
            for i,n in enumerate(buckets):
                seen += n
                if seen >= target:
                    return None if i == 31 else (1<<i)-1
        result.append(dict(stage=stage['name'],calls=calls,samples=samples,
                           calls_s=None if seconds is None else calls/seconds,
                           sample_mean_us=None if not samples else us/samples,
                           p95_upper_us=quantile(95)))
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot')
    parser.add_argument('--before',help='earlier snapshot of the same process/mode')
    parser.add_argument('--json',action='store_true')
    args=parser.parse_args()
    try:
        with open(args.snapshot) as f: after=json.load(f)
        before=None
        if args.before:
            with open(args.before) as f: before=json.load(f)
        report=rows(after,before)
    except (ValueError,KeyError,OSError,TypeError) as e:
        parser.exit(2,str(e)+'\n')
    if args.json:
        print(json.dumps(dict(inclusive_not_additive=True,
                             unavailable_threads=after['unavailable_threads'],stages=report)))
        return
    print('Inclusive process-local stages: DO NOT sum parents/children or subtract across hosts.')
    print('Up to 63 unpublished completions per active thread; sampled tails are not full-population SLOs.')
    print('Unavailable threads:',after['unavailable_threads'])
    print(f'{"stage":28} {"calls":>10} {"samples":>10} {"mean us":>12} {"p95 upper us":>14}')
    for r in report:
        mean='-' if r['sample_mean_us'] is None else f"{r['sample_mean_us']:.2f}"
        p95='unknown/overflow' if r['p95_upper_us'] is None else str(r['p95_upper_us'])
        print(f'{r["stage"]:28} {r["calls"]:10} {r["samples"]:10} {mean:>12} {p95:>14}')
if __name__=='__main__':
    main()
