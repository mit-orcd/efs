#!/usr/bin/env python3
"""reduce.py OUT_DIR...: the K238 tables from run.sh's raw output (one directory per run).

Handler = node 2 (fcstor004), the member REPORTs reach. All times printed in ms unless said. Server and client
clocks are never compared: a server line is joined to a pass by the REPORT's publication sequence number, a
forward to the leader's own lines by (group, log index), a set's rounds to its REPORT by thread and order.
"""
import collections
import json
import sys
from pathlib import Path

HOSTS = ('fcstor003', 'fcstor004', 'fcstor005', 'fcstor006')
HANDLER = 'fcstor004'


def parse(path):
    for line in path.read_text(errors='replace').splitlines():
        f = line.split()
        if not f:
            continue
        if f[0] in 'AM' and len(f) > 2 and '=' not in f[2]:  # the workload's own lines
            if f[0] == 'M':
                yield 'M', 0, dict(name=f[1], t0=int(f[2]), t1=int(f[3]))
            else:
                yield 'app', 0, dict(name=f[1], op=f[2], t0=int(f[3]), t1=int(f[4]))
            continue
        kv = {}
        for x in f[2:]:
            k, _, v = x.partition('=')
            kv[k] = int(v) if v.lstrip('-').isdigit() else v
        yield f[0], int(f[1]), kv


def union(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def overlap(spans, a, b):
    return sum(max(0, min(b, y) - max(a, x)) for x, y in spans)


def pct(v, q):
    v = sorted(v)
    return v[min(len(v) - 1, int(q * len(v)))] if v else 0


def mean(v):
    return sum(v) / len(v) if v else 0


def client(run):
    """per pass: the call/REPORT join on the client, and the publication ids of the pass"""
    lines = list(parse(run / 'client.trace'))
    waits = [(k['t0'], k['t1']) for c, _, k in lines if c == 'W' and k['cb']]
    own = [(k['t0'], k['t1']) for c, _, k in lines if c == 'P' and k['cb']]
    reports = [k for c, _, k in lines if c == 'P' and k['n']]
    blocked = union(waits + own)
    flight = union([(k['t0'], k['t1']) for k in reports])
    passes = {}
    for c, _, m in lines:
        if c != 'M':
            continue
        calls = [k for c2, _, k in lines if c2 == 'app' and k['name'] == m['name']]
        res = {'wall_s': (m['t1'] - m['t0']) / 1e6}
        for op in ('write', 'fsync', 'close'):
            sel = [k for k in calls if k['op'] == op]
            res[op] = dict(n=len(sel), total=sum(k['t1'] - k['t0'] for k in sel) / 1e3,
                           blocked=sum(overlap(blocked, k['t0'], k['t1']) for k in sel) / 1e3,
                           slot=sum(overlap(union(waits), k['t0'], k['t1']) for k in sel) / 1e3,
                           flight=sum(overlap(flight, k['t0'], k['t1']) for k in sel) / 1e3,
                           slow=sum(1 for k in sel if k['t1'] - k['t0'] >= 1000),
                           slow_blocked=sum(1 for k in sel if k['t1'] - k['t0'] >= 1000 and
                                            overlap(blocked, k['t0'], k['t1']) * 2 >= k['t1'] - k['t0']))
        mine = [k for k in reports if m['t0'] <= k['t0'] <= m['t1']]
        res['reports'] = dict(n=len(mine), sync=sum(k['sync'] for k in mine), recs_p50=pct([k['n'] for k in mine], .5),
                              recs=sum(k['n'] for k in mine), ms_mean=mean([k['t1'] - k['t0'] for k in mine]) / 1e3,
                              ms_p50=pct([k['t1'] - k['t0'] for k in mine], .5) / 1e3,
                              flight_s=overlap(flight, m['t0'], m['t1']) / 1e6)
        res['pubs'] = {k['pub']: (k['t1'] - k['t0']) / 1e3 for k in mine}
        passes[m['name']] = res
    return passes


def server(run):
    """per member: its lines; the handler's REPORTs, each with its sets' stamps"""
    srv = {h: list(parse(run / (h + '.trace'))) for h in HOSTS}
    ix = {h: dict(A={}, Q={}, U={}) for h in HOSTS}
    for h, lines in srv.items():
        for c, _, k in lines:
            if c == 'A':
                ix[h]['A'][(k['g'], k['i'])] = k
            elif c in 'QU' and k['i']:
                ix[h][c][(k['g'] & 127 if c == 'U' else k['g'], k['i'])] = k  # the submit frame's group byte carries a flag
    sets = collections.defaultdict(list)
    seen = collections.defaultdict(list)  # the handler thread's Q and F lines since its last H
    reports = []
    for c, tid, k in srv[HANDLER]:
        if c == 'S':
            sets[tid].append({'S': k})
        elif c == 'D' and sets[tid]:
            sets[tid][-1]['D'] = k
        elif c in 'QF':
            seen[tid].append((c, k))
        elif c == 'H':
            reports.append(dict(H=k, sets=sets.pop(tid, []), calls=seen.pop(tid, [])))
    return srv, ix, reports


def rounds(rep, ix):
    """one set's REPORT: {round: dict(total, commit, apply, forward)} in us"""
    s, d = rep['sets'][0]['S'], rep['sets'][0]['D']
    out = {}
    spans = dict(prepare=(s['staged'], s['pdone']), decide=(d['d0'], d['d1']), resolve=(d['d1'], d['rdone']))
    for name, (a, b) in spans.items():
        calls = [(c, k) for c, k in rep['calls'] if a <= k['t0'] < b and k['c'].split(':')[0] != '0']
        forwarded = [k for c, k in calls if c == 'F']
        # A forwarded entry also passes through the local propose function; count it once, as forwarded.
        local = [k for c, k in calls if c == 'Q' and not any(f['t0'] >= k['t0'] and f['t1'] <= k['t1'] for f in forwarded)]
        commit, apply, fwd, entries = [], [], [], 0
        for k in local:
            key = (k['g'], k['i'])
            ap = ix[HANDLER]['A'].get(key)
            if ap:
                commit.append(ap['t0'] - k['t0'])
                apply.append(ap['t1'] - ap['t0'])
                entries += 1
        for k in forwarded:
            key = (k['g'], k['i'])
            for h in HOSTS:
                u, q, ap = ix[h]['U'].get(key), ix[h]['Q'].get(key), ix[h]['A'].get(key)
                if h != HANDLER and u and q and ap:
                    fwd.append((k['t1'] - k['t0']) - (u['t1'] - u['t0']))
                    commit.append(ap['t0'] - q['t0'])
                    apply.append(ap['t1'] - ap['t0'])
                    entries += 1
                    break
        # Entries proposed here are in flight together; forwarded ones go one after another.
        out[name] = dict(total=b - a, apply=sum(apply), forward=sum(fwd), entries=entries, forwarded=len(forwarded),
                         commit=sum(commit) if forwarded else max(commit, default=0))
    out['stage'] = dict(total=s['staged'] - s['t0'])
    return out


def summarize(run):
    pl = json.loads((run / 'placement.json').read_text())
    result = json.loads((run / 'result.json').read_text())
    passes = client(run)
    out = dict(run=run.name, place=pl['place'], build=pl['build'], leaders_moved=pl['before'] != pl['after'],
               before=pl['before'], rate={k: v['mib_s'] for k, v in result.items()},
               fsync_p50={k: v['fsync_p50_ms'] for k, v in result.items()})
    if pl['build'] == 'base':  # unprobed: rates only
        return out
    srv, ix, reports = server(run)
    for name, p in passes.items():
        pubs = p.pop('pubs')
        mine = [r for r in reports if r['H']['pub'] in pubs and r['H']['n']]
        sel = [r for r in mine if len(r['sets']) == 1 and 'D' in r['sets'][0]]
        plain = [r for r in mine if not r['sets']]
        o = out[name] = dict(client=p)
        o['server'] = dict(reports=len(mine), one_set=len(sel), plain=len(plain),
                           other=len(mine) - len(sel) - len(plain), lead=sorted({str(r['H']['lead']).zfill(2) for r in mine}),
                           handler=sorted({r['H']['me'] for r in mine}))
        for label, group in (('set', sel), ('plain', plain)):
            if not group:
                continue
            h = [r['H'] for r in group]
            rpc = [pubs[r['H']['pub']] for r in group]
            srv_ms = [(x['t1'] - x['t0']) / 1e3 for x in h]
            b = dict(n=len(group), recs=mean([x['n'] for x in h]), client_rpc=mean(rpc), server=mean(srv_ms),
                     outside_server=mean(rpc) - mean(srv_ms))
            for f in ('admit', 'pack', 'submit', 'sync', 'wait', 'units'):
                b[f] = mean([x[f] for x in h]) / 1e3
            if label == 'set':
                rr = [rounds(r, ix) for r in group]
                b['parts'] = mean([r['sets'][0]['S']['parts'] for r in group])
                for rn in ('stage', 'prepare', 'decide', 'resolve'):
                    keys = rr[0][rn].keys()
                    b[rn] = {k: mean([r[rn][k] for r in rr]) / (1 if k in ('entries', 'forwarded') else 1e3) for k in keys}
            o[label] = b
    # RESOLVE applies on every member
    res = [k for h in HOSTS for c, _, k in srv[h] if c == 'A' and k['res']]
    if res:
        tot = {f: sum(k[f] for k in res) for f in ('ss', 'pub', 'sg', 'is', 'ver', 'kvb', 'begin', 'end', 'alloc', 'whole', 'stages', 'items', 'res')}
        dur = sum(k['t1'] - k['t0'] for k in res)
        out['resolve_apply'] = dict(entries=len(res), us_total=dur, cmds=tot['res'], stages=tot['stages'], items=tot['items'],
                                    us_per_entry=dur / len(res), us_per_cmd=dur / tot['res'],
                                    us_per_stage=dur / max(1, tot['stages']),
                                    share={f: round(tot[f] / dur, 3) for f in ('ss', 'pub', 'sg', 'is', 'ver', 'kvb', 'begin', 'end', 'alloc', 'whole')})
    # apply-thread time by command kind on the handler, over the extend pass's span of log indices
    by = collections.defaultdict(int)
    for c, _, k in srv[HANDLER]:
        if c == 'A':
            by[str(k['c'])] += k['t1'] - k['t0']
    out['handler_apply_ms'] = {k: round(v / 1e3, 1) for k, v in sorted(by.items(), key=lambda x: -x[1])[:8]}
    return out


def rnd(x):
    if isinstance(x, float):
        return round(x, 3)
    if isinstance(x, dict):
        return {k: rnd(v) for k, v in x.items()}
    return x


def main():
    for d in sys.argv[1:]:
        print(json.dumps(rnd(summarize(Path(d)))))


if __name__ == '__main__':
    main()
