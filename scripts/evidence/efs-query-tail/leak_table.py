#!/usr/bin/env python3
"""Verdict for a d3-efs-load run made with EFS_D3_LEAK=N EFS_QUERY_STAGE_TRACE=1 (run_d3.sh TAG).

usage: leak_table.py RUNDIR fixed|unfixed
RUNDIR holds qlog.txt (one line per query: end epoch, seconds, kind, rc, verdict) and the member logs under out/.
fixed:   no query over 1 s and at least one `page-evicted` stage line (the leaked table made room).
unfixed: the leaked table must stall queries (some over 1 s) and no eviction exists: the proof that the check sees the problem.
"""
import glob, re, sys

def main(run, mode):
    secs = [float(l.split()[1]) for l in open(f'{run}/qlog.txt') if len(l.split()) > 1]
    if not secs:
        print(f'{run}: no queries in qlog.txt'); print('FAIL', mode); return 1
    logs = glob.glob(f'{run}/out/**/efsd-n*.log', recursive=True)
    count = lambda stage: sum(len(re.findall(rf'query-stage: stage={stage} ', open(p, errors='replace').read())) for p in logs)
    evicted, expired = count('page-evicted'), count('page-lease-expired')
    over = sum(s > 1.0 for s in secs)
    print(f'{run}: {len(secs)} queries, max {max(secs):.3f} s, over 1 s {over}, page-evicted {evicted}, page-lease-expired {expired}, member logs {len(logs)}')
    for p in glob.glob(f'{run}/**/*.json', recursive=True) + glob.glob(f'{run}/driver.log'):
        for key in ('leaked_streams', 'leaked_by_member', 'leak_errors', 'leak_continuation'):
            for m in re.finditer(rf'"{key}": (\{{[^}}]*\}}|\[[^\]]*\]|\d+)', open(p, errors='replace').read()):
                print(f'{key}: {m.group(1)}')
    ok = (over == 0 and evicted > 0) if mode == 'fixed' else (over > 0 and evicted == 0)
    print('PASS' if ok else 'FAIL', mode)
    return 0 if ok else 1

if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[2] not in ('fixed', 'unfixed'):
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
