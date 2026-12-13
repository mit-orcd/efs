#!/usr/bin/env python3
"""One storm.py OUT directory reduced to the numbers the K369 page quotes. Usage: storm_summary.py OUT..."""
import json, re, sys
from pathlib import Path


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.startswith('{')]


def leaderless(out, group, end):
    """Seconds with no member in role LEADER, from the group's first leader to the last sample: (total, longest)."""
    ev = sorted((int(m[2]) / 1000, n, m[1] == 'LEADER') for n in (1, 2, 3)
                for m in re.finditer(rf'raft-obs: {group} term \S+ role \w+->(\w+) .*? t=(\d+)ms',
                                     (out / f'n{n}.log').read_text(errors='replace')))
    leaders, since, gaps = set(), None, []
    for t, n, lead in ev:
        if t > end:
            break
        had = bool(leaders)
        (leaders.add if lead else leaders.discard)(n)
        if had and not leaders:
            since = t
        elif leaders and since is not None:
            gaps.append(t - since)
            since = None
    if since is not None:
        gaps.append(end - since)
    return round(sum(gaps), 1), round(max(gaps, default=0), 1)


for out in map(Path, sys.argv[1:]):
    s = json.loads((out / 'summary.json').read_text())
    rows = lines(out / 'samples.jsonl')
    print(f"== {out}\nfiles={s['files']} errors={s['errors']} longest_call_s={s['longest_call_s']} "
          f"open_hist={s['open_hist']} placement={s['placement']} worker_rc={s['worker_rc']}")
    # creates per second, in thirty-second windows over the three mounts
    per = {}
    workers = [r for n in (1, 2, 3) for r in lines(out / f'worker-{n}.jsonl') if 'files' in r]
    t0 = min(r['t'] for r in workers)
    for r in workers:
        if r['t'] - t0 < s['seconds']:
            per[int((r['t'] - t0) // 30)] = per.get(int((r['t'] - t0) // 30), 0) + r['files']
    print('files/s per 30 s:', [round(per[k] / 30) for k in sorted(per)])
    stuck = max((r['waiting'][1], r['waiting'][0]) for r in workers if r['waiting'][0])
    print('oldest call seen running:', stuck)
    # The landing comparison (fable, Dec 13): these three, run for run.
    print(f"COMPARE {out} files={s['files']} errors={s['errors']} leaderless_s(total,longest)="
          f"g0={leaderless(out, 'g0', rows[-1]['t'])} g2={leaderless(out, 'g2', rows[-1]['t'])}")
    for n in ('n1', 'n2', 'n3'):
        m = [r[n] for r in rows if n in r and 'error' not in r[n]]
        silent = sum(1 for r in rows if 'error' in r.get(n, {}))
        deltas = [b['admit_busy'] - a['admit_busy'] for a, b in zip(m, m[1:])]
        rss = [x['rss_mib'] for x in m]
        terms = {g: (m[0][g]['term'], m[-1][g]['term']) for g in ('g0', 'g2')}
        print(f"{n}: samples={len(m)} silent={silent} mt_max={max(x['kv_mt_bytes'] for x in m)} "
              f"budget={m[-1]['kv_mem_budget']} l0_max={max(x['kv_l0_bytes'] for x in m)} l0_cap={m[-1]['kv_l0_cap']} "
              f"flushes={m[-1]['kv_flushes']} compactions={m[-1]['kv_compactions']}")
        print(f"    refused={m[-1]['admit_busy']} refusing_seconds={sum(d > 0 for d in deltas)} peak/s={max(deltas, default=0)} "
              f"apply_deferred={m[-1]['kv_apply_deferred']} rss_mib first/q1/mid/q3/last/max="
              f"{rss[0]}/{rss[len(rss)//4]}/{rss[len(rss)//2]}/{rss[3*len(rss)//4]}/{rss[-1]}/{max(rss)} "
              f"terms={terms} stepdowns={[m[-1][g]['capacity_stepdowns'] for g in ('g0', 'g2')]}")
        log = (out / f'{n}.log').read_text(errors='replace')
        worst = {k: max((int(v) for v in re.findall(k + r'=(\d+)us', log)), default=0)
                 for k in ('pump_hold_max', 'apply_max', 'tick_max', 'drain_max', 'lock_wait_max')}
        print(f"    worst_us={worst} apply_deferred_lines={log.count('kv-bound: apply deferred')} "
              f"l0_skips={log.count('rc=-13')}")
    for n in (1, 2, 3):
        log = (out / f'm{n}.log').read_text(errors='replace')
        prof = re.findall(r'RPC-PROF calls=(\d+) .*?busy_us=(\d+) busy_n=(\d+)', log)
        calls, us, busy = map(int, prof[-1]) if prof else (0, 0, 0)
        stops = re.findall(r'retry-stop type=(\d+) .*?reason=([\w-]+)', log)
        print(f"m{n}: rpc_calls={calls} busy_retries={busy} busy_wait_s={us / 1e6:.1f} retry_stops={len(stops)} "
              f"{sorted(set(stops))} slow_ok={log.count('inode-rpc: slow-ok')}")
